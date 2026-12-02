"""Mide cuántas frases entiende bien el intérprete: solo reglas, solo LLM y la combinación de los dos.
Las frases y lo esperado están en docs/evaluacion/frases_interprete.json. Necesita Ollama en marcha.

    python scripts/evaluar_interprete.py
    python scripts/evaluar_interprete.py --modelo qwen2.5:7b
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asistente.config import cargar_config, ruta_proyecto
from asistente.modelos import Intencion
from asistente.voz.interprete_llm import InterpreteLLM
from asistente.voz.interprete_reglas import InterpreteReglas

CAMPOS = (
    "zona", "tipo", "color", "evitar_color", "formalidad", "ajuste_formalidad",
    "prenda_puesta_tipo", "prenda_puesta_color",
)


def leer_argumentos() -> argparse.Namespace:
    """Opciones de la línea de comandos."""
    parser = argparse.ArgumentParser(description="Evaluación del intérprete")
    parser.add_argument("--frases", default="docs/evaluacion/frases_interprete.json")
    parser.add_argument("--modelo", help="modelo de Ollama (por defecto, el de config.yaml)")
    return parser.parse_args()


def valor(intencion: Intencion, campo: str):
    """Valor de un campo de la intención como texto o número, para comparar con el JSON."""
    dato = getattr(intencion, campo)
    return getattr(dato, "value", dato)


def fallos(intencion: Intencion, esperado: dict) -> list[str]:
    """Diferencias entre la intención y lo esperado (vacía si acierta)."""
    errores = []
    if valor(intencion, "accion") not in esperado["accion"].split("|"):
        errores.append(f"accion={valor(intencion, 'accion')}")
    for campo in CAMPOS:
        if campo in esperado and valor(intencion, campo) != esperado[campo]:
            errores.append(f"{campo}={valor(intencion, campo)}")
    return errores


def main() -> int:
    args = leer_argumentos()
    sys.stdout.reconfigure(encoding="utf-8")
    frases = json.loads(ruta_proyecto(args.frases).read_text(encoding="utf-8"))["frases"]
    cfg_llm = dict(cargar_config(None)["voz"]["llm"])
    if args.modelo:
        cfg_llm["modelo"] = args.modelo

    reglas = InterpreteReglas()
    llm = InterpreteLLM(**cfg_llm)
    if not llm._cargado.wait(300) or not llm._disponible:
        print("Ollama no está disponible")
        return 1

    # Tres formas de interpretar: reglas solas, LLM solo (validado) y la combinación que usa el asistente
    metodos = {"reglas": reglas.interpretar, "llm": llm._consultar, "combinado": llm.interpretar}
    aciertos = {nombre: 0 for nombre in metodos}
    tiempos = []
    for caso in frases:
        linea = []
        for nombre, interpretar in metodos.items():
            inicio = time.monotonic()
            try:
                intencion = interpretar(caso["frase"])
            except Exception as e:
                linea.append(f"{nombre}: error {e}")
                continue
            if nombre == "llm":
                tiempos.append(time.monotonic() - inicio)
            errores = fallos(intencion, caso)
            aciertos[nombre] += not errores
            linea.append(f"{nombre}: {'ok' if not errores else ', '.join(errores)}")
        print(f"{caso['frase']!r:50} " + " | ".join(linea))

    print()
    for nombre, total in aciertos.items():
        print(f"{nombre:10} {total}/{len(frases)} ({total / len(frases):.0%})")
    print(f"LLM: {sum(tiempos) / len(tiempos):.1f} s de media por frase con {cfg_llm.get('modelo')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
