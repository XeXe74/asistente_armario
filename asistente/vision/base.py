from __future__ import annotations

from typing import Protocol

from ..modelos import ObservacionVisual, Zona


class FuenteVision(Protocol):
    """Interfaz de cualquier módulo de visión.

    La implementación real corre la cámara en su propio hilo y va actualizando
    la última observación suavizada; el núcleo solo la consulta cuando la
    necesita (arquitectura por eventos, sin bloquear el diálogo).
    """

    def iniciar(self) -> None: ...

    def detener(self) -> None: ...

    def observacion_actual(self, zona: Zona | None = None) -> ObservacionVisual | None:
        """Última observación estable de esa zona (sin zona, la que mejor se ve), o None."""
        ...
