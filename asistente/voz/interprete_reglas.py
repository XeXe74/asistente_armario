"""Intérprete por reglas (palabras clave).

Resuelve las órdenes cortas y sirve de respaldo cuando el LLM falla o tarda.
"""

from __future__ import annotations

import re

from ..modelos import Accion, Intencion, Zona
from ..vocabulario import (
    SINONIMOS_COLOR,
    SINONIMOS_TIPO,
    TIPOS,
    ZONAS_GENERICAS,
    buscar_frase,
    contiene,
    normalizar,
)

SALIR = ("salir", "adios", "terminar", "termina", "hasta luego", "apagar", "acabar")
# Despedidas que no dejan lugar a dudas aunque la frase sea larga
SALIR_CLARO = ("hasta luego", "adios", "ya esta", "he terminado", "eso es todo", "nada mas")
OTRA = ("otra", "otro", "siguiente", "cambia", "cambiala", "diferente", "distinta", "distinto")
PEDIR = (
    "combina", "combinan", "va con", "pega", "pegan", "quiero", "dame", "busca", "buscame",
    "recomienda", "recomiendame", "sugiere", "sugiereme", "me pongo", "ponerme", "necesito",
    "va mejor", "va bien con", "queda con", "queda mejor", "pongo con", "conjunto", "conjuntar",
    "recomiendas", "recomendarias", "aconsejas", "aconsejame", "sugieres", "me pondrias",
    "combino", "combinar", "combinaria", "pasame", "sacame", "ensename", "muestrame",
)
CONFIRMAR = (
    "si", "vale", "perfecto", "genial", "me gusta", "correcto", "eso es", "me lo quedo",
    "me la quedo", "de acuerdo", "ok", "okay", "claro",
)
# Expresiones de quedarse con la prenda que no dejan lugar a dudas aunque la frase sea larga
CONFIRMAR_CLARO = ("me lo quedo", "me la quedo", "me los quedo", "me las quedo", "me quedo con")
# Palabras con las que suele empezar una confirmación larga («vale, esa está bien»)
CONFIRMAR_INICIO = (
    "vale", "perfecto", "genial", "me gusta", "correcto", "eso es", "de acuerdo", "ok", "okay", "claro",
)
# Las acciones que terminan la conversación solo se aceptan con una palabra suelta en frases así de cortas
MAX_PALABRAS_FINAL = 3
NEGAR = ("no", "incorrecto", "tampoco", "no me gusta", "nop")
# Tras el «con», estas expresiones describen la prenda puesta y un «arriba» suelto, la pedida
ZONA_SUELTA = {"arriba": Zona.SUPERIOR, "abajo": Zona.INFERIOR}
ZONA_PUESTA = {
    **{frase: zona for frase, zona in ZONAS_GENERICAS.items() if frase not in ZONA_SUELTA},
    "lo de arriba": Zona.SUPERIOR,
    "lo de abajo": Zona.INFERIOR,
}
# Rechazos claros aunque no estén al principio de una frase larga
NEGAR_CLARO = ("no me gusta", "no me convence", "esa no", "ese no", "tampoco")
# Palabras que indican que la frase habla de ropa aunque no nombre ninguna prenda. Sin «esta»
# ni «estas», que sin tildes también son el verbo («¿cómo estás?»)
SOBRE_ROPA = (
    "prenda", "prendas", "ropa", "conjunto", "look", "esto",
    "llevo", "ponerme", "pongo", "pondria", "vestir", "visto", "boda", "entrevista", "fiesta",
    "gimnasio", "trabajo", "playa", "deporte", "cena", "clase", "oficina", "casa", "oscuro", "oscura", "claro", "clara", "clarito", "rayas",
    "estampado", "estampada", "liso", "lisa", "ajustado", "ancho", "parte",
)
# Marcadores de que el usuario describe lo que lleva puesto
CORRECCION = (
    "llevo", "tengo puesto", "tengo puesta", "tengo puestos", "tengo puestas",
    "es un", "es una", "son unos", "son unas",
)
MAS_INFORMAL = (
    "mas informal", "menos formal", "mas casual", "mas comodo", "mas deportivo",
    "menos arreglado", "menos elegante", "menos de vestir",
)
MAS_FORMAL = (
    "mas formal", "menos informal", "mas elegante", "mas arreglado", "mas de vestir",
    "menos casual", "menos deportivo",
)
INFORMAL = ("informal", "casual", "comodo", "deportivo")
FORMAL = ("formal", "elegante", "arreglado", "de vestir")

# Marcadores de un color que el usuario no quiere ("algo que no sea negro")
NO_COLOR = (
    "que no sea", "que no sean", "no sea", "no sean", "no quiero nada", "no quiero",
    "nada de", "nada", "sin", "no en", "menos",
)


def habla_de_ropa(texto: str) -> bool:
    """Indica si la frase tiene algo que ver con la ropa: una prenda, un color, una zona, un estilo..."""
    t = normalizar(texto or "")
    listas = (SINONIMOS_TIPO, SINONIMOS_COLOR, ZONAS_GENERICAS, PEDIR, OTRA, MAS_FORMAL, MAS_INFORMAL,
              FORMAL, INFORMAL, SOBRE_ROPA)
    return any(contiene(t, tuple(lista)) for lista in listas)


def respalda_final(texto: str, accion: Accion) -> bool:
    """Indica si una frase respalda con claridad una acción que termina la conversación."""
    t = normalizar(texto or "")
    if accion is Accion.SALIR:
        return contiene(t, SALIR_CLARO) or t.split()[:1] in (["salir"], ["terminar"], ["apagar"])
    if accion is not Accion.CONFIRMAR:
        return False
    if contiene(t, CONFIRMAR_CLARO):
        return True

    # Empieza afirmando. El «si» sin tilde del principio suele ser condicional («si quieres...»),
    # así que solo vale con tilde, como lo escribe Whisper cuando es una afirmación
    inicio = (texto or "").strip().lstrip("¡¿\"' ").lower()
    if re.match(r"sí(\W|$)", inicio):
        return True
    return any(t == f or t.startswith(f + " ") for f in CONFIRMAR_INICIO)


def _posicion_primera(texto: str, frases: tuple[str, ...]) -> int:
    relleno = f" {texto} "
    posiciones = [relleno.find(f" {f} ") for f in frases if f" {f} " in relleno]
    return min(posiciones) if posiciones else -1


def _color_evitado(texto: str) -> tuple[str | None, str]:
    """Color que sigue a una negación y el texto sin esa parte, para no tomarlo como pedido."""
    relleno = f" {texto} "
    for marcador in sorted(NO_COLOR, key=len, reverse=True):
        pos = relleno.find(f" {marcador} ")
        if pos < 0:
            continue
        inicio = pos + len(marcador) + 2
        palabras = relleno[inicio:].split()

        # El color debe aparecer en las palabras siguientes ("nada de color negro")
        for n in range(1, min(len(palabras), 4) + 1):
            color = buscar_frase(" ".join(palabras[:n]), SINONIMOS_COLOR)
            if color:
                resto = relleno[:pos] + " " + " ".join(palabras[n:])
                return color, " ".join(resto.split())
    return None, texto


def _segmento_correccion(texto: str) -> str | None:
    """Texto que sigue al último marcador de corrección ("llevo ...", "es una ...")."""
    relleno = f" {texto} "
    mejor = -1
    largo = 0
    for marcador in CORRECCION:
        pos = relleno.rfind(f" {marcador} ")
        if pos > mejor:
            mejor, largo = pos, len(marcador) + 2
    return relleno[mejor + largo:].strip() if mejor >= 0 else None


class InterpreteReglas:
    def interpretar(self, texto: str) -> Intencion:
        t = normalizar(texto or "")
        if not t:
            return Intencion(Accion.DESCONOCIDA, texto)

        # «Quiero algo para salir de fiesta» no es una despedida: en frases largas hace falta algo claro
        corta = len(t.split()) <= MAX_PALABRAS_FINAL
        if (corta and contiene(t, SALIR)) or respalda_final(texto, Accion.SALIR):
            return Intencion(Accion.SALIR, texto)

        # «mi sudadera es gris, no blanca» describe lo que lleva: el color que va antes del «no»
        descripcion = re.search(r"\bmi (.+?) es (.+)", t)
        if descripcion:
            tipo = buscar_frase(descripcion.group(1), SINONIMOS_TIPO)
            color = buscar_frase(f" {descripcion.group(2)} ".split(" no ")[0], SINONIMOS_COLOR)
            if color:
                return Intencion(Accion.CORREGIR, texto, prenda_puesta_tipo=tipo, prenda_puesta_color=color)

        # "llevo una camisa blanca" / "no es una camiseta, es una sudadera"
        segmento = _segmento_correccion(t)
        if segmento is not None:
            tipo = buscar_frase(segmento, SINONIMOS_TIPO)
            color = buscar_frase(segmento, SINONIMOS_COLOR)
            if tipo or color:
                return Intencion(
                    Accion.CORREGIR, texto, prenda_puesta_tipo=tipo, prenda_puesta_color=color
                )

        # "¿qué pantalón va con esta camisa roja?": lo que va tras "con" describe
        # lo que lleva puesto (referencia), no lo que pide.
        # También «¿qué me recomiendas para ese jersey?»: lo que va tras «para ese» es la referencia
        partes = re.split(r" con | para (?:ese|esa|este|esta|esto) ", f" {t} ", maxsplit=1)
        pedido, referencia = partes[0], (partes[1] if len(partes) > 1 else "")
        pedido, referencia = pedido.strip(), referencia.strip()
        evitar_color, pedido = _color_evitado(pedido)

        tipo = buscar_frase(pedido, SINONIMOS_TIPO)
        zona: Zona | None = TIPOS[tipo] if tipo else buscar_frase(pedido, ZONAS_GENERICAS)
        # Tras el «con», lo que nombra una zona es lo que lleva y se pide la otra («con este
        # pantalón», «con esta parte de arriba»); solo un «arriba» o «abajo» suelto es lo que
        # pide: «y con ese pantalón, ¿qué me pongo arriba?»
        if zona is None and referencia:
            puesta = buscar_frase(referencia, ZONA_PUESTA)
            zona = puesta.complementaria() if puesta else buscar_frase(referencia, ZONA_SUELTA)
        color = buscar_frase(pedido, SINONIMOS_COLOR)
        ajuste = -1 if contiene(t, MAS_INFORMAL) else 1 if contiene(t, MAS_FORMAL) else 0
        formalidad = None
        if not ajuste:
            formalidad = 1 if contiene(t, INFORMAL) else 3 if contiene(t, FORMAL) else None
        hay_restricciones = any((zona, color, formalidad, ajuste, evitar_color))
        ref_tipo = buscar_frase(referencia, SINONIMOS_TIPO) if referencia else None
        ref_color = buscar_frase(referencia, SINONIMOS_COLOR) if referencia else None

        def con(accion: Accion) -> Intencion:
            return Intencion(
                accion, texto, zona=zona, tipo=tipo, color=color,
                formalidad=formalidad, ajuste_formalidad=ajuste, evitar_color=evitar_color,
                prenda_puesta_tipo=ref_tipo, prenda_puesta_color=ref_color,
            )

        if contiene(t, OTRA):
            return con(Accion.OTRA)
        # «Me quedo con este pantalón» nombra una prenda pero acepta, no pide
        if contiene(t, CONFIRMAR_CLARO) and not contiene(t, PEDIR):
            return Intencion(Accion.CONFIRMAR, texto)
        if zona or contiene(t, PEDIR):
            return con(Accion.PEDIR)
        if hay_restricciones:
            return con(Accion.MATIZAR)

        # En frases largas un «sí», «vale» o «claro» puede ir dirigido a cualquiera: las reglas
        # solas solo confirman con una expresión inequívoca; empezar afirmando solo respalda al LLM
        # Un «no» en mitad de una frase larga («estoy hablando solo, no me hagas caso») no rechaza nada
        pos_no = _posicion_primera(t, NEGAR)
        if not corta and pos_no != 0:
            pos_no = _posicion_primera(t, NEGAR_CLARO)
        pos_si = _posicion_primera(t, CONFIRMAR if corta else CONFIRMAR_CLARO)
        if pos_no >= 0 and (pos_si < 0 or pos_no <= pos_si):
            return Intencion(Accion.NEGAR, texto)
        if pos_si >= 0:
            return Intencion(Accion.CONFIRMAR, texto)

        return Intencion(Accion.DESCONOCIDA, texto)
