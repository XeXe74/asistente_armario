"""Visión real: YOLO (DeepFashion2) + CLIP zero-shot + k-means.
Un hilo lee la cámara, YOLO localiza las prendas, CLIP decide el tipo concreto y k-means el color.
El núcleo solo consulta la última observación suavizada, así el diálogo nunca espera a la cámara.

Para probar la visión sola:
    python -m asistente.vision.yolo_clip --imagen foto.jpg
    python -m asistente.vision.yolo_clip --camara
"""

from __future__ import annotations

import argparse
import logging
import math
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from ..config import cargar_config, ruta_proyecto
from ..modelos import ObservacionVisual, Zona
from ..vocabulario import PROMPTS_CLIP, TIPOS
from .color import color_dominante
from .suavizado import Lectura, Suavizador

log = logging.getLogger(__name__)

# Clase de DeepFashion2 -> tipos del vocabulario entre los que elige CLIP (los vestidos no se usan)
CANDIDATOS: dict[str, tuple[str, ...]] = {
    "short_sleeved_shirt": ("camiseta", "camisa", "polo"),
    "long_sleeved_shirt": ("camiseta", "camisa", "polo", "sudadera", "jersey"),
    "short_sleeved_outwear": ("chaqueta", "camisa"),
    "long_sleeved_outwear": ("chaqueta", "sudadera", "jersey"),
    "vest": ("camiseta",),
    "sling": ("camiseta",),
    "shorts": ("pantalon corto",),
    "trousers": ("vaquero", "chino", "pantalon de traje", "chandal"),
    "skirt": ("falda",),
}


@dataclass(frozen=True)
class _Deteccion:
    """Una prenda localizada por YOLO en un fotograma."""

    indice: int
    tipos: tuple[str, ...]
    zona: Zona
    confianza: float
    caja: tuple[int, int, int, int]


class VisionYoloClip:
    def __init__(
        self,
        camara: int = 0,
        pesos_yolo: str = "pesos/deepfashion2_yolov8s-seg.pt",
        url_pesos_yolo: str | None = None,
        modelo_clip: str = "ViT-B-32",
        pesos_clip: str = "laion2b_s34b_b79k",
        dispositivo: str = "auto",
        confianza_min_yolo: float = 0.4,
        zona_preferida: str = "superior",
        analisis_por_segundo: float = 4,
        ventana_suavizado: int = 8,
    ):
        """Carga YOLO y CLIP (la primera vez descarga los pesos)."""
        import open_clip
        import torch
        from ultralytics import YOLO

        self._torch = torch
        self._camara = camara
        self._confianza_min = confianza_min_yolo
        self._zona_preferida = Zona(zona_preferida)
        self._periodo = 1 / analisis_por_segundo
        self._dispositivo = _elegir_dispositivo(dispositivo, torch)

        # YOLO entrenado en DeepFashion2 para localizar prendas sobre personas
        ruta = _asegurar_pesos(ruta_proyecto(pesos_yolo), url_pesos_yolo)
        self._yolo = YOLO(str(ruta))
        self._clases = {i: n.lower().replace(" ", "_") for i, n in self._yolo.names.items()}

        # CLIP y los embeddings de texto de cada tipo, calculados una sola vez
        self._clip, _, self._preprocesar = open_clip.create_model_and_transforms(
            modelo_clip, pretrained=pesos_clip, device=self._dispositivo
        )
        self._clip.eval()
        self._textos = self._embeddings_texto(open_clip.get_tokenizer(modelo_clip))

        # Estado compartido entre el hilo de la cámara y el núcleo
        self._suavizador = Suavizador(ventana=ventana_suavizado)
        self._cerrojo = threading.Lock()
        self._activo = threading.Event()
        self._hilo: threading.Thread | None = None
        self._captura = None
        self._fotograma = None
        self._lectura: Lectura | None = None

    def iniciar(self) -> None:
        """Abre la cámara y arranca el hilo de análisis."""
        import cv2

        self._captura = cv2.VideoCapture(self._camara)
        if not self._captura.isOpened():
            raise RuntimeError(
                f"No se puede abrir la cámara {self._camara}. "
                "Revisa vision.camara en config.yaml y el permiso de cámara del terminal."
            )

        # Buffer mínimo para analizar siempre el fotograma más reciente
        self._captura.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._activo.set()
        self._hilo = threading.Thread(target=self._bucle, name="vision", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        """Para el hilo y libera la cámara."""
        self._activo.clear()
        if self._hilo is not None:
            self._hilo.join(timeout=2)
        if self._captura is not None:
            self._captura.release()
        with self._cerrojo:
            self._fotograma = None

    def observacion_actual(self) -> ObservacionVisual | None:
        """Última observación suavizada, o None si no hay una prenda clara."""
        with self._cerrojo:
            return self._suavizador.observacion()

    def analizar(self, imagen) -> Lectura | None:
        """Tipo, color y confianza de la prenda principal de una imagen BGR."""
        resultado = self._yolo.predict(
            imagen, conf=self._confianza_min, device=self._dispositivo, verbose=False
        )[0]
        detecciones = self._detecciones(resultado)
        if not detecciones:
            return None

        # Preferimos la zona configurada y, dentro de ella, la detección más segura
        preferidas = [d for d in detecciones if d.zona is self._zona_preferida] or detecciones
        mejor = max(preferidas, key=lambda d: d.confianza)

        x1, y1, x2, y2 = mejor.caja
        tipo, prob_clip = self.clasificar(imagen[y1:y2, x1:x2], mejor.tipos)
        color = color_dominante(_pixeles_prenda(imagen, resultado, mejor))

        # Media geométrica: la lectura solo es segura si lo están YOLO y CLIP
        confianza = math.sqrt(mejor.confianza * prob_clip)
        return Lectura(zona=mejor.zona, tipo=tipo, color=color, confianza=confianza, caja=mejor.caja)

    def ultimo_fotograma(self):
        """Último fotograma de la cámara y la última lectura, para la vista previa."""
        with self._cerrojo:
            return self._fotograma, self._lectura

    def analizar_prenda_suelta(self, imagen) -> tuple[Lectura, bool]:
        """Como `analizar`, pero si YOLO no ve nada usa CLIP sobre la foto entera.

        Devuelve la lectura y si ha hecho falta ese respaldo (prendas dobladas o colgadas).
        """
        lectura = self.analizar(imagen)
        if lectura is not None:
            return lectura, False

        # Sin YOLO no sabemos la zona: CLIP elige entre todos los tipos
        tipo, prob_clip = self.clasificar(imagen, tuple(TIPOS))

        # El color sale del centro de la foto, donde suele estar la prenda
        alto, ancho = imagen.shape[:2]
        centro = imagen[alto // 4:3 * alto // 4, ancho // 4:3 * ancho // 4].reshape(-1, 3)
        lectura = Lectura(zona=TIPOS[tipo], tipo=tipo, color=color_dominante(centro), confianza=prob_clip)
        return lectura, True

    def _bucle(self) -> None:
        """Lee la cámara sin parar y analiza unos pocos fotogramas por segundo."""
        ultimo_analisis = 0.0
        while self._activo.is_set():
            ok, fotograma = self._captura.read()
            if not ok:
                log.warning("La cámara no ha devuelto imagen")
                time.sleep(0.1)
                continue

            # Solo se guarda en memoria el último fotograma, para la vista previa
            with self._cerrojo:
                self._fotograma = fotograma

            ahora = time.monotonic()
            if ahora - ultimo_analisis < self._periodo:
                continue
            ultimo_analisis = ahora

            try:
                lectura = self.analizar(fotograma)
            except Exception:
                log.exception("Fallo analizando un fotograma")
                lectura = None
            with self._cerrojo:
                self._suavizador.anadir(lectura)
                self._lectura = lectura

    def _detecciones(self, resultado) -> list[_Deteccion]:
        """Prendas de YOLO que podemos traducir a nuestro vocabulario."""
        detecciones = []
        for i, caja in enumerate(resultado.boxes):
            tipos = CANDIDATOS.get(self._clases.get(int(caja.cls[0]), ""))
            if tipos is None:
                continue

            x1, y1, x2, y2 = (int(v) for v in caja.xyxy[0].tolist())
            if x2 - x1 < 10 or y2 - y1 < 10:
                continue
            detecciones.append(_Deteccion(i, tipos, TIPOS[tipos[0]], float(caja.conf[0]), (x1, y1, x2, y2)))
        return detecciones

    def _embeddings_texto(self, tokenizador) -> dict[str, object]:
        """Embedding normalizado de cada tipo (media de sus prompts)."""
        textos = {}
        with self._torch.no_grad():
            for tipo, prompts in PROMPTS_CLIP.items():
                emb = self._clip.encode_text(tokenizador(list(prompts)).to(self._dispositivo))
                emb = emb / emb.norm(dim=-1, keepdim=True)
                media = emb.mean(dim=0)
                textos[tipo] = media / media.norm()
        return textos

    def clasificar(self, recorte, tipos: tuple[str, ...]) -> tuple[str, float]:
        """Elige con CLIP el tipo más parecido al recorte entre los candidatos."""
        if len(tipos) == 1:
            return tipos[0], 1.0

        import cv2
        from PIL import Image

        imagen = Image.fromarray(cv2.cvtColor(recorte, cv2.COLOR_BGR2RGB))
        with self._torch.no_grad():
            emb = self._clip.encode_image(self._preprocesar(imagen).unsqueeze(0).to(self._dispositivo))
            emb = emb / emb.norm(dim=-1, keepdim=True)
            textos = self._torch.stack([self._textos[t] for t in tipos])

            # Similitud coseno escalada como en el entrenamiento de CLIP y softmax
            probs = (self._clip.logit_scale.exp() * emb @ textos.T).softmax(dim=-1)[0]

        mejor = int(probs.argmax())
        return tipos[mejor], float(probs[mejor])


def _pixeles_prenda(imagen, resultado, deteccion: _Deteccion):
    """Píxeles de la prenda: su máscara si la hay, si no el centro de la caja."""
    import cv2
    import numpy as np

    # Con modelo de segmentación quitamos fondo y piel
    if resultado.masks is not None:
        poligono = resultado.masks.xy[deteccion.indice]
        if len(poligono) >= 3:
            mascara = np.zeros(imagen.shape[:2], dtype=np.uint8)
            cv2.fillPoly(mascara, [poligono.astype(np.int32)], 1)
            pixeles = imagen[mascara == 1]
            if len(pixeles) > 50:
                return pixeles

    # Sin máscara nos quedamos con la mitad central de la caja
    x1, y1, x2, y2 = deteccion.caja
    dx, dy = (x2 - x1) // 4, (y2 - y1) // 4
    return imagen[y1 + dy:y2 - dy, x1 + dx:x2 - dx].reshape(-1, 3)


def _elegir_dispositivo(nombre: str, torch) -> str:
    """'auto' usa la GPU de Apple o NVIDIA si existe; si no, CPU."""
    if nombre != "auto":
        return nombre
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def _asegurar_pesos(ruta: Path, url: str | None) -> Path:
    """Descarga los pesos de YOLO si todavía no están en disco."""
    if ruta.is_file():
        return ruta
    if not url:
        raise FileNotFoundError(f"No están los pesos de YOLO en {ruta} y no hay url_pesos_yolo")

    ruta.parent.mkdir(parents=True, exist_ok=True)
    print(f"Descargando pesos de YOLO en {ruta}...")
    temporal = ruta.with_suffix(".part")
    urllib.request.urlretrieve(url, temporal)
    temporal.rename(ruta)
    return ruta


def _principal() -> None:
    """Prueba la visión sola con una imagen o con la cámara."""
    import cv2

    parser = argparse.ArgumentParser(description="Prueba del módulo de visión")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--imagen", help="analizar una foto")
    grupo.add_argument("--camara", action="store_true", help="mostrar lo que ve la cámara cada segundo")
    parser.add_argument("--config", help="config.yaml alternativo")
    args = parser.parse_args()

    cfg = cargar_config(args.config)["vision"]
    vision = VisionYoloClip(camara=cfg.get("camara", 0), **cfg.get("yolo_clip", {}))

    # Una foto: lectura de un solo fotograma, sin suavizar
    if args.imagen:
        imagen = cv2.imread(args.imagen)
        if imagen is None:
            raise SystemExit(f"No se puede leer {args.imagen}")
        print(vision.analizar(imagen))
        return

    # Cámara: observación suavizada cada segundo hasta Ctrl+C
    vision.iniciar()
    try:
        while True:
            time.sleep(1)
            print(vision.observacion_actual())
    except KeyboardInterrupt:
        pass
    finally:
        vision.detener()


if __name__ == "__main__":
    _principal()
