"""Color de una prenda.
Agrupa los píxeles de la prenda con k-means y traduce el grupo más grande a uno de los colores del vocabulario.
La traducción se hace en HSV porque el tono separa mejor los colores que RGB con distintas luces.
Ese color por reglas se combina con el que elige CLIP mirando la imagen entera (ver `combinar_color`).
"""

from __future__ import annotations

import colorsys


def nombre_color(r: int, g: int, b: int) -> str:
    """Devuelve el color del vocabulario más cercano a un RGB (0-255)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    h *= 360

    # Sin apenas saturación: escala de grises. El margen absorbe el tinte de luces de color sobre
    # prendas blancas o grises, a costa de confundir los colores pastel muy apagados
    if v < 0.2:
        return "negro"
    # Los beiges y cremas son neutros con un tono cálido; el tinte de la webcam es magenta, no cálido
    if 0.1 <= s < 0.22 and 20 <= h < 60 and v > 0.45:
        return "beige"
    if s < 0.22:
        if v > 0.55:
            return "blanco"
        return "gris" if v > 0.3 else "negro"

    # Rojos y rosas; el rojo oscuro que tira a magenta es granate, no marrón
    if h < 15 or h >= 345:
        if s < 0.5 and v > 0.7:
            return "rosa"
        return "rojo" if v > 0.35 or h >= 345 else "marron"

    # Naranjas, marrones y beiges
    if h < 40:
        if v < 0.5:
            return "marron"
        return "beige" if s < 0.45 else "naranja"

    # Amarillos
    if h < 70:
        if s < 0.4:
            return "beige"
        return "amarillo" if v > 0.5 else "verde"

    # Verdes
    if h < 180:
        return "verde"

    # Azules: el marino es un azul oscuro
    if h < 255:
        return "azul" if v > 0.45 else "marino"

    # Morados y rosas fuertes
    if h < 290:
        return "morado"
    return "rosa" if v > 0.5 else "morado"


def color_dominante(pixeles, k: int = 3) -> str | None:
    """Color del grupo más grande de píxeles (array N x 3 en BGR)."""
    import cv2
    import numpy as np

    if pixeles is None or len(pixeles) < k:
        return None

    # Con muchos píxeles basta una muestra para que k-means sea rápido
    datos = np.asarray(pixeles, dtype=np.float32).reshape(-1, 3)
    if len(datos) > 4000:
        indices = np.random.default_rng(0).choice(len(datos), 4000, replace=False)
        datos = datos[indices]

    criterio = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, etiquetas, centros = cv2.kmeans(datos, k, None, criterio, 3, cv2.KMEANS_PP_CENTERS)

    # El grupo con más píxeles es el color de la prenda
    mayor = np.bincount(etiquetas.ravel(), minlength=k).argmax()
    b, g, r = centros[mayor]
    return nombre_color(int(r), int(g), int(b))


def combinar_color(probs_clip: dict[str, float], color_reglas: str | None, duda: float = 0.6) -> str:
    """Color que elige CLIP; si duda entre sus dos mejores y las reglas son una de ellas, deciden las reglas."""
    primero, segundo = sorted(probs_clip, key=probs_clip.get, reverse=True)[:2]
    if probs_clip[primero] < duda and color_reglas in (primero, segundo):
        return color_reglas
    return primero
