"""Intérprete con un LLM local mediante Ollama.
Las frases cortas que entienden las reglas no pasan por el LLM; el resto se pasa a un JSON fijo.
El LLM solo extrae restricciones, nunca elige prendas, y si falla o tarda se usan las reglas.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import replace

from ..modelos import Accion, Intencion, Zona
from ..vocabulario import (
    COLORES,
    SINONIMOS_COLOR,
    SINONIMOS_TIPO,
    TIPOS,
    ZONAS_GENERICAS,
    contiene,
    normalizar,
)
from .interprete_reglas import PEDIR, InterpreteReglas, habla_de_ropa, respalda_final

log = logging.getLogger(__name__)

# Si Ollama no estaba al arrancar, cada cuánto se vuelve a comprobar
REINTENTO_S = 30
# Cargar el modelo en la gráfica desde cero tarda mucho más que responder una frase
PRECARGA_S = 180

TIPOS_JSON = [*TIPOS, None]
COLORES_JSON = [*sorted(COLORES), None]

# Palabras que respaldan en la frase la zona y el ajuste de estilo que devuelve el LLM
PALABRAS_ZONA = (*ZONAS_GENERICAS, "abajo", "arriba", "piernas", "pantalones", "pantalon")
PALABRAS_ESTILO = (
    "formal", "informal", "elegante", "arreglado", "arreglada", "de vestir", "casual", "comodo",
    "comoda", "deportivo", "deportiva", "serio", "seria", "sencillo", "sencilla", "sport",
)

# Esquema que restringe la salida del LLM al vocabulario del sistema
ESQUEMA = {
    "type": "object",
    "properties": {
        "accion": {"enum": [a.value for a in Accion]},
        "zona": {"enum": [z.value for z in Zona] + [None]},
        "tipo": {"enum": TIPOS_JSON},
        "color": {"enum": COLORES_JSON},
        "evitar_color": {"enum": COLORES_JSON},
        "formalidad": {"enum": [1, 2, 3, None]},
        "ajuste_formalidad": {"enum": [-1, 0, 1]},
        "prenda_puesta_tipo": {"enum": TIPOS_JSON},
        "prenda_puesta_color": {"enum": COLORES_JSON},
        "matiz": {"type": ["string", "null"]},
    },
    "required": [
        "accion", "zona", "tipo", "color", "evitar_color", "formalidad",
        "ajuste_formalidad", "prenda_puesta_tipo", "prenda_puesta_color", "matiz",
    ],
}

INSTRUCCIONES = f"""Conviertes en JSON lo que dice el usuario de un asistente de armario. El usuario lleva una prenda puesta y pide otra de su armario que combine. No respondes al usuario ni eliges prendas: solo rellenas los campos con lo que dice la frase.

- accion: pedir (petición nueva), matizar (cambia la petición en curso), otra (quiere otra opción), confirmar (acepta la prenda), negar (la rechaza), corregir (solo dice qué lleva puesto, sin pedir nada), salir (se despide o quiere terminar), desconocida (no tiene que ver con ropa). Si la frase no habla de ropa o no está claro qué quiere, desconocida.
- zona: superior o inferior, de la prenda que pide. "esto" es la prenda que lleva puesta.
- tipo: {", ".join(TIPOS)}.
- color y evitar_color: {", ".join(sorted(COLORES))}.
- formalidad: solo si menciona una ocasión o un estilo. 1 informal (casa, deporte, playa), 2 intermedio (clase, salir), 3 formal (boda, entrevista, reunión).
- ajuste_formalidad: -1 si pide algo más informal, 1 si más formal, 0 si no habla del estilo.
- prenda_puesta_tipo y prenda_puesta_color: lo que dice que lleva puesto.
- matiz: aspecto visual (claro, oscuro, estampado, rayas, ajustado) resumido en inglés. La ocasión no es un matiz.
Todo lo que la frase no diga va a null. No copies datos de los ejemplos."""


def _ejemplo(frase: str, **campos) -> list[dict]:
    """Par de mensajes usuario-asistente con el JSON completo de una frase."""
    datos = {campo: None for campo in ESQUEMA["required"]}
    datos.update({"ajuste_formalidad": 0, **campos})
    return [
        {"role": "user", "content": frase},
        {"role": "assistant", "content": json.dumps(datos, ensure_ascii=False)},
    ]


# Ejemplos de conversación: los modelos pequeños imitan mejor que siguen instrucciones
EJEMPLOS = [
    *_ejemplo(
        "¿qué pantalón me pongo con esto para una boda?", accion="pedir", zona="inferior",
        formalidad=3,
    ),
    *_ejemplo("algo que no sea negro", accion="matizar", evitar_color="negro"),
    *_ejemplo(
        "enséñame una camisa de rayas", accion="pedir", zona="superior", tipo="camisa",
        matiz="striped shirt",
    ),
    *_ejemplo(
        "llevo una sudadera gris, ¿qué me pongo abajo?", accion="pedir", zona="inferior",
        prenda_puesta_tipo="sudadera", prenda_puesta_color="gris",
    ),
    *_ejemplo(
        "esta no me convence, prefiero algo más clarito", accion="otra",
        matiz="light colored clothes",
    ),
    *_ejemplo("¿qué me recomiendas para esta prenda?", accion="pedir"),
    *_ejemplo(
        "¿qué me pongo con esta camisa negra?", accion="pedir", prenda_puesta_tipo="camisa",
        prenda_puesta_color="negro",
    ),
    *_ejemplo(
        "llevo puesta una camisa azul", accion="corregir", prenda_puesta_tipo="camisa",
        prenda_puesta_color="azul",
    ),
    *_ejemplo("que no, que es un polo", accion="corregir", prenda_puesta_tipo="polo"),
    *_ejemplo("pásame la siguiente", accion="otra"),
    *_ejemplo("ese no me gusta", accion="negar"),
    *_ejemplo("mejor en verde", accion="matizar", color="verde"),
    *_ejemplo("pon música de fondo", accion="desconocida"),
    *_ejemplo("hola, buenas tardes", accion="desconocida"),
    *_ejemplo("¿qué día es hoy?", accion="desconocida"),
    *_ejemplo("vale, ya he terminado, adiós", accion="salir"),
    *_ejemplo("me encanta, me la quedo", accion="confirmar"),
    *_ejemplo("busca algo cómodo para estar por casa", accion="pedir", formalidad=1),
    *_ejemplo("un poco más arreglado, porfa", accion="matizar", ajuste_formalidad=1),
    *_ejemplo(
        "quiero unos vaqueros azules para salir esta noche", accion="pedir", zona="inferior",
        tipo="vaquero", color="azul", formalidad=2,
    ),
]

# Acciones que terminan la conversación: solo se aceptan si también las detectan las reglas
FINALES = (Accion.SALIR, Accion.CONFIRMAR)


class InterpreteLLM:
    def __init__(
        self,
        modelo: str = "qwen2.5:3b",
        url: str = "http://localhost:11434",
        timeout_s: float = 8,
        max_palabras_reglas: int = 3,
        mantener_cargado: str = "30m",
        cliente=None,
        **_resto,
    ):
        """Conecta con Ollama y empieza a cargar el modelo en segundo plano."""
        self._modelo = modelo
        self._max_palabras = max_palabras_reglas
        self._mantener = mantener_cargado
        self._reglas = InterpreteReglas()
        self._url = url
        self._timeout = timeout_s
        self._disponible = True
        self._ultima_comprobacion = time.monotonic()
        # Con un cliente de prueba no hay nada que cargar
        self._cargado = threading.Event()
        self._cerrojo = threading.Lock()
        self._al_cargar = None
        self._mensaje_carga: str | None = None
        if cliente is not None:
            self._cargado.set()
        # Quién entendió la última frase y por qué, para que la interfaz lo muestre
        self.ultimo_origen: str | None = None
        if cliente is None:
            from ollama import Client

            cliente = Client(host=url, timeout=timeout_s)
            self._disponible = self._comprobar(cliente, url)
        self._cliente = cliente

    def interpretar(self, texto: str) -> Intencion:
        """Intención de la frase: reglas si es corta y la entienden, LLM si no."""
        reglas = self._reglas.interpretar(texto)
        corta = len(normalizar(texto or "").split()) <= self._max_palabras
        entendida = reglas.accion is not Accion.DESCONOCIDA
        if not texto:
            self.ultimo_origen = None
            return reglas
        if corta and entendida:
            self.ultimo_origen = "reglas (orden corta, no hace falta el LLM)"
            return reglas
        if not self._disponible and not self._reintentar():
            self.ultimo_origen = f"reglas: Ollama no está disponible en {self._url}"
            return reglas
        if not self._cargado.is_set():
            self.ultimo_origen = "reglas: el LLM todavía se está cargando en la gráfica"
            return reglas

        inicio = time.monotonic()
        try:
            intencion = self._consultar(texto)
        except Exception as e:
            motivo = self._motivo(e)
            log.warning("El LLM no ha respondido bien (%s); se usan las reglas", motivo)
            self.ultimo_origen = f"reglas: el LLM no ha respondido bien ({motivo})"
            return reglas
        segundos = f"{time.monotonic() - inicio:.1f} s".replace(".", ",")
        # Una pregunta que empieza por «qué» pide algo aunque Whisper se coma el verbo («¿qué va a como…?»)
        pregunta = "?" in texto or normalizar(texto).startswith("que ")
        pide = contiene(normalizar(texto), PEDIR) or pregunta

        # Las reglas ya son estrictas con confirmar y salir: si los detectan, la frase lo dice claro
        if reglas.accion in FINALES:
            self.ultimo_origen = f"reglas: {reglas.accion.value} dicho con claridad ({segundos})"
            return reglas

        # El modelo pequeño tiende a ver peticiones en cualquier frase: si no habla de ropa
        # («mañana tengo examen»), no se le hace caso
        if intencion.accion not in (Accion.DESCONOCIDA, *FINALES) and not habla_de_ropa(texto):
            self.ultimo_origen = f"reglas: descarto {intencion.accion.value} del LLM porque la frase no habla de ropa ({segundos})"
            return reglas

        # «Llevo una camiseta negra» solo describe lo puesto: si no hay ningún verbo de petición,
        # mandan las reglas aunque el LLM lo vea como una petición
        if reglas.accion is Accion.CORREGIR and intencion.accion in (Accion.PEDIR, Accion.MATIZAR) and not pide:
            self.ultimo_origen = f"reglas: solo describes lo que llevas ({segundos})"
            return reglas

        # Si el LLM no la entiende pero las reglas sí, o cierra la conversación sin que
        # las reglas lo confirmen, mandan las reglas
        if intencion.accion is Accion.DESCONOCIDA and entendida:
            self.ultimo_origen = f"reglas: el LLM no ha entendido la frase ({segundos})"
            return reglas
        # Confirmar o salir terminan la conversación: solo se aceptan si la frase lo dice con claridad
        final = intencion.accion in FINALES
        if final and reglas.accion is not intencion.accion and not respalda_final(texto, intencion.accion):
            self.ultimo_origen = f"reglas: descarto {intencion.accion.value} del LLM porque la frase no lo dice ({segundos})"
            return reglas

        # Las reglas son precisas cuando reconocen restricciones o un verbo de petición
        # («¿qué me recomiendas…?»); entonces el LLM solo las completa. Salvo que el LLM vea una
        # corrección sin petición: «mi sudadera es gris, no blanca» nombra una prenda pero no pide nada
        corrige = intencion.accion is Accion.CORREGIR and not pide
        if not corrige and (_tiene_restricciones(reglas) or (reglas.accion is Accion.PEDIR and pide)):
            intencion = completar(reglas, intencion)
            self.ultimo_origen = f"LLM completando a las reglas ({segundos})"
        else:
            self.ultimo_origen = f"LLM ({segundos})"
        log.info("LLM: %r -> %s", texto, intencion)
        return intencion

    def avisar_al_cargar(self, funcion) -> None:
        """Llama a `funcion(mensaje)` cuando termine la carga del modelo, o ya si ha terminado."""
        with self._cerrojo:
            self._al_cargar = funcion
            mensaje, self._mensaje_carga = self._mensaje_carga, None
        if mensaje:
            funcion(mensaje)

    def _anunciar_carga(self, mensaje: str) -> None:
        """Entrega el resultado de la carga a quien lo haya pedido o lo guarda para después."""
        with self._cerrojo:
            funcion = self._al_cargar
            if funcion is None:
                self._mensaje_carga = mensaje
        if funcion is not None:
            funcion(mensaje)

    def _reintentar(self) -> bool:
        """Vuelve a buscar Ollama si hace rato que no se comprueba, por si se ha abierto después."""
        if time.monotonic() - self._ultima_comprobacion < REINTENTO_S:
            return False
        self._ultima_comprobacion = time.monotonic()
        self._disponible = self._comprobar(self._cliente, self._url)
        return self._disponible

    def _motivo(self, error: Exception, limite: float | None = None) -> str:
        """Explicación corta de por qué ha fallado una consulta."""
        nombre = type(error).__name__
        if "Timeout" in nombre or "timed out" in str(error):
            return f"tardó más de {limite or self._timeout:g} s"
        if isinstance(error, ConnectionError) or "Connect" in nombre:
            return "se ha perdido la conexión con Ollama"
        if isinstance(error, (json.JSONDecodeError, ValueError, KeyError)):
            return f"respuesta no válida: {error}"
        return f"{nombre}: {error}"

    def _consultar(self, texto: str, cliente=None) -> Intencion:
        """Pide al LLM el JSON de la frase y lo valida."""
        respuesta = (cliente or self._cliente).chat(
            model=self._modelo,
            messages=[
                {"role": "system", "content": INSTRUCCIONES},
                *EJEMPLOS,
                {"role": "user", "content": texto},
            ],
            format=ESQUEMA,
            options={"temperature": 0},
            keep_alive=self._mantener,
        )
        return validar(json.loads(respuesta["message"]["content"]), texto)

    def _comprobar(self, cliente, url: str) -> bool:
        """Indica si Ollama y el modelo están disponibles y, si lo están, precarga el modelo."""
        try:
            cliente.show(self._modelo)
        except ConnectionError:
            print(f"Aviso: no se puede conectar con Ollama en {url}. Se usan las reglas.")
            return False
        except Exception:
            print(f"Aviso: falta el modelo {self._modelo} (ollama pull). Se usan las reglas.")
            return False

        # La primera consulta carga el modelo en memoria; así no la paga el usuario
        self._cargado.clear()
        threading.Thread(target=self._precargar, args=(url,), daemon=True).start()
        return True

    def _precargar(self, url: str) -> None:
        """Carga el modelo con una consulta de verdad, con un margen de tiempo propio."""
        from ollama import Client

        # Una consulta completa deja procesadas las instrucciones y los ejemplos, que son
        # iguales en todas las frases; así la primera frase del usuario no paga ese trabajo
        inicio = time.monotonic()
        try:
            self._consultar("hola", Client(host=url, timeout=PRECARGA_S))
            segundos = f"{time.monotonic() - inicio:.1f}".replace(".", ",")
            mensaje = f"LLM listo: {self._modelo} cargado en {segundos} s"
            log.info(mensaje)
        except Exception as e:
            mensaje = f"no se ha podido cargar el LLM ({self._motivo(e, PRECARGA_S)}); se intentará con cada frase"
            log.warning(mensaje)
        self._cargado.set()
        self._anunciar_carga(mensaje)


def validar(datos: dict, texto: str) -> Intencion:
    """Convierte el JSON del LLM en una Intencion, quedándose solo con lo que respalda la frase."""
    t = normalizar(texto)
    accion = Accion(datos.get("accion"))
    puesta_tipo = _respaldado(datos.get("prenda_puesta_tipo"), SINONIMOS_TIPO, t)
    puesta_color = _respaldado(datos.get("prenda_puesta_color"), SINONIMOS_COLOR, t)

    # Una corrección que no dice qué lleva puesto no corrige nada: el modelo la confunde con pedir
    if accion is Accion.CORREGIR and not (puesta_tipo or puesta_color):
        accion = Accion.PEDIR
    evitar = _respaldado(datos.get("evitar_color"), SINONIMOS_COLOR, t)

    # Lo pedido no puede ser lo mismo que lo puesto salvo que la frase lo repita
    tipo = _respaldado(datos.get("tipo"), SINONIMOS_TIPO, t, excluir=puesta_tipo)
    color = _respaldado(datos.get("color"), SINONIMOS_COLOR, t, excluir=puesta_color)
    if color == evitar:
        color = None

    # La zona del LLM solo vale si la frase habla de arriba o abajo
    if tipo:
        zona = TIPOS[tipo]
    elif contiene(t, PALABRAS_ZONA):
        zona = _zona(datos.get("zona"))
    else:
        zona = None

    formalidad = datos.get("formalidad") if datos.get("formalidad") in (1, 2, 3) else None
    ajuste = datos.get("ajuste_formalidad") if datos.get("ajuste_formalidad") in (-1, 1) else 0
    if not (contiene(t, ("mas", "menos")) and contiene(t, PALABRAS_ESTILO)):
        ajuste = 0
    matiz = datos.get("matiz")
    matiz = matiz.strip()[:80] if isinstance(matiz, str) and matiz.strip() else None
    return Intencion(
        accion,
        texto,
        zona=zona,
        tipo=tipo,
        color=color,
        formalidad=formalidad,
        ajuste_formalidad=ajuste,
        evitar_color=evitar,
        matiz=matiz,
        prenda_puesta_tipo=puesta_tipo,
        prenda_puesta_color=puesta_color,
    )


def completar(reglas: Intencion, llm: Intencion) -> Intencion:
    """Intención de las reglas completada con la ocasión, el matiz y lo puesto según el LLM."""
    formalidad = reglas.formalidad
    if formalidad is None and not reglas.ajuste_formalidad and llm.formalidad in (1, 3):
        formalidad = llm.formalidad
    puesta_tipo = reglas.prenda_puesta_tipo or llm.prenda_puesta_tipo
    puesta_color = reglas.prenda_puesta_color or llm.prenda_puesta_color
    texto = normalizar(reglas.texto or "")

    # Lo que las reglas no han encontrado lo pone el LLM (ya comprobado contra la frase):
    # en «¿y con esta camisa qué me pongo abajo?» las reglas no ven la zona tras el «con»
    tipo = reglas.tipo or llm.tipo
    zona = reglas.zona or llm.zona
    color = reglas.color or llm.color

    # Una prenda nombrada una sola vez no puede ser a la vez la pedida y la puesta, y gana que la
    # lleva, sea quien sea el que la tomó por pedida: las reglas en «¿qué va a como esta
    # sudadera?» (Whisper se comió el «con») o el LLM en «¿qué va con esta sudadera blanca?»
    if tipo and tipo == puesta_tipo and _apariciones(tipo, SINONIMOS_TIPO, texto) < 2:
        tipo = None
        # La zona salía de esa prenda, salvo que las reglas la oyeran aparte («arriba», «abajo»)
        zona = reglas.zona if reglas.tipo is None else None
    if color and color == puesta_color and _apariciones(color, SINONIMOS_COLOR, texto) < 2:
        color = None
    return replace(
        reglas,
        tipo=tipo,
        zona=zona,
        color=color,
        evitar_color=reglas.evitar_color or llm.evitar_color,
        formalidad=formalidad,
        matiz=reglas.matiz or llm.matiz,
        prenda_puesta_tipo=puesta_tipo,
        prenda_puesta_color=puesta_color,
    )


def _tiene_restricciones(intencion: Intencion) -> bool:
    """Indica si la intención trae alguna restricción sobre la prenda pedida."""
    return any((
        intencion.zona, intencion.tipo, intencion.color, intencion.evitar_color,
        intencion.formalidad, intencion.ajuste_formalidad,
    ))


def _respaldado(
    valor, sinonimos: dict[str, str], texto: str, excluir: str | None = None
) -> str | None:
    """Etiqueta canónica del valor si alguna de sus formas aparece en la frase; si no, None."""
    if not isinstance(valor, str):
        return None
    etiqueta = sinonimos.get(normalizar(valor))
    apariciones = _apariciones(etiqueta, sinonimos, texto)
    if apariciones == 0 or (etiqueta == excluir and apariciones < 2):
        return None
    return etiqueta


def _apariciones(etiqueta: str | None, sinonimos: dict[str, str], texto: str) -> int:
    """Veces que aparece en la frase (ya normalizada) alguna forma de una etiqueta."""
    relleno = f" {texto} "
    return sum(relleno.count(f" {k} ") for k, v in sinonimos.items() if v == etiqueta)


def _zona(valor) -> Zona | None:
    """Zona válida o None."""
    try:
        return Zona(valor)
    except ValueError:
        return None
