"""Puntuación del matiz pedido por voz con CLIP (texto frente a imagen).
Compara la descripción del aspecto que pide el usuario con la foto de cada prenda del catálogo.
Solo ordena prendas que ya cumplen las reglas, nunca decide si dos prendas combinan.
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from ..modelos import Prenda

log = logging.getLogger(__name__)


class PuntuadorMatiz:
    def __init__(
        self,
        catalogo: list[Prenda],
        carpeta_imagenes: Path,
        clip,
        preprocesar,
        tokenizador,
        torch,
        dispositivo: str,
    ):
        """Calcula una sola vez el embedding de la foto de cada prenda."""
        self._clip = clip
        self._tokenizador = tokenizador
        self._torch = torch
        self._dispositivo = dispositivo
        self._imagenes = self._embeddings_imagenes(catalogo, carpeta_imagenes, preprocesar)
        self._embedding_texto = lru_cache(maxsize=64)(self._calcular_texto)

    @classmethod
    def desde_config(
        cls,
        catalogo: list[Prenda],
        carpeta_imagenes: Path,
        modelo_clip: str = "ViT-B-32",
        pesos_clip: str = "laion2b_s34b_b79k",
        dispositivo: str = "auto",
        vision=None,
        **_resto,
    ) -> "PuntuadorMatiz":
        """Reutiliza el CLIP de la visión si lo hay; si no, carga uno propio."""
        import open_clip
        import torch

        if vision is not None and hasattr(vision, "componentes_clip"):
            clip, preprocesar, dispositivo = vision.componentes_clip()
        else:
            if dispositivo == "auto":
                dispositivo = "cuda" if torch.cuda.is_available() else "cpu"
            clip, _, preprocesar = open_clip.create_model_and_transforms(
                modelo_clip, pretrained=pesos_clip, device=dispositivo
            )
            clip.eval()
        tokenizador = open_clip.get_tokenizer(modelo_clip)
        return cls(catalogo, carpeta_imagenes, clip, preprocesar, tokenizador, torch, dispositivo)

    def __call__(self, prenda: Prenda, matiz: str) -> float:
        """Similitud coseno entre el matiz y la foto de la prenda (0 si no hay foto)."""
        imagen = self._imagenes.get(prenda.id)
        if imagen is None:
            return 0.0
        return float(imagen @ self._embedding_texto(matiz))

    def _embeddings_imagenes(
        self, catalogo: list[Prenda], carpeta: Path, preprocesar
    ) -> dict[str, object]:
        """Embedding normalizado de la foto de cada prenda que la tenga."""
        from PIL import Image

        embeddings = {}
        with self._torch.no_grad():
            for prenda in catalogo:
                ruta = carpeta / prenda.imagen
                if not prenda.imagen or not ruta.is_file():
                    continue
                try:
                    imagen = preprocesar(Image.open(ruta).convert("RGB"))
                except OSError:
                    log.warning("No se puede leer la foto de %s: %s", prenda.id, ruta)
                    continue
                emb = self._clip.encode_image(imagen.unsqueeze(0).to(self._dispositivo))[0]
                embeddings[prenda.id] = emb / emb.norm()

        # Sin fotos el matiz no puede ordenar nada, pero el resto del sistema sigue igual
        if not embeddings:
            log.warning("Ninguna prenda del catálogo tiene foto: el matiz no se tendrá en cuenta")
        return embeddings

    def _calcular_texto(self, matiz: str):
        """Embedding normalizado de la descripción del matiz."""
        with self._torch.no_grad():
            tokens = self._tokenizador([f"a photo of {matiz}"]).to(self._dispositivo)
            emb = self._clip.encode_text(tokens)[0]
            return emb / emb.norm()
