"""Máquina de estados del diálogo. Reproduce el diagrama de flujo.

    CAPTURA ──(confianza baja / nada)──> CONFIRMAR_PRENDA ──> ESCUCHA
       └──────────(confianza alta)─────────────────────────> ESCUCHA
    ESCUCHA ──(contradicción, confianza media)──> ACLARAR ──> BUSCAR
    ESCUCHA ──(petición / matiz / otra)──> BUSCAR ──> MOSTRAR ──> ESCUCHA (bucle)
    ESCUCHA ──(acepta la sugerencia / salir)──> FIN

Cada estado es un método que hace su trabajo y devuelve el estado siguiente.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto

from ..modelos import Accion, Fuente, Intencion, ObservacionVisual, Peticion, Zona
from ..presentacion.base import Salida
from ..recomendador.reglas import RecomendadorReglas
from ..vision.base import FuenteVision
from ..vocabulario import FEMENINOS, TIPOS, color_concordado, con_articulo, contiene, normalizar
from ..voz.base import EntradaVoz, Interprete
from . import fusion
from .contexto import Contexto, Correccion
from .fusion import ResultadoFusion

log = logging.getLogger(__name__)

# Varias formas de decir lo mismo, para que el asistente no suene siempre igual
PRESENTAR = ("Te sugiero {prenda}.", "¿Qué tal {prenda}?", "Te propongo {prenda}.", "Prueba con {prenda}.")
CERRAR = (
    "¿Te convence, quieres otra o algo distinto?",
    "¿Qué te parece? Puedo enseñarte otra o buscar algo distinto.",
    "¿Te gusta o seguimos buscando?",
)
NO_ENTENDIDO = ("No te he entendido.", "Perdona, no te he entendido bien.", "Creo que no te he entendido.")


class Estado(Enum):
    CAPTURA = auto()
    CONFIRMAR_PRENDA = auto()
    ESCUCHA = auto()
    ACLARAR = auto()
    BUSCAR = auto()
    MOSTRAR = auto()
    FIN = auto()


@dataclass(frozen=True)
class ConfigNucleo:
    umbral_confirmacion: float = 0.6
    umbral_vision_gana: float = 0.85
    max_fallos_voz: int = 2
    intentos_captura: int = 5
    espera_captura_s: float = 0.5


def _leer_teclado(prompt: str) -> str:
    try:
        return input(prompt)
    except EOFError:
        return "salir"


def _desc(obs: ObservacionVisual) -> str:
    """'una sudadera negra': la prenda con su artículo, para usarla dentro de una frase."""
    return con_articulo(obs.tipo, obs.color)


class MaquinaEstados:
    def __init__(
        self,
        vision: FuenteVision,
        voz: EntradaVoz,
        interprete: Interprete,
        recomendador: RecomendadorReglas,
        salida: Salida,
        config: ConfigNucleo = ConfigNucleo(),
        teclado: Callable[[str], str] = _leer_teclado,
        azar: random.Random | None = None,
    ):
        self.vision = vision
        self.voz = voz
        self.interprete = interprete
        self.recomendador = recomendador
        self.salida = salida
        self.cfg = config
        self.teclado = teclado
        self._azar = azar or random.Random()
        self.ctx = Contexto()
        self.estado = Estado.CAPTURA
        self._manejadores: dict[Estado, Callable[[], Estado]] = {
            Estado.CAPTURA: self._captura,
            Estado.CONFIRMAR_PRENDA: self._confirmar_prenda,
            Estado.ESCUCHA: self._escucha,
            Estado.ACLARAR: self._aclarar,
            Estado.BUSCAR: self._buscar,
            Estado.MOSTRAR: self._mostrar,
        }

    # ------------------------------------------------------------------ bucle
    def ejecutar(self) -> Contexto:
        self.vision.iniciar()
        try:
            self.salida.decir("Hola, soy tu asistente de armario. Colócate frente a la cámara, de cuerpo entero si puedes.")
            while self.estado is not Estado.FIN:
                siguiente = self._manejadores[self.estado]()
                log.debug("%s -> %s", self.estado.name, siguiente.name)
                self.estado = siguiente
        finally:
            self.vision.detener()
        return self.ctx

    # ---------------------------------------------------------------- estados
    def _captura(self) -> Estado:
        obs = self._esperar_observacion()
        if obs is None:
            self.ctx.prenda_actual = None
            self.salida.decir(
                "No consigo ver ninguna prenda. Dime qué llevas puesto, "
                "por ejemplo: «llevo una camiseta blanca»."
            )
            return Estado.CONFIRMAR_PRENDA

        self.ctx.prenda_actual = obs
        self.salida.aviso(f"[visión] {_desc(obs)} · confianza {obs.confianza:.0%}")
        if fusion.necesita_confirmacion(obs, self.cfg.umbral_confirmacion):
            self.salida.decir(
                f"Creo que llevas {_desc(obs)}, pero no estoy seguro. ¿Es correcto?"
            )
            return Estado.CONFIRMAR_PRENDA

        # Si también se ve con claridad la otra prenda, la nombramos para que se sepa que la sigue
        otra = self.vision.observacion_actual(obs.zona.complementaria())
        if otra and otra.confianza >= self.cfg.umbral_confirmacion:
            self.salida.aviso(f"[visión] {_desc(otra)} · confianza {otra.confianza:.0%}")
            self.salida.decir(f"Veo que llevas {_desc(obs)} y {_desc(otra)}. ¿Qué quieres que te busque?")
        else:
            self.salida.decir(f"Veo que llevas {_desc(obs)}. ¿Qué quieres que te busque?")
        return Estado.ESCUCHA

    def _confirmar_prenda(self) -> Estado:
        intencion = self._como_descripcion_puesta(self._escuchar_intencion())
        accion = intencion.accion
        pendiente = self.ctx.zona_pendiente

        # Si se pregunta por la otra zona, lo que diga se refiere a esa prenda, no a la de referencia
        obs = self.ctx.prenda_actual
        if pendiente is not None and obs is not None and obs.zona is not pendiente:
            obs = None

        if accion is Accion.SALIR:
            return self._despedirse()
        if accion is Accion.DESCONOCIDA:
            return Estado.CONFIRMAR_PRENDA
        if accion is Accion.CONFIRMAR and obs:
            self._fijar_puesta(fusion.confirmar(obs))
            return self._seguir_tras_confirmar("Perfecto.")
        if intencion.prenda_puesta_tipo or intencion.prenda_puesta_color:
            nueva = fusion.aplicar_correccion(obs, intencion)
            if nueva:
                self._fijar_puesta(nueva)
                if accion is Accion.PEDIR:
                    self.ctx.actualizar_peticion(intencion)
                return self._seguir_tras_confirmar(f"Entendido, llevas {_desc(nueva)}.")
        if accion is Accion.NEGAR:
            ejemplo = "«llevo un vaquero azul»" if pendiente is Zona.INFERIOR else "«llevo una sudadera gris»"
            self.salida.decir(f"Vale. Dime qué llevas puesto, por ejemplo: {ejemplo}.")
            return Estado.CONFIRMAR_PRENDA

        pregunta = f"¿Llevas {_desc(obs)}?" if obs else "¿Qué prenda llevas?"
        self.salida.decir(f"Antes necesito saber qué llevas puesto. {pregunta}")
        return Estado.CONFIRMAR_PRENDA

    def _seguir_tras_confirmar(self, frase: str) -> Estado:
        """Con la prenda ya clara, retoma la petición pendiente o pregunta qué busca."""
        self.ctx.zona_pendiente = None
        if self.ctx.peticion_hecha:
            self.salida.decir(frase)
            return Estado.BUSCAR
        self.salida.decir(f"{frase} ¿Qué quieres que te busque? {self._ayuda()}")
        return Estado.ESCUCHA

    def _escucha(self) -> Estado:
        intencion = self._escuchar_intencion()
        accion = intencion.accion
        hay_sugerencia = self.ctx.ultima_sugerencia is not None

        if accion is Accion.SALIR:
            return self._despedirse()
        if accion is Accion.DESCONOCIDA:
            return Estado.ESCUCHA
        if accion is Accion.CONFIRMAR and hay_sugerencia:
            p = self.ctx.ultima_sugerencia.prenda
            self.salida.decir(f"¡Genial! Te quedas con {con_articulo(p.tipo, p.color, 'el')}. ¡Hasta luego!")
            return Estado.FIN
        if accion in (Accion.CONFIRMAR, Accion.NEGAR) and not hay_sugerencia:
            self.salida.decir(f"¿Qué quieres que te busque? {self._ayuda()}")
            return Estado.ESCUCHA
        if accion is Accion.CORREGIR:
            return self._resolver_referencia(
                intencion, Estado.BUSCAR if self.ctx.peticion_hecha else Estado.ESCUCHA
            )

        # «¿Y con ese pantalón…?» se refiere a lo último que se ha sugerido, no a lo que lleva
        self.ctx.menciona_sugerencia = hay_sugerencia and contiene(
            normalizar(intencion.texto or ""), ("ese", "esa", "eso", "esos", "esas")
        )

        # «Esa sudadera» con una sudadera puesta y un pantalón sugerido habla de lo puesto
        nombrada = intencion.prenda_puesta_tipo
        if nombrada and hay_sugerencia and nombrada != self.ctx.ultima_sugerencia.prenda.tipo:
            self.ctx.menciona_sugerencia = False

        # «¿Y qué me recomiendas para ese jersey?» nombra la prenda sugerida, no la que lleva
        if self._nombra_la_sugerencia(intencion):
            self.ctx.menciona_sugerencia = True
            intencion = replace(intencion, prenda_puesta_tipo=None, prenda_puesta_color=None)

        # Lo señalado con «ese» vale durante toda la petición («otra», «algo más informal») y se
        # olvida con una petición nueva
        if self.ctx.menciona_sugerencia:
            p = self.ctx.ultima_sugerencia.prenda
            self.ctx.referencia_sugerida = ObservacionVisual(
                zona=p.zona, tipo=p.tipo, color=p.color, confianza=1.0, fuente=Fuente.SUGERENCIA
            )
        elif accion is Accion.PEDIR:
            self.ctx.referencia_sugerida = None

        # PEDIR, MATIZAR, OTRA, o NEGAR tras una sugerencia
        if hay_sugerencia and accion in (Accion.OTRA, Accion.NEGAR, Accion.MATIZAR):
            self.ctx.rechazar_ultima()
        self.ctx.actualizar_peticion(intencion)
        if intencion.prenda_puesta_tipo or intencion.prenda_puesta_color:
            return self._resolver_referencia(intencion, Estado.BUSCAR)
        return Estado.BUSCAR

    def _aclarar(self) -> Estado:
        intencion = self._como_descripcion_puesta(self._escuchar_intencion())
        accion, obs = intencion.accion, self.ctx.prenda_actual
        pendiente = self.ctx.correccion_pendiente

        if accion is Accion.SALIR:
            return self._despedirse()
        if accion is Accion.DESCONOCIDA:
            return Estado.ACLARAR
        if accion is Accion.CONFIRMAR and pendiente:
            self._fijar_puesta(fusion.aplicar_correccion(obs, pendiente) or obs)
        elif accion is Accion.NEGAR and obs:
            self._fijar_puesta(fusion.confirmar(obs))
        elif intencion.prenda_puesta_tipo or intencion.prenda_puesta_color:
            self._fijar_puesta(fusion.aplicar_correccion(obs, intencion) or obs)
        else:
            self.salida.decir(f"Perdona, antes necesito aclararlo. {self.ctx.pregunta_aclaracion}")
            return Estado.ACLARAR

        self.ctx.correccion_pendiente = None
        self.ctx.insistencias = 0
        self.salida.decir(f"Vale, llevas {_desc(self.ctx.prenda_actual)}.")
        if self.ctx.peticion_hecha:
            return Estado.BUSCAR
        self.salida.decir("¿Qué quieres que te busque?")
        return Estado.ESCUCHA

    def _buscar(self) -> Estado:
        self._refrescar_prenda_actual()

        # Sin saber qué lleva en la zona que hace falta se pregunta; nunca se combinan dos
        # prendas de la misma zona
        pedida = self.ctx.peticion.zona
        actual = self.ctx.prenda_actual
        if actual is None or (pedida is not None and actual.zona is pedida):
            if pedida is None:
                self.salida.decir("No consigo ver qué llevas puesto. Dímelo, por ejemplo «llevo una sudadera gris».")
                return Estado.CONFIRMAR_PRENDA
            return self._pedir_referencia(pedida.complementaria())

        sugerencia = self._recomendar()
        if sugerencia is None and self.ctx.rechazadas:
            self.salida.decir(
                "Ya te he enseñado todas las opciones que encajan. "
                "Vuelvo a empezar con las que habías descartado."
            )
            self.ctx.rechazadas.clear()
            sugerencia = self._recomendar()
        if sugerencia is None:
            self.salida.decir(f"No tengo nada en tu armario para esa petición. {self._ayuda()}")
            self.ctx.peticion = Peticion()
            return Estado.ESCUCHA

        self.ctx.ultima_sugerencia = sugerencia
        self.ctx.historial.append(sugerencia)
        return Estado.MOSTRAR

    def _mostrar(self) -> Estado:
        sug = self.ctx.ultima_sugerencia
        self.salida.mostrar_sugerencia(sug)

        # Si es del mismo tipo y color que la anterior, «otro chino beige» para que no parezca la misma
        anterior = self.ctx.historial[-2].prenda if len(self.ctx.historial) > 1 else None
        igual = anterior is not None and (anterior.tipo, anterior.color) == (sug.prenda.tipo, sug.prenda.color)
        prenda = con_articulo(sug.prenda.tipo, sug.prenda.color, "otro" if igual else "un")

        # Si pidió más informal o más formal y no lo hay, se dice claro antes de enseñar lo más parecido
        relajadas = list(sug.restricciones_relajadas)
        if "el estilo" in relajadas and self.ctx.ajuste:
            relajadas.remove("el estilo")
            sentido = "informal" if self.ctx.ajuste < 0 else "formal"
            donde = "para abajo" if sug.prenda.zona is Zona.INFERIOR else "para arriba"
            frase = f"No tengo nada más {sentido} {donde}, así que te enseño lo más parecido: {prenda}. {sug.motivo}"
        else:
            frase = f"{self._elegir(PRESENTAR).format(prenda=prenda)} {sug.motivo}"
        if relajadas:
            frase += (
                " No tenía nada que cumpliera todo lo que pediste, así que no he tenido en cuenta "
                + " ni ".join(relajadas) + "."
            )
        self.salida.decir(f"{frase} {self._elegir(CERRAR)}")
        return Estado.ESCUCHA

    # ------------------------------------------------------------- auxiliares
    def _escuchar_intencion(self) -> Intencion:
        """Escucha al usuario aplicando la política de voz no entendida."""
        if self.ctx.fallos_voz >= self.cfg.max_fallos_voz:
            self.salida.decir("Sigo sin entenderte por voz. Escríbelo con el teclado, por favor.")
            texto = self.teclado("[teclado] tú > ")
            self.ctx.fallos_voz = 0
        else:
            texto = self.voz.escuchar()

        intencion = self.interprete.interpretar(texto or "")
        log.info("Usuario: %r -> %s", texto, intencion)

        # El intérprete con LLM dice quién ha entendido la frase, para saber cuándo se usan las reglas
        origen = getattr(self.interprete, "ultimo_origen", None)
        if origen:
            self.salida.aviso(f"[intérprete] {origen}")
        if intencion.accion is Accion.DESCONOCIDA:
            self.ctx.fallos_voz += 1
            if self.ctx.fallos_voz < self.cfg.max_fallos_voz:
                self.salida.decir(f"{self._elegir(NO_ENTENDIDO)} {self._ayuda()}")
        else:
            self.ctx.fallos_voz = 0
        return intencion

    @staticmethod
    def _como_descripcion_puesta(intencion: Intencion) -> Intencion:
        """Cuando preguntamos qué lleva, «una camisa blanca» describe lo puesto, no una petición."""
        if (
            intencion.accion in (Accion.PEDIR, Accion.MATIZAR)
            and not (intencion.prenda_puesta_tipo or intencion.prenda_puesta_color)
            and (intencion.tipo or intencion.color)
        ):
            return replace(
                intencion,
                accion=Accion.CORREGIR,
                prenda_puesta_tipo=intencion.tipo,
                prenda_puesta_color=intencion.color,
            )
        return intencion

    def _resolver_referencia(self, intencion: Intencion, siguiente: Estado) -> Estado:
        """Aplica la política de fusión cuando el usuario describe lo que lleva puesto."""
        # Si describe lo que lleva, deja de combinarse con la prenda sugerida
        self.ctx.referencia_sugerida = None
        obs = self.ctx.prenda_actual

        # «Llevo un vaquero» habla de la prenda de abajo aunque la referencia fuera la de arriba,
        # así que se compara con lo que se ve abajo y no se trata como una contradicción
        zona_dicha = TIPOS.get(intencion.prenda_puesta_tipo or "")
        if zona_dicha and (obs is None or obs.zona is not zona_dicha):
            obs = self._lo_que_lleva(zona_dicha, con_dudas=True)
            self.ctx.prenda_actual = obs
        resultado = fusion.evaluar_correccion(
            obs, intencion, self.cfg.umbral_vision_gana, self.ctx.insistencias
        )
        log.info("Fusión: %s", resultado.name)

        if resultado in (ResultadoFusion.SIN_CONFLICTO, ResultadoFusion.ACEPTAR_USUARIO):
            nueva = fusion.aplicar_correccion(obs, intencion)
            if nueva is None:
                self.salida.decir("¿Qué prenda llevas puesta? Por ejemplo: «llevo una sudadera gris».")
                return Estado.CONFIRMAR_PRENDA
            if obs is None or (nueva.tipo, nueva.color) != (obs.tipo, obs.color):
                self.salida.decir(f"Entendido, llevas {_desc(nueva)}.")
            self._fijar_puesta(nueva)
            self.ctx.insistencias = 0
            if siguiente is Estado.ESCUCHA:
                self.salida.decir("¿Qué quieres que te busque?")
            return siguiente

        if resultado is ResultadoFusion.GANA_VISION:
            self.ctx.insistencias += 1
            self.salida.decir(
                f"La cámara ve con bastante claridad {_desc(obs)}, así que sigo con eso. "
                "Si de verdad llevas otra cosa, dímelo otra vez."
            )
            return siguiente

        # PEDIR_ACLARACION: se pregunta cuál de las dos, con lo que dijo cada uno y sin mezclarlo
        self.ctx.correccion_pendiente = intencion
        self.ctx.pregunta_aclaracion = self._pregunta_aclaracion(obs, intencion)
        self.salida.decir(self.ctx.pregunta_aclaracion)
        return Estado.ACLARAR

    @staticmethod
    def _pregunta_aclaracion(obs: ObservacionVisual, intencion: Intencion) -> str:
        """«Dices que llevas un chino, pero yo veo un chándal negro. ¿Cuál es: el chino o el chándal?»"""
        tipo_dicho, color_dicho = intencion.prenda_puesta_tipo, intencion.prenda_puesta_color
        if tipo_dicho and tipo_dicho != obs.tipo:
            dicho = con_articulo(tipo_dicho, color_dicho)
            opciones = f"{con_articulo(tipo_dicho, None, 'el')} o {con_articulo(obs.tipo, None, 'el')}"
            return f"Dices que llevas {dicho}, pero yo veo {_desc(obs)}. ¿Cuál es: {opciones}?"

        # Solo discrepa el color
        dicho, visto = color_concordado(obs.tipo, color_dicho), color_concordado(obs.tipo, obs.color)
        prenda = con_articulo(obs.tipo, None, "tu")
        pronombre = "la" if obs.tipo in FEMENINOS else "lo"
        return f"Dices que {prenda} es {dicho}, pero yo {pronombre} veo {visto}. ¿De qué color es: {dicho} o {visto}?"

    def _esperar_observacion(self) -> ObservacionVisual | None:
        """Espera a ver una prenda con seguridad; si no llega, devuelve la mejor que haya visto."""
        # Mientras el usuario se coloca la cámara ve cosas a medias: no preguntamos por la primera
        mejor = None
        for intento in range(self.cfg.intentos_captura):
            obs = self.vision.observacion_actual()
            if obs is not None and obs.confianza >= self.cfg.umbral_confirmacion:
                return obs
            if obs is not None and (mejor is None or obs.confianza > mejor.confianza):
                mejor = obs
            if intento == 0:
                self.salida.aviso("Buscando tu prenda en la cámara...")
            time.sleep(self.cfg.espera_captura_s)
        return mejor

    def _refrescar_prenda_actual(self) -> None:
        """Elige con qué se combina lo pedido: «ese» es lo sugerido y, si no, lo que lleva puesto."""
        pedida = self.ctx.peticion.zona

        # «¿Y con ese pantalón…?»: la prenda sugerida que se señaló, si no es de la zona que se pide
        referencia = self.ctx.referencia_sugerida
        if referencia is not None and referencia.zona is not pedida:
            self.ctx.prenda_actual = referencia
            return

        # Si pide algo de abajo la referencia es lo de arriba, y al revés
        if pedida is not None:
            self.ctx.prenda_actual = self._lo_que_lleva(pedida.complementaria())
            return

        # Sin zona pedida, la prenda que mejor se sabe que lleva (lo corregido cuenta como seguro)
        conocidas = [p for p in (self._lo_que_lleva(zona) for zona in Zona) if p is not None]
        self.ctx.prenda_actual = max(conocidas, key=lambda p: p.confianza, default=None)

    def _lo_que_lleva(self, zona: Zona, con_dudas: bool = False) -> ObservacionVisual | None:
        """Prenda que lleva en una zona: lo que corrigió el usuario si sigue valiendo o lo que ve la cámara."""
        vista = self.vision.observacion_actual(zona)
        correccion = self.ctx.correcciones.get(zona)
        if correccion is not None:
            # Vale mientras la cámara vea lo mismo que cuando la hizo o, si no, durante la petición en curso
            misma = vista is not None and vista.tipo == correccion.visto
            if misma or correccion.peticion in (None, self.ctx.num_peticion):
                if correccion.peticion is None:
                    correccion.peticion = self.ctx.num_peticion
                return correccion.prenda
            del self.ctx.correcciones[zona]
        if vista is not None and (con_dudas or vista.confianza >= self.cfg.umbral_confirmacion):
            return vista
        return None

    def _fijar_puesta(self, prenda: ObservacionVisual | None) -> None:
        """Fija la prenda de referencia; si la dice el usuario, la apunta como corrección de su zona."""
        self.ctx.prenda_actual = prenda
        if prenda is not None and prenda.fuente is Fuente.USUARIO:
            vista = self.vision.observacion_actual(prenda.zona)
            self.ctx.correcciones[prenda.zona] = Correccion(prenda, vista.tipo if vista else None)

    def _nombra_la_sugerencia(self, intencion: Intencion) -> bool:
        """Indica si la prenda que nombra con «ese» o «esa» es la que se le acaba de sugerir."""
        sugerencia = self.ctx.ultima_sugerencia
        return (
            self.ctx.menciona_sugerencia
            and sugerencia is not None
            and intencion.prenda_puesta_tipo == sugerencia.prenda.tipo
            and intencion.accion in (Accion.PEDIR, Accion.MATIZAR, Accion.OTRA)
        )

    def _pedir_referencia(self, zona: Zona) -> Estado:
        """Pregunta qué lleva en una zona que la cámara no ve con seguridad."""
        self.ctx.zona_pendiente = zona
        donde = "abajo" if zona is Zona.INFERIOR else "arriba"
        obs = self.vision.observacion_actual(zona)
        if obs is not None:
            self.ctx.prenda_actual = obs
            self.salida.decir(
                f"Para combinarlo necesito saber qué llevas {donde}. Creo que es {_desc(obs)}, "
                "pero no lo veo bien. ¿Es correcto?"
            )
        else:
            ejemplo = "«llevo un vaquero azul»" if zona is Zona.INFERIOR else "«llevo una camiseta blanca»"
            self.salida.decir(
                f"Para combinarlo necesito saber qué llevas {donde}, pero no lo veo en la cámara. "
                f"Dímelo, por ejemplo {ejemplo}, o colócate para que se vea."
            )
        return Estado.CONFIRMAR_PRENDA

    def _recomendar(self):
        return self.recomendador.recomendar(
            self.ctx.prenda_actual, self.ctx.peticion, self.ctx.rechazadas
        )

    def _elegir(self, opciones: tuple[str, ...]) -> str:
        """Una de las formas de decir lo mismo, al azar."""
        return self._azar.choice(opciones)

    def _ayuda(self) -> str:
        """Qué puede decir el usuario según el momento de la conversación."""
        if self.ctx.ultima_sugerencia is not None:
            return "Puedes decirme «otra», «algo más informal», «más elegante» o «me lo quedo»."
        obs = self.ctx.prenda_actual
        if obs is None:
            return "Dime qué llevas, por ejemplo «llevo una sudadera gris», o pídeme algo como «quiero un vaquero azul»."

        # Con la prenda que lleva, el ejemplo es justo la pregunta que tiene sentido hacer
        esta = con_articulo(obs.tipo, None, "este")
        if obs.zona is Zona.SUPERIOR:
            return f"Prueba con «¿qué pantalón va con {esta}?» o «quiero algo informal para abajo»."
        return f"Prueba con «¿qué me pongo arriba con {esta}?» o «quiero una camiseta»."

    def _despedirse(self) -> Estado:
        self.salida.decir("¡Hasta luego!")
        return Estado.FIN
