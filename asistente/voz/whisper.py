"""Voz real: escucha automática o pulsar para hablar, y transcripción local con faster-whisper.
En modo automático se detecta por energía cuándo empieza y termina la frase; en modo botón se marca a mano.
El audio se graba en memoria y Whisper lo pasa a texto.
Nada se guarda en disco ni sale del ordenador.

Para probar la transcripción sola:
    python -m asistente.voz.whisper --audio frase.wav
    python -m asistente.voz.whisper --microfono
"""

from __future__ import annotations

import argparse
import logging
import queue
import threading
from collections import deque
from collections.abc import Callable

from ..config import cargar_config
from ..vocabulario import COLORES, TIPOS, normalizar, visible

log = logging.getLogger(__name__)

FRECUENCIA = 16000

# Bloques de 30 ms para decidir si hay voz
MUESTRAS_BLOQUE = 480
SEGUNDOS_BLOQUE = MUESTRAS_BLOQUE / FRECUENCIA

# Frases que Whisper se inventa con silencio o ruido (aprendidas de subtítulos)
ALUCINACIONES = (
    "subtitulos", "subtítulos", "amara.org", "gracias por ver", "suscríbete", "suscribete",
)


def texto_valido(texto: str, pista: str = "") -> str | None:
    """Limpia la transcripción y descarta las alucinaciones típicas."""
    limpio = texto.strip().strip(".").strip()
    if not limpio:
        return None
    if any(a in limpio.lower() for a in ALUCINACIONES):
        log.info("Descarto una alucinación de Whisper: %r", limpio)
        return None

    # Con audio que no entiende (otro idioma, ruido) Whisper a veces copia trozos de la pista;
    # una palabra suelta («sudadera») puede ser una respuesta de verdad, así que se exigen dos
    normal = normalizar(limpio)
    if pista and len(normal.split()) >= 2 and normal in normalizar(pista):
        log.info("Descarto un trozo de la pista copiado por Whisper: %r", limpio)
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
        activacion: str = "automatica",
        silencio_fin_s: float = 0.8,
        factor_voz: float = 3.0,
        energia_minima: float = 0.006,
    ):
        """Carga el modelo de Whisper (la primera vez lo descarga)."""
        from faster_whisper import WhisperModel

        if activacion not in ("automatica", "boton"):
            raise ValueError(f"voz.whisper.activacion desconocida: {activacion}")
        self._modelo = WhisperModel(modelo, device=dispositivo, compute_type=tipo_calculo)
        self._idioma = idioma
        self._max_muestras = int(max_segundos * FRECUENCIA)
        self._prob_silencio = prob_silencio
        self.automatica = activacion == "automatica"
        self._bloques_fin = round(silencio_fin_s / SEGUNDOS_BLOQUE)
        self._factor_voz = factor_voz
        self._energia_minima = energia_minima

        # Pista con nuestro vocabulario para que escriba bien "chino", "chándal"... Sin frases
        # completas: con audio que no entiende, Whisper llegó a copiar «Me lo quedo» de la pista
        palabras = [visible(t) for t in TIPOS] + [visible(c) for c in COLORES]
        self._pista = "Prendas y colores: " + ", ".join(palabras) + "."

    def escuchar(self) -> str | None:
        """Graba una frase desde la consola y devuelve su transcripción."""
        if self.automatica:
            print("  Te escucho, habla cuando quieras...", flush=True)
            audio = self.grabar_frase(threading.Event())
        else:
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
        return texto_valido(" ".join(partes), self._pista)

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


    def grabar_frase(self, parar: threading.Event, al_oir: Callable[[], None] | None = None):
        """Escucha hasta oír una frase completa y la devuelve; None si se para antes.

        Mide el ruido de fondo al empezar: hay voz cuando la energía lo supera varias veces, y la
        frase termina tras un silencio de `silencio_fin_s`.
        """
        import numpy as np
        import sounddevice as sd

        bloques: queue.Queue = queue.Queue()

        def guardar(indata, _frames, _tiempo, estado):
            """Callback del micrófono: pasa cada bloque al bucle de detección."""
            if estado:
                log.warning("Micrófono: %s", estado)
            bloques.put(indata[:, 0].copy())

        # Medio segundo antes del inicio para no cortar la primera sílaba
        previo: deque = deque(maxlen=16)
        frase: list = []
        ruido: list[float] = []
        nivel_ruido = None
        seguidos = silencio = con_voz = 0

        with sd.InputStream(
            samplerate=FRECUENCIA, channels=1, dtype="float32",
            blocksize=MUESTRAS_BLOQUE, callback=guardar,
        ):
            while not parar.is_set():
                try:
                    bloque = bloques.get(timeout=0.1)
                except queue.Empty:
                    continue
                energia = float(np.sqrt(np.mean(bloque ** 2)))

                # Los primeros 0,3 s sirven para conocer el ruido de la habitación
                if nivel_ruido is None:
                    ruido.append(energia)
                    if len(ruido) >= 10:
                        nivel_ruido = float(np.median(ruido))
                    continue
                umbral = max(self._energia_minima, nivel_ruido * self._factor_voz)

                # Antes de hablar: se espera a 90 ms seguidos por encima del umbral
                if not frase:
                    previo.append(bloque)
                    if energia > umbral:
                        seguidos += 1
                    else:
                        seguidos = 0
                        nivel_ruido = 0.95 * nivel_ruido + 0.05 * energia
                    if seguidos >= 3:
                        frase = list(previo)
                        con_voz = seguidos
                        if al_oir:
                            al_oir()
                    continue

                # Hablando: la frase acaba con un silencio largo o al llegar al máximo
                frase.append(bloque)
                silencio = silencio + 1 if energia < umbral else 0
                con_voz += energia >= umbral
                if silencio < self._bloques_fin and len(frase) * MUESTRAS_BLOQUE < self._max_muestras:
                    continue

                # Un golpe o una tecla no llegan a 0,3 s de voz: se descartan y se sigue escuchando
                if con_voz * SEGUNDOS_BLOQUE >= 0.3:
                    return np.concatenate(frase)[:self._max_muestras]
                frase, seguidos, silencio = [], 0, 0
        return None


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
