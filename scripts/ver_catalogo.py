"""Hoja de contactos del catálogo: la foto de cada prenda con su tipo, color y estilo.
Compara el catálogo corregido a mano con unas etiquetas automáticas y marca en rojo las diferencias.
Esas etiquetas pueden ser las del alta o las de volver a pasar ahora las fotos por la visión.

    python scripts/ver_catalogo.py
    python scripts/ver_catalogo.py --automatico docs/evaluacion/alta_automatica.json
    python scripts/ver_catalogo.py --analizar docs/evaluacion/vision_clip.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFont, ImageOps

from asistente.config import cargar_config, ruta_proyecto
from asistente.vocabulario import NOMBRES_FORMALIDAD, visible

COLUMNAS = 6
FOTO = 240
ALTO_TEXTO = 70
MARGEN = 10
VERDE, ROJO, GRIS = (30, 120, 60), (190, 30, 30), (110, 110, 110)


def leer_argumentos() -> argparse.Namespace:
    """Opciones de la línea de comandos."""
    parser = argparse.ArgumentParser(description="Hoja con las fotos y etiquetas del catálogo")
    parser.add_argument("--automatico", help="JSON con las etiquetas del alta para compararlas")
    parser.add_argument("--analizar", help="pasar las fotos por la visión actual, guardar sus etiquetas en este JSON y compararlas")
    parser.add_argument("--salida", default="docs/evaluacion/hoja_catalogo.jpg", help="imagen a generar")
    parser.add_argument("--no-abrir", action="store_true", help="no abrir la imagen al terminar")
    return parser.parse_args()


def cargar_prendas(ruta: Path) -> list[dict]:
    """Prendas de un catálogo JSON tal como están escritas."""
    return json.loads(ruta.read_text(encoding="utf-8"))["prendas"]


def analizar(prendas: list[dict], carpeta: Path, config: dict, salida: Path) -> list[dict]:
    """Etiquetas que da ahora la visión a cada foto, guardadas con el formato del catálogo."""
    import cv2

    from asistente.catalogo import guardar_catalogo
    from asistente.vision.yolo_clip import VisionYoloClip

    print("Cargando los modelos de visión...")
    vision = VisionYoloClip(**config["vision"].get("yolo_clip", {}))
    metodo = config["vision"].get("yolo_clip", {}).get("metodo_color", "clip")
    etiquetas = []
    for prenda in prendas:
        lectura, _ = vision.analizar_prenda_suelta(cv2.imread(str(carpeta / prenda["imagen"])))
        etiquetas.append({
            "id": prenda["id"],
            "zona": lectura.zona.value,
            "tipo": lectura.tipo,
            "color": lectura.color or "gris",
            "formalidad": prenda["formalidad"],
            "imagen": prenda["imagen"],
            "confianza": round(lectura.confianza, 2),
        })

    comentario = f"Etiquetas de la visión actual (color: {metodo}) sobre las fotos del catálogo, sin corregir."
    salida.parent.mkdir(parents=True, exist_ok=True)
    guardar_catalogo(salida, {"_comentario": comentario, "prendas": etiquetas})
    print(f"Etiquetas de la visión guardadas en {salida}")
    return etiquetas


def etiqueta(prenda: dict) -> str:
    """Tipo y color legibles de una prenda."""
    return f"{visible(prenda['tipo'])} {visible(prenda['color'])}"


def ficha(prenda: dict, automatica: dict | None, carpeta: Path, letra, letra_peque) -> Image.Image:
    """Foto de una prenda con su etiqueta debajo."""
    ficha = Image.new("RGB", (FOTO, FOTO + ALTO_TEXTO), "white")
    ruta = carpeta / prenda.get("imagen", "")
    if ruta.is_file():
        foto = ImageOps.contain(ImageOps.exif_transpose(Image.open(ruta)).convert("RGB"), (FOTO, FOTO))
        ficha.paste(foto, ((FOTO - foto.width) // 2, 0))

    dibujo = ImageDraw.Draw(ficha)
    estilo = NOMBRES_FORMALIDAD.get(prenda["formalidad"], "?")
    dibujo.text((4, FOTO + 4), f"{prenda['id']} · {estilo}", fill=GRIS, font=letra_peque)

    # Verde si la visión acertó; si se corrigió a mano, debajo lo que había dicho la visión
    cambiada = automatica is not None and etiqueta(automatica) != etiqueta(prenda)
    dibujo.text((4, FOTO + 22), etiqueta(prenda), fill=ROJO if cambiada else VERDE, font=letra)
    if cambiada:
        dibujo.text((4, FOTO + 46), f"la visión dijo: {etiqueta(automatica)}", fill=ROJO, font=letra_peque)
    return ficha


def main() -> int:
    args = leer_argumentos()
    config = cargar_config(None)
    prendas = cargar_prendas(ruta_proyecto(config["catalogo"]["ruta"]))
    carpeta = ruta_proyecto(config["catalogo"]["carpeta_imagenes"])
    if args.analizar:
        automaticas = {p["id"]: p for p in analizar(prendas, carpeta, config, ruta_proyecto(args.analizar))}
    elif args.automatico:
        automaticas = {p["id"]: p for p in cargar_prendas(ruta_proyecto(args.automatico))}
    else:
        automaticas = {}

    # Fuente con tildes si el sistema la tiene; si no, la que trae Pillow
    try:
        letra, letra_peque = ImageFont.truetype("arial.ttf", 17), ImageFont.truetype("arial.ttf", 13)
    except OSError:
        letra, letra_peque = ImageFont.load_default(size=17), ImageFont.load_default(size=13)

    filas = -(-len(prendas) // COLUMNAS)
    hoja = Image.new(
        "RGB",
        (COLUMNAS * (FOTO + MARGEN) + MARGEN, filas * (FOTO + ALTO_TEXTO + MARGEN) + MARGEN),
        (235, 235, 235),
    )
    for i, prenda in enumerate(prendas):
        fila, columna = divmod(i, COLUMNAS)
        posicion = (MARGEN + columna * (FOTO + MARGEN), MARGEN + fila * (FOTO + ALTO_TEXTO + MARGEN))
        hoja.paste(ficha(prenda, automaticas.get(prenda["id"]), carpeta, letra, letra_peque), posicion)

    salida = ruta_proyecto(args.salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    hoja.save(salida, quality=90)
    if automaticas:
        aciertos = {
            "tipo": sum(automaticas[p["id"]]["tipo"] == p["tipo"] for p in prendas if p["id"] in automaticas),
            "color": sum(automaticas[p["id"]]["color"] == p["color"] for p in prendas if p["id"] in automaticas),
        }
        print(f"La visión acertó el tipo en {aciertos['tipo']} y el color en {aciertos['color']} de {len(automaticas)}")
    print(f"Hoja guardada en {salida}")

    # En Windows se abre con el visor de imágenes
    if not args.no_abrir and hasattr(os, "startfile"):
        os.startfile(salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
