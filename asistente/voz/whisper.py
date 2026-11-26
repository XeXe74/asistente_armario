"""Voz real: pulsar para hablar (push-to-talk) y transcripción local con faster-whisper.
En la consola se pulsa Enter, se habla y se vuelve a pulsar Enter; en la ventana se mantiene pulsado un botón.
El audio se graba en memoria y Whisper lo pasa a texto.
Nada se guarda en disco ni sale del ordenador.

Para probar la transcripción sola:
    python -m asistente.voz.whisper --audio frase.wav
    python -m asistente.voz.whisper --microfono
"""

from __future__ import annotations

import argparse
import logging
import threading
from collections.abc import Callable

from ..config import cargar_config
from ..vocabulario import COLORES, TIPOS, visible

log = logging.getLogger(__name__)

FRECUENCIA = 16000

# Frases que Whisper se inventa con silencio o ruido (aprendidas de subtítulos)
ALUCINACIONES = (
    "subtitulos", "subtítulos", "amara.org", "gracias por ver", "suscríbete", "suscribete",
)


def texto_valido(texto: str) -> str | None:
    """Limpia la transcripción y descarta las alucinaciones típicas."""
    limpio = texto.strip().strip(".").strip()
    if not limpio:
        return None
    if any(a in limpio.lower() for a in ALUCINACIONES):
        log.info("Descarto una alucinación de Whisper: %r", limpio)
        return None
    return limpio


class VozWhisper:
    def __init__(
        self,
        modelo: str = "small",
        dispositivo: str = "cpu",
        tipo_calculo: str = "int8",
        idioma: str = "es",
        max_segundos: float = 10,
        prob_silencio: float = 0.6,
    ):
        """Carga el modelo de Whisper (la primera vez lo descarga)."""
        from faster_whisper import WhisperModel

        self._modelo = WhisperModel(modelo, device=dispositivo, compute_type=tipo_calculo)
        self._idioma = idioma
        self._max_muestras = int(max_segundos * FRECUENCIA)
        self._prob_silencio = prob_silencio

        # Pista con nuestro vocabulario para que escriba bien "chino", "chándal"...
        palabras = [visible(t) for t in TIPOS] + [visible(c) for c in COLORES]
        self._pista = "Prendas y colores: " + ", ".join(palabras) + "."

    def escuchar(self) -> str | None:
        """Graba una frase con push-to-talk en la consola y devuelve su transcripción."""
        try:
            input("  [Enter] para hablar ")
        except EOFError:
            return None

        audio = self.grabar(lambda _maximo: _esperar_enter("  Escuchando... [Enter] para terminar "))
        if audio is None:
            return None

        texto = self.transcribir(audio)
        print(f"  (he oído: {texto or '...'})", flush=True)
        return texto

    def transcribir(self, audio) -> str | None:
        """Pasa a texto un audio mono a 16 kHz (array float32 o ruta a un fichero)."""
        segmentos, _ = self._modelo.transcribe(
            audio,
            language=self._idioma,
            beam_size=5,
            vad_filter=True,
            initial_prompt=self._pista,
            condition_on_previous_text=False,
        )

        # Nos quedamos con los trozos que Whisper no considera silencio
        partes = [s.text for s in segmentos if s.no_speech_prob < self._prob_silencio]
        return texto_valido(" ".join(partes))

    def grabar(self, esperar_fin: Callable[[float], None]):
        """Graba del micrófono hasta que `esperar_fin(max_segundos)` vuelva."""
        import numpy as np
        import sounddevice as sd

        trozos = []
        cerrojo = threading.Lock()

        def guardar(indata, _frames, _tiempo, estado):
            """Callback del micrófono: acumula audio hasta el máximo."""
            if estado:
                log.warning("Micrófono: %s", estado)
            with cerrojo:
                if sum(len(t) for t in trozos) < self._max_muestras:
                    trozos.append(indata[:, 0].copy())

        # El micrófono graba en otro hilo mientras esperamos la señal de parar
        with sd.InputStream(samplerate=FRECUENCIA, channels=1, dtype="float32", callback=guardar):
            esperar_fin(self._max_muestras / FRECUENCIA)

        with cerrojo:
            if not trozos:
                return None
            return np.concatenate(trozos)[:self._max_muestras]


def _esperar_enter(prompt: str) -> None:
    """Espera a que se pulse Enter en la consola."""
    try:
        input(prompt)
    except EOFError:
        pass


def _principal() -> None:
    """Prueba la transcripción con un fichero de audio o con el micrófono."""
    parser = argparse.ArgumentParser(description="Prueba del reconocimiento de voz")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--audio", nargs="+", help="ficheros de audio a transcribir")
    grupo.add_argument("--microfono", action="store_true", help="grabar frases hasta decir «salir»")
    parser.add_argument("--config", help="config.yaml alternativo")
    args = parser.parse_args()

    voz = VozWhisper(**cargar_config(args.config)["voz"].get("whisper", {}))

    # Ficheros: transcripción directa
    if args.audio:
        for ruta in args.audio:
            print(f"{ruta}: {voz.transcribir(ruta)}")
        return

    # Micrófono: hasta que se diga "salir"
    while True:
        texto = voz.escuchar()
        if texto and "salir" in texto.lower():
            break


if __name__ == "__main__":
    _principal()
