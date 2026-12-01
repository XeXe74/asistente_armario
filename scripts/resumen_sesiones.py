"""Resumen de la prueba con usuarios: métricas de cada sesión, puntuación SUS y frases que fallaron.
Lee los registros de sesiones/ (python main.py --participante P1) y, si existe, sesiones/cuestionarios.csv
con las respuestas del SUS (columnas participante, p1 ... p10, valores de 1 a 5).

    python scripts/resumen_sesiones.py
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asistente.config import ruta_proyecto
from asistente.registro import puntuacion_sus

COLUMNAS = (
    ("participante", "Participante"),
    ("duracion_s", "Duración (s)"),
    ("turnos", "Turnos"),
    ("no_entendidas", "No entendidas"),
    ("sugerencias", "Sugerencias"),
    ("preguntas_camara", "Preguntas de la cámara"),
    ("acepto_prenda", "Aceptó prenda"),
    ("s_hasta_aceptar", "s hasta aceptar"),
    ("llm_s_medio", "LLM (s)"),
)


def leer_sus(ruta: Path) -> dict[str, float]:
    """Puntuación SUS de cada participante a partir del CSV de cuestionarios."""
    if not ruta.is_file():
        return {}
    with ruta.open(encoding="utf-8") as fichero:
        filas = list(csv.DictReader(fichero))
    return {
        fila["participante"]: puntuacion_sus([int(fila[f"p{i}"]) for i in range(1, 11)])
        for fila in filas if all(fila.get(f"p{i}") for i in range(1, 11))
    }


def frases_problematicas(carpeta: Path) -> list[tuple[str, str, str]]:
    """Frases que el sistema no entendió o que tuvo que resolver con las reglas de respaldo."""
    problemas = []
    for registro in sorted(carpeta.glob("*.jsonl")):
        for linea in registro.read_text(encoding="utf-8").splitlines():
            evento = json.loads(linea)
            if evento.get("evento") != "usuario":
                continue
            origen = evento.get("origen") or ""
            if evento["accion"] == "desconocida" or (origen.startswith("reglas") and "orden corta" not in origen):
                problemas.append((registro.stem.split("_")[-1], evento["texto"], origen or evento["accion"]))
    return problemas


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    carpeta = ruta_proyecto("sesiones")
    resumenes = [json.loads(r.read_text(encoding="utf-8")) for r in sorted(carpeta.glob("*_resumen.json"))]
    if not resumenes:
        print("No hay sesiones en sesiones/. Lánzalas con: python main.py --participante P1")
        return 1
    sus = leer_sus(carpeta / "cuestionarios.csv")

    # Tabla en Markdown, lista para la memoria
    cabecera = [nombre for _, nombre in COLUMNAS] + ["SUS", "Entrada"]
    print("| " + " | ".join(cabecera) + " |")
    print("|" + "---|" * len(cabecera))
    for r in resumenes:
        valores = [("sí" if r[c] else "no") if isinstance(r[c], bool) else ("-" if r[c] is None else r[c]) for c, _ in COLUMNAS]
        entrada = ", ".join(f"{k} {v}" for k, v in r["entrada"].items())
        print("| " + " | ".join(map(str, valores)) + f" | {sus.get(r['participante'], '-')} | {entrada} |")

    # Medias de lo numérico y tasa de éxito
    n = len(resumenes)
    print(f"\nParticipantes: {n}")
    print(f"Aceptaron una prenda: {sum(r['acepto_prenda'] for r in resumenes)} de {n}")
    for clave in ("duracion_s", "turnos", "no_entendidas", "preguntas_camara"):
        print(f"Media de {clave}: {sum(r[clave] for r in resumenes) / n:.1f}")
    if sus:
        print(f"SUS medio: {sum(sus.values()) / len(sus):.1f} (68 es la media habitual; por encima, usabilidad buena)")

    problemas = frases_problematicas(carpeta)
    if problemas:
        print("\nFrases no entendidas o resueltas por las reglas de respaldo:")
        for participante, texto, motivo in problemas:
            print(f"  [{participante}] {texto!r} -> {motivo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
