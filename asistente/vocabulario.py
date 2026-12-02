"""Vocabulario común de tipos y colores de prenda.

Lo comparten el catálogo, el intérprete de voz, el recomendador y (en el
futuro) los prompts zero-shot de CLIP, para que todos usen las mismas
etiquetas. Las claves están normalizadas: minúsculas y sin tildes.
"""

from __future__ import annotations

import re
import unicodedata

from .modelos import Zona

# Tipo canónico -> zona
TIPOS: dict[str, Zona] = {
    "camiseta": Zona.SUPERIOR,
    "camisa": Zona.SUPERIOR,
    "polo": Zona.SUPERIOR,
    "sudadera": Zona.SUPERIOR,
    "jersey": Zona.SUPERIOR,
    "chaqueta": Zona.SUPERIOR,
    "vaquero": Zona.INFERIOR,
    "chino": Zona.INFERIOR,
    "cargo": Zona.INFERIOR,
    "pantalon de traje": Zona.INFERIOR,
    "chandal": Zona.INFERIOR,
    "pantalon corto": Zona.INFERIOR,
    "falda": Zona.INFERIOR,
}

# Formas que puede usar el usuario -> tipo canónico
SINONIMOS_TIPO: dict[str, str] = {
    **{t: t for t in TIPOS},
    "camisetas": "camiseta",
    "camisas": "camisa",
    "polos": "polo",
    "sudaderas": "sudadera",
    "jerseis": "jersey",
    "jersei": "jersey",
    "sueter": "jersey",
    "chaquetas": "chaqueta",
    "vaqueros": "vaquero",
    "tejano": "vaquero",
    "tejanos": "vaquero",
    "jeans": "vaquero",
    "chinos": "chino",
    "cargos": "cargo",
    "pantalon cargo": "cargo",
    "pantalones cargo": "cargo",
    "pantalones de traje": "pantalon de traje",
    "pantalon de vestir": "pantalon de traje",
    "pantalones de vestir": "pantalon de traje",
    "pantalones cortos": "pantalon corto",
    "bermudas": "pantalon corto",
    "shorts": "pantalon corto",
    "faldas": "falda",
}

# Palabras que indican solo la zona, sin tipo concreto
ZONAS_GENERICAS: dict[str, Zona] = {
    "pantalon": Zona.INFERIOR,
    "pantalones": Zona.INFERIOR,
    "parte de abajo": Zona.INFERIOR,
    "algo de abajo": Zona.INFERIOR,
    "parte de arriba": Zona.SUPERIOR,
    "algo de arriba": Zona.SUPERIOR,
    "prenda de arriba": Zona.SUPERIOR,
    "prenda de abajo": Zona.INFERIOR,
    "arriba": Zona.SUPERIOR,
    "abajo": Zona.INFERIOR,
}

COLORES: set[str] = {
    "negro", "blanco", "gris", "beige", "marino", "azul", "rojo", "verde",
    "amarillo", "marron", "rosa", "morado", "naranja",
}

SINONIMOS_COLOR: dict[str, str] = {
    **{c: c for c in COLORES},
    "negra": "negro", "negros": "negro", "negras": "negro",
    "blanca": "blanco", "blancos": "blanco", "blancas": "blanco",
    "grises": "gris",
    "crema": "beige", "caqui": "beige", "beis": "beige",
    "azul marino": "marino", "azul oscuro": "marino",
    "azules": "azul", "azul claro": "azul",
    "roja": "rojo", "rojos": "rojo", "rojas": "rojo", "granate": "rojo",
    "verdes": "verde",
    "amarilla": "amarillo", "amarillos": "amarillo", "amarillas": "amarillo",
    "marrones": "marron",
    "rosas": "rosa",
    "morada": "morado", "morados": "morado", "moradas": "morado", "lila": "morado",
    "naranjas": "naranja",
}

NOMBRES_FORMALIDAD = {1: "informal", 2: "intermedio", 3: "formal"}

# Formalidad provisional de cada tipo para el alta de prendas (se puede corregir en el JSON)
FORMALIDAD_POR_TIPO: dict[str, int] = {
    "camiseta": 1,
    "sudadera": 1,
    "chandal": 1,
    "pantalon corto": 1,
    "polo": 2,
    "jersey": 2,
    "chaqueta": 2,
    "vaquero": 1,
    "chino": 3,
    "cargo": 1,
    "falda": 2,
    "camisa": 3,
    "pantalon de traje": 3,
}

# Nombres en inglés para preguntar a CLIP el color: "a photo of a grey sweater"
COLOR_CLIP: dict[str, str] = {
    "negro": "black", "blanco": "white", "gris": "grey", "beige": "beige", "marino": "navy blue",
    "azul": "blue", "rojo": "red", "verde": "green", "amarillo": "yellow", "marron": "brown",
    "rosa": "pink", "morado": "purple", "naranja": "orange",
}
TIPO_CLIP: dict[str, str] = {
    "camiseta": "t-shirt", "camisa": "shirt", "polo": "polo shirt", "sudadera": "sweatshirt",
    "jersey": "sweater", "chaqueta": "jacket", "vaquero": "jeans", "chino": "chinos", "cargo": "cargo pants",
    "pantalon de traje": "suit trousers", "chandal": "sweatpants", "pantalon corto": "shorts",
    "falda": "skirt",
}

# Descripciones en inglés de cada tipo para CLIP zero-shot (se promedian)
PROMPTS_CLIP: dict[str, tuple[str, ...]] = {
    "camiseta": ("a photo of a t-shirt", "a person wearing a casual t-shirt"),
    "camisa": ("a photo of a button-up shirt with a collar", "a person wearing a dress shirt"),
    "polo": ("a photo of a polo shirt", "a person wearing a polo shirt with a small collar"),
    "sudadera": ("a photo of a hoodie or sweatshirt", "a person wearing a sweatshirt"),
    "jersey": ("a photo of a knitted sweater", "a person wearing a wool jumper"),
    "chaqueta": ("a photo of a jacket", "a person wearing a jacket or blazer"),
    "vaquero": ("a photo of blue jeans", "a person wearing denim jeans"),
    "chino": ("a photo of chino trousers", "a person wearing cotton chinos"),
    "cargo": ("a photo of cargo pants with side pockets", "a person wearing cargo trousers"),
    "pantalon de traje": ("a photo of suit trousers", "a person wearing formal dress pants"),
    "chandal": ("a photo of sweatpants", "a person wearing jogger track pants"),
    "pantalon corto": ("a photo of shorts", "a person wearing shorts"),
    "falda": ("a photo of a skirt", "a person wearing a skirt"),
}

# Cómo se muestran al usuario las etiquetas normalizadas
_VISIBLE: dict[str, str] = {
    "pantalon de traje": "pantalón de traje",
    "cargo": "pantalón cargo",
    "pantalon corto": "pantalón corto",
    "chandal": "chándal",
    "marino": "azul marino",
    "marron": "marrón",
}


def visible(etiqueta: str) -> str:
    return _VISIBLE.get(etiqueta, etiqueta)


# Tipos de prenda femeninos; el resto son masculinos
FEMENINOS = {"camiseta", "camisa", "sudadera", "chaqueta", "falda"}
# Colores que cambian con el género (negro, negra); el resto no cambian (gris, azul, beige...)
COLORES_CON_GENERO = {"negro", "blanco", "rojo", "amarillo", "morado"}
DETERMINANTES = {
    "un": ("un", "una"), "el": ("el", "la"), "este": ("este", "esta"), "tu": ("tu", "tu"),
    "otro": ("otro", "otra"),
}


def color_concordado(tipo: str, color: str) -> str:
    """'negra' para una sudadera y 'negro' para un vaquero; 'gris' o 'azul' no cambian."""
    if tipo in FEMENINOS and color in COLORES_CON_GENERO:
        return color[:-1] + "a"
    return visible(color)


def describir(tipo: str, color: str | None) -> str:
    """'sudadera negra', 'pantalón de traje gris': prenda y color con concordancia de género."""
    if not color:
        return visible(tipo)
    return f"{visible(tipo)} {color_concordado(tipo, color)}"


def con_articulo(tipo: str, color: str | None, determinante: str = "un") -> str:
    """'una sudadera negra', 'tu vaquero azul', 'esta camisa': con el determinante concordado."""
    masculino, femenino = DETERMINANTES[determinante]
    return f"{femenino if tipo in FEMENINOS else masculino} {describir(tipo, color)}"


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes, sin signos de puntuación y espacios simples."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto.lower())
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", re.sub(r"[^a-zñ0-9 ]", " ", sin_tildes)).strip()


def buscar_frase(texto_normalizado: str, opciones: dict[str, object]) -> object | None:
    """Devuelve el valor de la clave más larga que aparezca como frase completa."""
    relleno = f" {texto_normalizado} "
    for clave in sorted(opciones, key=len, reverse=True):
        if f" {clave} " in relleno:
            return opciones[clave]
    return None


def contiene(texto_normalizado: str, frases: tuple[str, ...] | set[str]) -> bool:
    relleno = f" {texto_normalizado} "
    return any(f" {f} " in relleno for f in frases)
