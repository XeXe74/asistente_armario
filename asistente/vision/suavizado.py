"""Suavizado de las predicciones a lo largo de varios fotogramas.
Guarda las últimas lecturas de la cámara y da por buena la prenda que más se repite.
La confianza final mezcla lo seguro que está el modelo con lo estable que es la predicción.
"""

from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass

from ..modelos import ObservacionVisual, Zona


@dataclass(frozen=True)
class Lectura:
    """Lo que se ha visto en un único fotograma."""

    zona: Zona
    tipo: str
    color: str | None
    confianza: float
    caja: tuple[int, int, int, int] | None = None


class Suavizador:
    def __init__(self, ventana: int = 8, minimo: int = 3):
        """Guarda como mucho `ventana` lecturas y necesita `minimo` para opinar."""
        self._lecturas: deque[Lectura | None] = deque(maxlen=ventana)
        self._minimo = minimo

    def anadir(self, lectura: Lectura | None) -> None:
        """Añade la lectura de un fotograma (None si no se vio ninguna prenda)."""
        self._lecturas.append(lectura)

    def vaciar(self) -> None:
        """Olvida las lecturas anteriores."""
        self._lecturas.clear()

    def observacion(self) -> ObservacionVisual | None:
        """Prenda más repetida en la ventana, o None si no hay una clara."""
        total = len(self._lecturas)
        validas = [l for l in self._lecturas if l is not None]
        if total < self._minimo or len(validas) * 2 <= total:
            return None

        # Tipo más votado y, entre esas lecturas, el color más votado
        tipo, votos = Counter(l.tipo for l in validas).most_common(1)[0]
        del_tipo = [l for l in validas if l.tipo == tipo]
        colores = Counter(l.color for l in del_tipo if l.color)
        color = colores.most_common(1)[0][0] if colores else None

        # Confianza media del modelo por la fracción de fotogramas que coinciden en tipo y color,
        # para que un color que cambia de un fotograma a otro también se trate como dudoso
        media = sum(l.confianza for l in del_tipo) / len(del_tipo)
        coinciden = colores[color] if color else votos
        estabilidad = coinciden / total
        return ObservacionVisual(
            zona=del_tipo[0].zona,
            tipo=tipo,
            color=color,
            confianza=round(media * estabilidad, 3),
        )
