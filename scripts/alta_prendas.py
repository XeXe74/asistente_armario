"""Alta de prendas en el catálogo a partir de fotos.
Pasa cada foto por la misma visión que la cámara en vivo (YOLO + CLIP + k-means) para que las etiquetas coincidan.
Copia las fotos a data/imagenes y añade las prendas al JSON, que después se puede corregir a mano.

    python scripts/alta_prendas.py ruta/a/fotos/
    python scripts/alta_prendas.py ruta/a/fotos/ --nuevo    # catálogo desde cero (borra el de ejemplo)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asistente.catalogo import cargar_catalogo, guardar_catalogo, siguiente_id
from asistente.config import cargar_config, ruta_proyecto
from asistente.vocabulario import FORMALIDAD_POR_TIPO, NOMBRES_FORMALIDAD, describir

EXTENSIONES = {".jpg", ".jpeg", ".png", ".webp"}
COMENTARIO = (
    "Generado por scripts/alta_prendas.py y corregible a mano. formalidad: 1 informal, "
    "2 intermedio, 3 formal. imagen: relativa a data/imagenes. revisar: confianza baja."
)


def huella(ruta: Path) -> str:
    """Hash del contenido de un fichero para no dar de alta la misma foto dos veces."""
    return hashlib.sha1(ruta.read_bytes()).hexdigest()


def leer_argumentos() -> argparse.Namespace:
    """Opciones de la línea de comandos."""
    parser = argparse.ArgumentParser(description="Alta de prendas desde fotos")
    parser.add_argument("fotos", nargs="+", help="fotos o carpetas con fotos de prendas")
    parser.add_argument("--nuevo", action="store_true", help="empezar un catálogo vacío en vez de añadir")
    parser.add_argument("--salida", help="catálogo JSON (por defecto, el de config.yaml)")
    parser.add_argument("--imagenes", help="carpeta de imágenes (por defecto, la de config.yaml)")
    parser.add_argument("--config", help="config.yaml alternativo")
    return parser.parse_args()


def buscar_fotos(entradas: list[str]) -> list[Path]:
    """Lista ordenada de fotos a partir de ficheros y carpetas."""
    fotos = []
    for entrada in map(Path, entradas):
        if entrada.is_dir():
            fotos += [f for f in sorted(entrada.iterdir()) if f.suffix.lower() in EXTENSIONES]
        elif entrada.suffix.lower() in EXTENSIONES:
            fotos.append(entrada)
        else:
            print(f"  Ignoro {entrada}: no es una foto ni una carpeta")
    return fotos


def main() -> int:
    args = leer_argumentos()
    config = cargar_config(args.config)
    ruta_catalogo = Path(args.salida) if args.salida else ruta_proyecto(config["catalogo"]["ruta"])
    carpeta = Path(args.imagenes) if args.imagenes else ruta_proyecto(config["catalogo"]["carpeta_imagenes"])
    umbral = config.get("fusion", {}).get("umbral_confirmacion", 0.6)

    fotos = buscar_fotos(args.fotos)
    if not fotos:
        print("No hay fotos que procesar.")
        return 1

    # Catálogo actual (o uno vacío) y huellas de las fotos que ya tiene
    if args.nuevo or not ruta_catalogo.is_file():
        datos = {"_comentario": COMENTARIO, "prendas": []}
    else:
        datos = json.loads(ruta_catalogo.read_text(encoding="utf-8"))
    prendas = datos.setdefault("prendas", [])
    vistas = {huella(carpeta / p["imagen"]) for p in prendas if (carpeta / p.get("imagen", "")).is_file()}

    # Los modelos se cargan después de comprobar las fotos, porque tardan
    import cv2
    from asistente.vision.yolo_clip import VisionYoloClip

    print("Cargando los modelos de visión...")
    cfg_vision = config["vision"]
    vision = VisionYoloClip(camara=cfg_vision.get("camara", 0), **cfg_vision.get("yolo_clip", {}))
    carpeta.mkdir(parents=True, exist_ok=True)

    nuevas = 0
    for foto in fotos:
        imagen = cv2.imread(str(foto))
        if imagen is None:
            print(f"  {foto.name}: no se puede leer, la salto")
            continue

        marca = huella(foto)
        if marca in vistas:
            print(f"  {foto.name}: ya estaba en el catálogo, la salto")
            continue

        # La misma visión que en vivo; si YOLO no ve nada, CLIP sobre la foto entera
        lectura, respaldo = vision.analizar_prenda_suelta(imagen)
        revisar = respaldo or lectura.color is None or lectura.confianza < umbral

        # Copiamos la foto con el id como nombre
        id_prenda = siguiente_id(prendas, lectura.zona)
        destino = f"{id_prenda}{foto.suffix.lower()}"
        shutil.copy2(foto, carpeta / destino)

        prenda = {
            "id": id_prenda,
            "zona": lectura.zona.value,
            "tipo": lectura.tipo,
            "color": lectura.color or "gris",
            "formalidad": FORMALIDAD_POR_TIPO.get(lectura.tipo, 2),
            "imagen": destino,
            "confianza": round(lectura.confianza, 2),
        }
        if revisar:
            prenda["revisar"] = True
        prendas.append(prenda)
        vistas.add(marca)
        nuevas += 1

        estilo = NOMBRES_FORMALIDAD[prenda["formalidad"]]
        aviso = "   <- revisar" if revisar else ""
        print(f"  {foto.name} -> {id_prenda}: {describir(prenda['tipo'], prenda['color'])} ({estilo}), confianza {prenda['confianza']}{aviso}")

    # Guardamos y comprobamos que el asistente lo puede cargar
    guardar_catalogo(ruta_catalogo, datos)
    cargar_catalogo(ruta_catalogo)
    print(f"\n{nuevas} prendas nuevas. Catálogo: {ruta_catalogo} ({len(prendas)} prendas)")
    if any(p.get("revisar") for p in prendas):
        print("Revisa a mano las marcadas con \"revisar\": true y borra la marca al corregirlas.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
