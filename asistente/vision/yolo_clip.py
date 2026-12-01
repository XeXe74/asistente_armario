"""Visión real: YOLO (DeepFashion2) + CLIP zero-shot + k-means.
Un hilo lee la cámara, YOLO localiza las prendas y CLIP decide el tipo y el color, con k-means para desempatar el color.
Se sigue a la vez la prenda de arriba y la de abajo, cada una con su propio suavizado.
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
from ..vocabulario import COLOR_CLIP, PROMPTS_CLIP, TIPO_CLIP, TIPOS
from .color import color_dominante, combinar_color
from .suavizado import Lectura, Suavizador

log = logging.getLogger(__name__)

# Clase de DeepFashion2 -> tipos del vocabulario que le corresponden (los vestidos no se usan).
# Solo se usa para saber la zona: YOLO confunde manga larga y corta, así que CLIP elige entre
# todos los tipos de la zona
CANDIDATOS: dict[str, tuple[str, ...]] = {
    "short_sleeved_shirt": ("camiseta", "camisa", "polo"),
    "long_sleeved_shirt": ("camiseta", "camisa", "polo", "sudadera", "jersey"),
    "short_sleeved_outwear": ("chaqueta", "camisa"),
    "long_sleeved_outwear": ("chaqueta", "sudadera", "jersey"),
    "vest": ("camiseta",),
    "sling": ("camiseta",),
    "shorts": ("pantalon corto",),
    "trousers": ("vaquero", "chino", "cargo", "pantalon de traje", "chandal"),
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
        metodo_color: str = "clip",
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
        self._metodo_color = metodo_color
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
        tokenizador = open_clip.get_tokenizer(modelo_clip)
        self._textos = self._embeddings_texto(tokenizador)
        self._textos_color = self._embeddings_color(tokenizador)

        # Estado compartido entre el hilo de la cámara y el núcleo, con un suavizador por zona
        self._suavizadores = {zona: Suavizador(ventana=ventana_suavizado) for zona in Zona}
        self._cerrojo = threading.Lock()
        self._activo = threading.Event()
        self._hilo: threading.Thread | None = None
        self._captura = None
        self._fotograma = None
        self._lecturas: dict[Zona, Lectura] = {}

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

    def observacion_actual(self, zona: Zona | None = None) -> ObservacionVisual | None:
        """Observación suavizada de una zona; sin zona, la de la prenda que mejor se ve."""
        with self._cerrojo:
            if zona is not None:
                return self._suavizadores[zona].observacion()
            observaciones = [s.observacion() for s in self._suavizadores.values()]
        return mas_visible([o for o in observaciones if o is not None], self._zona_preferida)

    def analizar(self, imagen) -> Lectura | None:
        """Tipo, color y confianza de la prenda principal de una imagen BGR."""
        lecturas = self.analizar_zonas(imagen)
        return lecturas.get(self._zona_preferida) or next(iter(lecturas.values()), None)

    def analizar_zonas(self, imagen) -> dict[Zona, Lectura]:
        """La prenda más segura de cada zona (arriba y abajo) de una imagen BGR."""
        resultado = self._yolo.predict(
            imagen, conf=self._confianza_min, device=self._dispositivo, verbose=False
        )[0]

        # Dentro de cada zona nos quedamos con la detección más segura de YOLO
        mejores: dict[Zona, _Deteccion] = {}
        for deteccion in self._detecciones(resultado):
            actual = mejores.get(deteccion.zona)
            if actual is None or deteccion.confianza > actual.confianza:
                mejores[deteccion.zona] = deteccion

        lecturas = {}
        for zona, deteccion in mejores.items():
            x1, y1, x2, y2 = deteccion.caja
            embedding = self._embedding_imagen(imagen[y1:y2, x1:x2])
            tipo, prob_clip = self._elegir_tipo(embedding, deteccion.tipos)
            color = self._elegir_color(embedding, tipo, _pixeles_prenda(imagen, resultado, deteccion))

            # Media geométrica: la lectura solo es segura si lo están YOLO y CLIP
            confianza = math.sqrt(deteccion.confianza * prob_clip)
            lecturas[zona] = Lectura(zona=zona, tipo=tipo, color=color, confianza=confianza, caja=deteccion.caja)
        return lecturas

    def componentes_clip(self):
        """Modelo CLIP, preprocesado y dispositivo, para reutilizarlos fuera de la visión."""
        return self._clip, self._preprocesar, self._dispositivo

    def ultimo_fotograma(self):
        """Último fotograma de la cámara y las lecturas de ese análisis, para la vista previa."""
        with self._cerrojo:
            return self._fotograma, list(self._lecturas.values())

    def analizar_prenda_suelta(self, imagen) -> tuple[Lectura, bool]:
        """Como `analizar`, pero si YOLO no ve nada usa CLIP sobre la foto entera.

        Devuelve la lectura y si ha hecho falta ese respaldo (prendas dobladas o colgadas).
        """
        lectura = self.analizar(imagen)
        if lectura is not None:
            return lectura, False

        # Sin YOLO no sabemos la zona: CLIP elige entre todos los tipos
        embedding = self._embedding_imagen(imagen)
        tipo, prob_clip = self._elegir_tipo(embedding, tuple(TIPOS))

        # Los píxeles para el color salen del centro de la foto, donde suele estar la prenda
        alto, ancho = imagen.shape[:2]
        centro = imagen[alto // 4:3 * alto // 4, ancho // 4:3 * ancho // 4].reshape(-1, 3)
        color = self._elegir_color(embedding, tipo, centro)
        lectura = Lectura(zona=TIPOS[tipo], tipo=tipo, color=color, confianza=prob_clip)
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
                lecturas = self.analizar_zonas(fotograma)
            except Exception:
                log.exception("Fallo analizando un fotograma")
                lecturas = {}

            # Cada zona recibe su lectura o None, para que una prenda que sale de cuadro se olvide
            with self._cerrojo:
                for zona, suavizador in self._suavizadores.items():
                    suavizador.anadir(lecturas.get(zona))
                self._lecturas = lecturas

    def _detecciones(self, resultado) -> list[_Deteccion]:
        """Prendas de YOLO que podemos traducir a nuestro vocabulario."""
        detecciones = []
        for i, caja in enumerate(resultado.boxes):
            candidatos = CANDIDATOS.get(self._clases.get(int(caja.cls[0]), ""))
            if candidatos is None:
                continue
            zona = TIPOS[candidatos[0]]
            tipos = tuple(t for t, z in TIPOS.items() if z is zona)

            x1, y1, x2, y2 = (int(v) for v in caja.xyxy[0].tolist())
            if x2 - x1 < 10 or y2 - y1 < 10:
                continue
            detecciones.append(_Deteccion(i, tipos, zona, float(caja.conf[0]), (x1, y1, x2, y2)))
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

    def _embeddings_color(self, tokenizador) -> dict[str, object]:
        """Para cada tipo, el embedding de esa prenda en cada color del vocabulario."""
        textos = {}
        with self._torch.no_grad():
            for tipo, nombre in TIPO_CLIP.items():
                frases = [f"a photo of a {color} {nombre}" for color in COLOR_CLIP.values()]
                emb = self._clip.encode_text(tokenizador(frases).to(self._dispositivo))
                textos[tipo] = emb / emb.norm(dim=-1, keepdim=True)
        return textos

    def clasificar(self, recorte, tipos: tuple[str, ...]) -> tuple[str, float]:
        """Elige con CLIP el tipo más parecido al recorte entre los candidatos."""
        return self._elegir_tipo(self._embedding_imagen(recorte), tipos)

    def _embedding_imagen(self, recorte):
        """Embedding normalizado de CLIP de un recorte BGR, compartido por el tipo y el color."""
        import cv2
        from PIL import Image

        imagen = Image.fromarray(cv2.cvtColor(recorte, cv2.COLOR_BGR2RGB))
        with self._torch.no_grad():
            emb = self._clip.encode_image(self._preprocesar(imagen).unsqueeze(0).to(self._dispositivo))
            return emb / emb.norm(dim=-1, keepdim=True)

    def _probabilidades(self, embedding, textos) -> list[float]:
        """Similitud coseno escalada como en el entrenamiento de CLIP y softmax."""
        with self._torch.no_grad():
            return (self._clip.logit_scale.exp() * embedding @ textos.T).softmax(dim=-1)[0].tolist()

    def _elegir_tipo(self, embedding, tipos: tuple[str, ...]) -> tuple[str, float]:
        """El tipo cuya descripción se parece más a la imagen, con su probabilidad."""
        if len(tipos) == 1:
            return tipos[0], 1.0
        probs = self._probabilidades(embedding, self._torch.stack([self._textos[t] for t in tipos]))
        mejor = max(range(len(tipos)), key=probs.__getitem__)
        return tipos[mejor], probs[mejor]

    def _elegir_color(self, embedding, tipo: str, pixeles) -> str | None:
        """Color que elige CLIP, con las reglas sobre los píxeles para desempatar cuando duda."""
        color_reglas = color_dominante(pixeles)
        if self._metodo_color == "reglas":
            return color_reglas
        probs = self._probabilidades(embedding, self._textos_color[tipo])
        return combinar_color(dict(zip(COLOR_CLIP, probs)), color_reglas)


def mas_visible(observaciones: list[ObservacionVisual], preferida: Zona) -> ObservacionVisual | None:
    """La observación más segura; si empatan, la de la zona preferida."""
    if not observaciones:
        return None
    return max(observaciones, key=lambda o: (o.confianza, o.zona is preferida))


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
        print(vision.analizar_zonas(imagen))
        return

    # Cámara: observación suavizada de cada zona cada segundo hasta Ctrl+C
    vision.iniciar()
    try:
        while True:
            time.sleep(1)
            print({zona.value: vision.observacion_actual(zona) for zona in Zona})
    except KeyboardInterrupt:
        pass
    finally:
        vision.detener()


if __name__ == "__main__":
    _principal()
