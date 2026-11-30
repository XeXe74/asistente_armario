"""Punto de entrada del asistente de armario.

    python main.py                  # usa config.yaml
    python main.py --consola        # sin ventana, todo por la terminal
    python main.py --sin-tts        # sin voz sintetizada
    python main.py --config otra.yaml
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any

from asistente.catalogo import cargar_catalogo
from asistente.config import cargar_config, ruta_proyecto
from asistente.nucleo import ConfigNucleo, MaquinaEstados
from asistente.presentacion.consola import SalidaConsola
from asistente.presentacion.tts import crear_motor_tts
from asistente.recomendador import RecomendadorReglas
from asistente.voz.interprete_reglas import InterpreteReglas


def crear_vision(cfg: dict[str, Any]):
    modo = cfg.get("modo", "simulada")
    if modo == "simulada":
        from asistente.vision.simulada import VisionSimulada

        return VisionSimulada(**cfg["simulada"])
    if modo == "yolo_clip":
        from asistente.vision.yolo_clip import VisionYoloClip

        print("Cargando los modelos de visión (la primera vez tarda más)...")
        return VisionYoloClip(camara=cfg.get("camara", 0), **cfg.get("yolo_clip", {}))
    raise ValueError(f"vision.modo desconocido: {modo}")


def crear_voz(cfg: dict[str, Any]):
    modo = cfg.get("modo", "teclado")
    if modo == "teclado":
        from asistente.voz.simulada import VozTeclado

        return VozTeclado()
    if modo == "whisper":
        from asistente.voz.whisper import VozWhisper

        print("Cargando el modelo de voz (la primera vez tarda más)...")
        return VozWhisper(**cfg.get("whisper", {}))
    raise ValueError(f"voz.modo desconocido: {modo}")


def crear_interprete(cfg: dict[str, Any]):
    modo = cfg.get("interprete", "reglas")
    if modo == "reglas":
        return InterpreteReglas()
    if modo == "llm":
        from asistente.voz.interprete_llm import InterpreteLLM

        return InterpreteLLM(**cfg.get("llm", {}))
    raise ValueError(f"voz.interprete desconocido: {modo}")


def crear_recomendador(config: dict[str, Any], catalogo, carpeta_imagenes, vision):
    """Recomendador por reglas; con el LLM activo, añade el orden por matiz con CLIP."""
    cfg = config.get("recomendador", {})
    llm = config.get("voz", {}).get("interprete") == "llm"
    if not (llm and cfg.get("matiz_clip", False)):
        return RecomendadorReglas(catalogo)

    from asistente.recomendador.matiz_clip import PuntuadorMatiz

    print("Preparando la comparación de matices con CLIP...")
    cfg_clip = config.get("vision", {}).get("yolo_clip", {})
    puntuador = PuntuadorMatiz.desde_config(catalogo, carpeta_imagenes, vision=vision, **cfg_clip)
    return RecomendadorReglas(catalogo, puntuador_matiz=puntuador)


def construir(config: dict[str, Any], sin_tts: bool = False, consola: bool = False):
    """Monta la máquina de estados y, si toca, la ventana. Devuelve (máquina, ventana o None)."""
    cfg_catalogo = config.get("catalogo", {})
    cfg_vision = config.get("vision", {})
    cfg_voz = config.get("voz", {})
    cfg_fusion = config.get("fusion", {})
    cfg_salida = config.get("salida", {})

    catalogo = cargar_catalogo(ruta_proyecto(cfg_catalogo.get("ruta", "data/catalogo.json")))
    carpeta_imagenes = ruta_proyecto(cfg_catalogo.get("carpeta_imagenes", "data/imagenes"))
    umbral_confirmacion = cfg_fusion.get("umbral_confirmacion", 0.6)
    motor_tts = None
    if cfg_salida.get("tts", True) and not sin_tts:
        motor_tts = crear_motor_tts(cfg_salida.get("velocidad_tts"))

    vision = crear_vision(cfg_vision)
    voz = crear_voz(cfg_voz)
    ventana = None

    # Con ventana, la voz y el teclado pasan por ella; sin ventana, por la terminal
    if not consola and cfg_salida.get("interfaz", "ventana") == "ventana":
        from asistente.presentacion.ventana import Ventana, VozVentana

        whisper = voz if cfg_voz.get("modo") == "whisper" else None
        ventana = Ventana(
            vision,
            carpeta_imagenes=carpeta_imagenes,
            motor_tts=motor_tts,
            umbral_confirmacion=umbral_confirmacion,
            push_to_talk=whisper is not None,
            escucha_automatica=whisper is not None and whisper.automatica,
        )
        salida, voz, extra = ventana, VozVentana(ventana, whisper), {"teclado": ventana.leer_texto}
    else:
        salida, extra = SalidaConsola(motor_tts=motor_tts, carpeta_imagenes=carpeta_imagenes), {}

    # El intérprete con LLM avisa en la conversación cuando el modelo está cargado
    interprete = crear_interprete(cfg_voz)
    if hasattr(interprete, "avisar_al_cargar"):
        interprete.avisar_al_cargar(lambda mensaje: salida.aviso(f"[intérprete] {mensaje}"))

    maquina = MaquinaEstados(
        vision=vision,
        voz=voz,
        interprete=interprete,
        recomendador=crear_recomendador(config, catalogo, carpeta_imagenes, vision),
        salida=salida,
        config=ConfigNucleo(
            umbral_confirmacion=umbral_confirmacion,
            umbral_vision_gana=cfg_fusion.get("umbral_vision_gana", 0.85),
            max_fallos_voz=cfg_voz.get("max_fallos", 2),
            intentos_captura=cfg_vision.get("intentos_captura", 5),
            espera_captura_s=cfg_vision.get("espera_captura_s", 0.5),
        ),
        **extra,
    )
    return maquina, ventana


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Asistente de armario multimodal")
    parser.add_argument("--config", help="ruta a un config.yaml alternativo")
    parser.add_argument("--sin-tts", action="store_true", help="no leer las respuestas en voz alta")
    parser.add_argument("--consola", action="store_true", help="usar la terminal en vez de la ventana")
    args = parser.parse_args(argv)

    # Que un carácter no representable en la consola no tumbe el programa
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    try:
        config = cargar_config(args.config)
        logging.basicConfig(
            level=config.get("log_nivel", "WARNING"),
            format="%(levelname)s %(name)s: %(message)s",
        )
        maquina, ventana = construir(config, sin_tts=args.sin_tts, consola=args.consola)
        if ventana is not None:
            ventana.ejecutar(maquina)
        else:
            maquina.ejecutar()
    except KeyboardInterrupt:
        print("\nHasta luego.")
    except (FileNotFoundError, ValueError, NotImplementedError, RuntimeError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
