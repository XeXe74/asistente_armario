"""Síntesis de voz local: `say` en macOS y pyttsx3 (SAPI5) en Windows.
En macOS pyttsx3 no habla desde un hilo secundario, y con la ventana el diálogo va en un hilo aparte.
En Windows el motor de pyttsx3 se crea en el hilo que lo usa por el mismo motivo.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys

log = logging.getLogger(__name__)


class MotorTTS:
    def __init__(self, velocidad: int | None = None):
        """Prepara la voz en español del sistema."""
        self._velocidad = velocidad
        self._say = shutil.which("say") if sys.platform == "darwin" else None
        self._voz_say = _voz_espanola_say() if self._say else None
        self._pyttsx3 = None

    def decir(self, texto: str) -> None:
        """Lee el texto en voz alta y espera a que termine."""
        if self._say:
            orden = [self._say]
            if self._voz_say:
                orden += ["-v", self._voz_say]
            if self._velocidad:
                orden += ["-r", str(self._velocidad)]
            subprocess.run(orden + [texto], check=True)
            return

        # pyttsx3 se crea la primera vez en el hilo que habla
        if self._pyttsx3 is None:
            self._pyttsx3 = _crear_pyttsx3(self._velocidad)
        self._pyttsx3.say(texto)
        self._pyttsx3.runAndWait()


def crear_motor_tts(velocidad: int | None = None) -> MotorTTS | None:
    """Devuelve el motor de voz, o None si el sistema no tiene TTS."""
    if sys.platform == "darwin" and shutil.which("say"):
        return MotorTTS(velocidad)
    try:
        import pyttsx3  # noqa: F401
    except ImportError as e:
        log.warning("TTS no disponible (%s): solo se mostrará texto.", e)
        return None
    return MotorTTS(velocidad)


def _voz_espanola_say() -> str | None:
    """Primera voz de España (o de cualquier país hispano) que tenga `say`."""
    try:
        lista = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None

    # Cada línea: "Mónica              es_ES    # ¡Hola! Me llamo Mónica."
    # Antes las voces clásicas (Mónica) que las de varios países como "Eddy (Español (España))"
    voces = [linea.split("#")[0].split() for linea in lista.splitlines()]
    voces.sort(key=lambda partes: "(" in " ".join(partes))
    for prefijo in ("es_ES", "es_"):
        for partes in voces:
            if partes and partes[-1].startswith(prefijo):
                return " ".join(partes[:-1])
    log.warning("No hay ninguna voz en español en `say`; se usa la voz por defecto.")
    return None


def _crear_pyttsx3(velocidad: int | None):
    """Motor pyttsx3 con voz en español si la hay."""
    import pyttsx3

    motor = pyttsx3.init()
    for voz in motor.getProperty("voices"):
        nombre = (voz.name or "").lower()
        idiomas = [str(i).lower() for i in (getattr(voz, "languages", None) or [])]
        if "spanish" in nombre or "español" in nombre or any(i.startswith("es") for i in idiomas):
            motor.setProperty("voice", voz.id)
            break
    else:
        log.warning("No hay ninguna voz en español instalada; se usa la voz por defecto.")

    if velocidad:
        motor.setProperty("rate", velocidad)
    return motor
