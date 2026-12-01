"""Estado de la conversación: lo que sabemos del usuario en esta sesión."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..modelos import Accion, Intencion, ObservacionVisual, Peticion, Sugerencia, Zona
from ..vocabulario import TIPOS

FORMALIDAD_POR_DEFECTO = 2


@dataclass
class Correccion:
    """Lo que el usuario dice que lleva en una zona y hasta cuándo vale."""

    prenda: ObservacionVisual
    # Tipo que veía la cámara al corregirla: mientras lo siga viendo, la corrección vale
    visto: str | None
    # Petición en la que se usó por primera vez: si la cámara deja de verlo, solo vale en esa
    peticion: int | None = None


@dataclass
class Contexto:
    # Prenda puesta con la que se combina lo que se pide (la de arriba o la de abajo)
    prenda_actual: ObservacionVisual | None = None
    # Lo que el usuario ha corregido de cada zona y el número de la petición en curso
    correcciones: dict[Zona, Correccion] = field(default_factory=dict)
    num_peticion: int = 0
    # La última frase señala con «ese» o «esa» la prenda sugerida
    menciona_sugerencia: bool = False
    # Prenda sugerida que se señaló con «ese» y con la que se combina hasta la siguiente petición
    referencia_sugerida: ObservacionVisual | None = None
    # Zona de la que falta saber qué lleva para poder combinar (se le está preguntando)
    zona_pendiente: Zona | None = None
    peticion: Peticion = field(default_factory=Peticion)
    peticion_hecha: bool = False
    # Historial para adaptar las respuestas: no repetir lo que ya rechazó
    rechazadas: set[str] = field(default_factory=set)
    ultima_sugerencia: Sugerencia | None = None
    historial: list[Sugerencia] = field(default_factory=list)
    # Política de fallos y conflictos
    fallos_voz: int = 0
    insistencias: int = 0
    correccion_pendiente: Intencion | None = None
    pregunta_aclaracion: str = ""
    # Último ajuste de estilo pedido (-1 más informal, 1 más formal), para explicar si no lo hay
    ajuste: int = 0

    def rechazar_ultima(self) -> None:
        if self.ultima_sugerencia:
            self.rechazadas.add(self.ultima_sugerencia.prenda.id)

    def actualizar_peticion(self, intencion: Intencion) -> None:
        """Una petición nueva reinicia las restricciones; un matiz las modifica."""
        if intencion.accion is Accion.PEDIR:
            self.peticion = Peticion()
            self.num_peticion += 1
        p = self.peticion

        if intencion.tipo:
            p.tipo = intencion.tipo
            p.zona = TIPOS.get(intencion.tipo, intencion.zona)
        elif intencion.zona:
            if p.zona != intencion.zona:
                p.tipo = None
            p.zona = intencion.zona

        if intencion.color:
            p.color = intencion.color
            if p.evitar_color == intencion.color:
                p.evitar_color = None
        if intencion.evitar_color:
            p.evitar_color = intencion.evitar_color
            if p.color == intencion.evitar_color:
                p.color = None
        if intencion.matiz:
            p.matiz = intencion.matiz
        self.ajuste = intencion.ajuste_formalidad
        if intencion.formalidad:
            p.formalidad = intencion.formalidad
        if intencion.ajuste_formalidad:
            base = p.formalidad or (
                self.ultima_sugerencia.prenda.formalidad
                if self.ultima_sugerencia else FORMALIDAD_POR_DEFECTO
            )
            p.formalidad = min(3, max(1, base + intencion.ajuste_formalidad))

        self.peticion_hecha = True
