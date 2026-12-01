"""Dobles de prueba: voz con guion, visión con varias prendas y salida que registra lo que se dice."""

from __future__ import annotations

from asistente.catalogo import cargar_catalogo
from asistente.config import ruta_proyecto
from asistente.modelos import ObservacionVisual, Zona
from asistente.nucleo import ConfigNucleo, MaquinaEstados
from asistente.recomendador import RecomendadorReglas
from asistente.vision.simulada import VisionSimulada
from asistente.vision.yolo_clip import mas_visible
from asistente.voz.interprete_reglas import InterpreteReglas


class VozGuion:
    """Devuelve las frases del guion en orden; al acabarse, dice «salir»."""

    def __init__(self, frases: list[str | None]):
        self._frases = list(frases)

    def escuchar(self) -> str | None:
        return self._frases.pop(0) if self._frases else "salir"


class VisionFija:
    """Ve a la vez las prendas indicadas, como mucho una por zona."""

    def __init__(self, *observaciones: ObservacionVisual):
        self._por_zona = {o.zona: o for o in observaciones}

    def iniciar(self) -> None:
        pass

    def detener(self) -> None:
        pass

    def observacion_actual(self, zona: Zona | None = None) -> ObservacionVisual | None:
        if zona is not None:
            return self._por_zona.get(zona)
        return mas_visible(list(self._por_zona.values()), Zona.SUPERIOR)


class VisionQueSeAclara(VisionFija):
    """Al principio ve una prenda dudosa (el usuario se está colocando) y después la buena."""

    def __init__(self, dudosa: ObservacionVisual, buena: ObservacionVisual, consultas_dudosas: int):
        super().__init__(buena)
        self._dudosa, self._restantes = dudosa, consultas_dudosas

    def observacion_actual(self, zona: Zona | None = None) -> ObservacionVisual | None:
        if self._restantes > 0:
            self._restantes -= 1
            return self._dudosa
        return super().observacion_actual(zona)


class SalidaRegistro:
    def __init__(self):
        self.dichos: list[str] = []
        self.sugerencias = []

    def decir(self, texto: str) -> None:
        self.dichos.append(texto)

    def aviso(self, texto: str) -> None:
        pass

    def mostrar_sugerencia(self, sugerencia) -> None:
        self.sugerencias.append(sugerencia)

    def todo(self) -> str:
        return "\n".join(self.dichos)


def crear_maquina(
    frases: list[str | None],
    tipo: str | None = "camiseta",
    color: str | None = "rojo",
    confianza: float = 0.9,
    teclado: list[str] | None = None,
    interprete=None,
    vision=None,
    intentos_captura: int = 1,
) -> tuple[MaquinaEstados, SalidaRegistro]:
    salida = SalidaRegistro()
    pendientes_teclado = list(teclado or [])
    maquina = MaquinaEstados(
        vision=vision or VisionSimulada("superior", tipo, color, confianza),
        voz=VozGuion(frases),
        interprete=interprete or InterpreteReglas(),
        recomendador=RecomendadorReglas(cargar_catalogo(ruta_proyecto("tests/datos/catalogo_prueba.json"))),
        salida=salida,
        config=ConfigNucleo(intentos_captura=intentos_captura, espera_captura_s=0),
        teclado=lambda _prompt: pendientes_teclado.pop(0) if pendientes_teclado else "salir",
    )
    return maquina, salida
