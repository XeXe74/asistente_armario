"""Recomendador híbrido: compatibilidad por reglas (explicable).

Reglas: zona complementaria, armonía de color y formalidad. Si ninguna prenda
cumple todas las restricciones se relajan de una en una, en el orden de
`ORDEN_RELAJACION`, y se informa de cuáles se han relajado.

CLIP solo puntúa el matiz pedido por voz frente a la imagen de cada prenda
(`PuntuadorMatiz`), nunca decide la compatibilidad.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..modelos import Fuente, ObservacionVisual, Peticion, Prenda, Sugerencia
from ..vocabulario import FORMALIDAD_POR_TIPO, NOMBRES_FORMALIDAD, con_articulo, visible

NEUTROS = {"negro", "blanco", "gris", "beige", "marino"}

# Pares de colores no neutros que combinan bien
COMBINACIONES = {
    frozenset(par) for par in [
        ("azul", "beige"), ("azul", "marron"), ("azul", "rojo"), ("azul", "rosa"),
        ("azul", "amarillo"), ("azul", "naranja"), ("verde", "beige"), ("verde", "marron"),
        ("rosa", "gris"), ("morado", "gris"), ("rojo", "marron"),
    ]
}

ORDEN_RELAJACION = ("formalidad", "color", "tipo", "armonia")
NOMBRE_RESTRICCION = {
    "formalidad": "el estilo",
    "color": "el color",
    "tipo": "el tipo de prenda",
    "armonia": "la combinación de colores",
}


def armonia(color_puesta: str | None, prenda: Prenda) -> tuple[int, str]:
    """Calidad de la combinación (0 = no combina, 1 = correcta, 2 = buena) y explicación."""
    c1, c2 = color_puesta, prenda.color
    if c1 is None:
        return 1, f"el {visible(c2)} es una opción segura"
    if c1 == c2 and c1 in NEUTROS:
        return 1, f"ir todo de {visible(c1)} es una apuesta segura"
    # Las combinaciones buenas van antes que el comodín del vaquero, para no puntuarlas como normales
    if frozenset((c1, c2)) in COMBINACIONES:
        return 2, f"el {visible(c1)} y el {visible(c2)} combinan bien"
    if prenda.tipo == "vaquero":
        return 1, "un vaquero va con casi todo"
    if c1 in NEUTROS and c2 in NEUTROS:
        return 1, f"el {visible(c1)} y el {visible(c2)} son neutros y combinan sin problema"
    if c2 in NEUTROS:
        return 1, f"el {visible(c2)} es neutro y va bien con el {visible(c1)}"
    if c1 in NEUTROS:
        return 1, f"el {visible(c1)} es neutro y admite el {visible(c2)}"
    return 0, f"el {visible(c1)} y el {visible(c2)} no combinan demasiado"


class RecomendadorReglas:
    def __init__(
        self,
        catalogo: Iterable[Prenda],
        puntuador_matiz: Callable[[Prenda, str], float] | None = None,
    ):
        self._catalogo = list(catalogo)
        self._puntuador_matiz = puntuador_matiz

    def recomendar(
        self,
        puesta: ObservacionVisual,
        peticion: Peticion,
        excluir: Iterable[str] = (),
    ) -> Sugerencia | None:
        excluidas = set(excluir)
        zona = peticion.zona or puesta.zona.complementaria()
        candidatas = [p for p in self._catalogo if p.zona == zona and p.id not in excluidas]
        if not candidatas:
            return None

        relajadas: list[str] = []
        while True:
            activas = self._restricciones_activas(peticion, relajadas)
            validas = [p for p in candidatas if self._cumple(p, puesta, peticion, activas)]
            if validas:
                # max() se queda con la primera en caso de empate: orden del catálogo
                mejor = max(validas, key=lambda p: self._puntuar(p, puesta, peticion))
                return Sugerencia(
                    prenda=mejor,
                    motivo=self._motivo(mejor, puesta, peticion, activas),
                    restricciones_relajadas=tuple(NOMBRE_RESTRICCION[r] for r in relajadas),
                )
            siguiente = next((r for r in ORDEN_RELAJACION if r in activas), None)
            if siguiente is None:
                return None
            relajadas.append(siguiente)

    @staticmethod
    def _restricciones_activas(peticion: Peticion, relajadas: list[str]) -> set[str]:
        activas = {
            nombre for nombre, valor in (
                ("tipo", peticion.tipo),
                ("color", peticion.color or peticion.evitar_color),
                ("formalidad", peticion.formalidad),
            )
            if valor is not None and nombre not in relajadas
        }
        # Si el usuario pide un color explícito, manda su elección sobre la armonía
        if not ("color" in activas and peticion.color) and "armonia" not in relajadas:
            activas.add("armonia")
        return activas

    @staticmethod
    def _cumple(p: Prenda, puesta: ObservacionVisual, peticion: Peticion, activas: set[str]) -> bool:
        if "tipo" in activas and p.tipo != peticion.tipo:
            return False
        if "color" in activas and peticion.color and p.color != peticion.color:
            return False
        if "color" in activas and p.color == peticion.evitar_color:
            return False
        if "formalidad" in activas and p.formalidad != peticion.formalidad:
            return False
        if "armonia" in activas and armonia(puesta.color, p)[0] == 0:
            return False
        return True

    def _puntuar(self, p: Prenda, puesta: ObservacionVisual, peticion: Peticion) -> tuple:
        """Orden de preferencia entre prendas válidas; con matiz, manda el parecido."""
        # Sin estilo pedido, mejor uno parecido al de lo que lleva: con una sudadera, antes un
        # vaquero que un pantalón de traje
        objetivo = peticion.formalidad or FORMALIDAD_POR_TIPO.get(puesta.tipo)
        cercania = -abs(p.formalidad - objetivo) if objetivo else 0
        calidad = armonia(puesta.color, p)[0]
        if self._usa_matiz(peticion):
            return (round(self._puntuador_matiz(p, peticion.matiz), 3), calidad, cercania)
        return (calidad, cercania)

    def _usa_matiz(self, peticion: Peticion) -> bool:
        """Indica si hay matiz pedido y un puntuador con el que compararlo."""
        return bool(peticion.matiz and self._puntuador_matiz)

    def _motivo(
        self, p: Prenda, puesta: ObservacionVisual, peticion: Peticion, activas: set[str]
    ) -> str:
        """Explica en una frase por qué se sugiere la prenda."""
        if "color" in activas and peticion.color:
            color = f"es de color {visible(p.color)}, como pediste"
        else:
            color = armonia(puesta.color, p)[1]
        estilo = NOMBRES_FORMALIDAD[p.formalidad]
        if "formalidad" in activas:
            estilo = f"Tiene el estilo {estilo} que buscabas."
        else:
            estilo = f"Su estilo es {estilo}."
        if puesta.fuente is Fuente.SUGERENCIA:
            referencia = f"{con_articulo(puesta.tipo, puesta.color, 'el')} que te he propuesto"
        else:
            referencia = con_articulo(puesta.tipo, puesta.color, "tu")
        motivo = f"Va con {referencia}: {color}. {estilo}"
        if self._usa_matiz(peticion):
            motivo += " De tu armario, es la que más se parece a lo que has descrito."
        return motivo
