"""Color dominante de una prenda.
Agrupa los píxeles de la prenda con k-means y traduce el grupo más grande a uno de los colores del vocabulario.
La traducción se hace en HSV porque el tono separa mejor los colores que RGB con distintas luces.
"""

from __future__ import annotations

import colorsys


def nombre_color(r: int, g: int, b: int) -> str:
    """Devuelve el color del vocabulario más cercano a un RGB (0-255)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    h *= 360

    # Sin apenas saturación: escala de grises
    if v < 0.2:
        return "negro"
    if s < 0.15:
        if v > 0.75:
            return "blanco"
        return "gris" if v > 0.3 else "negro"

    # Rojos y rosas
    if h < 15 or h >= 345:
        if s < 0.5 and v > 0.7:
            return "rosa"
        return "rojo" if v > 0.35 else "marron"

    # Naranjas, marrones y beiges
    if h < 40:
        if v < 0.55:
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
