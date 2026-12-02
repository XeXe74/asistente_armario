"""Registro de las sesiones de la prueba con usuarios.
Guarda en sesiones/ lo que dice cada participante, cómo lo entiende el sistema y qué responde, con sus tiempos.
Solo texto: ni imágenes de la cámara ni audio. Cada participante se identifica con un código (P1, P2...).
"""

from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

# Frases del asistente que indican que pregunta por lo que ve la cámara
PREGUNTAS_CAMARA = ("no estoy seguro", "¿Es correcto?", "¿Cuál es", "¿De qué color es", "necesito saber qué llevas")


class RegistroSesion:
    def __init__(self, participante: str, carpeta: Path, config: dict):
        """Abre el fichero de la sesión y apunta con qué configuración se hace."""
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = f"{datetime.now():%Y-%m-%d_%H%M}_{participante}"
        self.ruta = carpeta / f"{nombre}.jsonl"
        self.participante = participante
        self._inicio = time.monotonic()
        self._fichero = self.ruta.open("w", encoding="utf-8")
        self._eventos: list[dict] = []
        voz = config.get("voz", {})
        self.evento(
            "inicio", participante=participante, fecha=f"{datetime.now():%Y-%m-%d %H:%M}",
            vision=config.get("vision", {}).get("modo"), voz=voz.get("modo"), interprete=voz.get("interprete"),
        )

    def evento(self, evento: str, **datos) -> None:
        """Apunta un evento con los segundos desde el inicio de la sesión."""
        registro = {"t": round(time.monotonic() - self._inicio, 1), "evento": evento, **datos}
        self._eventos.append(registro)
        self._fichero.write(json.dumps(registro, ensure_ascii=False) + "\n")
        self._fichero.flush()

    def resumen(self) -> dict:
        """Métricas de la sesión para la evaluación."""
        usuario = [e for e in self._eventos if e["evento"] == "usuario"]
        asistente = [e["texto"] for e in self._eventos if e["evento"] == "asistente"]
        aceptada = next((e for e in self._eventos if e["evento"] == "asistente" and "Te quedas con" in e["texto"]), None)
        tiempos = [e["segundos"] for e in usuario if (e.get("origen") or "").startswith("LLM")]
        return {
            "participante": self.participante,
            "duracion_s": round(time.monotonic() - self._inicio),
            "turnos": len(usuario),
            "no_entendidas": sum(e["accion"] == "desconocida" for e in usuario),
            "entrada": dict(Counter(e.get("entrada") or "consola" for e in usuario)),
            "interprete": dict(Counter(_origen(e.get("origen")) for e in usuario)),
            "llm_s_medio": round(sum(tiempos) / len(tiempos), 1) if tiempos else None,
            "sugerencias": sum(e["evento"] == "sugerencia" for e in self._eventos),
            "preguntas_camara": sum(any(p in texto for p in PREGUNTAS_CAMARA) for texto in asistente),
            "paso_a_teclado": sum("Escríbelo con el teclado" in texto for texto in asistente),
            "acepto_prenda": aceptada is not None,
            "s_hasta_aceptar": aceptada["t"] if aceptada else None,
        }

    def cerrar(self) -> dict:
        """Cierra la sesión, guarda el resumen junto al registro y lo devuelve."""
        resumen = self.resumen()
        self.evento("fin", **resumen)
        self._fichero.close()
        self.ruta.with_name(self.ruta.stem + "_resumen.json").write_text(
            json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return resumen


def puntuacion_sus(respuestas: list[int]) -> float:
    """SUS de 0 a 100: las preguntas impares puntúan a favor y las pares en contra."""
    impares = sum(r - 1 for r in respuestas[0::2])
    pares = sum(5 - r for r in respuestas[1::2])
    return (impares + pares) * 2.5


def _origen(origen: str | None) -> str:
    """Agrupa el aviso del intérprete en LLM, orden corta o reglas de respaldo."""
    if not origen:
        return "reglas"
    if origen.startswith("LLM"):
        return "llm"
    return "orden corta" if "orden corta" in origen else "reglas (respaldo)"


class InterpreteRegistrado:
    def __init__(self, interprete, registro: RegistroSesion, entrada=lambda: None):
        """Envuelve un intérprete y apunta cada frase con lo que se ha entendido."""
        self._interprete = interprete
        self._registro = registro
        self._entrada = entrada

    def interpretar(self, texto: str):
        """Interpreta la frase y la apunta con la acción, quién la entendió y cuánto tardó."""
        inicio = time.monotonic()
        intencion = self._interprete.interpretar(texto)
        self._registro.evento(
            "usuario", texto=texto, entrada=self._entrada(), accion=intencion.accion.value,
            origen=getattr(self._interprete, "ultimo_origen", None), segundos=round(time.monotonic() - inicio, 2),
        )
        return intencion

    def __getattr__(self, nombre):
        """El resto (ultimo_origen, avisar_al_cargar...) es el del intérprete envuelto."""
        return getattr(self._interprete, nombre)


class SalidaRegistrada:
    def __init__(self, salida, registro: RegistroSesion):
        """Envuelve la salida y apunta lo que dice y sugiere el asistente."""
        self._salida = salida
        self._registro = registro

    def decir(self, texto: str) -> None:
        """Apunta y dice una frase del asistente."""
        self._registro.evento("asistente", texto=texto)
        self._salida.decir(texto)

    def aviso(self, texto: str) -> None:
        """Apunta y muestra un aviso."""
        self._registro.evento("aviso", texto=texto)
        self._salida.aviso(texto)

    def mostrar_sugerencia(self, sugerencia) -> None:
        """Apunta y muestra la prenda sugerida."""
        p = sugerencia.prenda
        self._registro.evento(
            "sugerencia", prenda=p.id, tipo=p.tipo, color=p.color, formalidad=p.formalidad,
            relajadas=list(sugerencia.restricciones_relajadas),
        )
        self._salida.mostrar_sugerencia(sugerencia)

    def __getattr__(self, nombre):
        """El resto es el de la salida envuelta."""
        return getattr(self._salida, nombre)
