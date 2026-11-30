"""Recorridos completos de la máquina de estados con módulos simulados."""

import unittest

from asistente.modelos import Fuente, ObservacionVisual, Zona
from asistente.nucleo import Estado
from asistente.voz.interprete_llm import InterpreteLLM
from tests.dobles import VisionFija, crear_maquina
from tests.test_interprete import respuesta_llm


class ClienteGuion:
    """Cliente de Ollama falso que responde según la frase recibida."""

    def __init__(self, respuestas: dict[str, dict]):
        self._respuestas = respuestas

    def chat(self, messages, **_kwargs):
        import json

        datos = self._respuestas.get(messages[-1]["content"], respuesta_llm())
        return {"message": {"content": json.dumps(datos)}}


class TestEscenarioDemo(unittest.TestCase):
    def test_camino_feliz_con_matices(self):
        maquina, salida = crear_maquina([
            "¿Qué pantalón va con esto?",
            "otra",
            "algo más informal",
            "sí, me lo quedo",
        ])
        ctx = maquina.ejecutar()

        self.assertIs(maquina.estado, Estado.FIN)
        self.assertGreaterEqual(len(salida.sugerencias), 3)
        self.assertTrue(all(s.prenda.zona is Zona.INFERIOR for s in salida.sugerencias))
        ids = [s.prenda.id for s in salida.sugerencias]
        self.assertEqual(len(ids), len(set(ids)), "no debe repetir sugerencias rechazadas")
        self.assertEqual(ctx.ultima_sugerencia.prenda.formalidad, 1)
        self.assertIn("Te quedas con", salida.todo())

    def test_pide_tipo_y_color_concretos(self):
        maquina, salida = crear_maquina(["quiero un pantalón de traje negro", "vale"])
        maquina.ejecutar()
        self.assertEqual(salida.sugerencias[0].prenda.id, "inf-03")


def sudadera_y_vaquero(confianza_abajo: float = 0.9) -> VisionFija:
    """La cámara ve una sudadera blanca arriba y un vaquero azul abajo."""
    return VisionFija(
        ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9),
        ObservacionVisual(Zona.INFERIOR, "vaquero", "azul", confianza_abajo),
    )


class TestDosPrendas(unittest.TestCase):
    def test_saluda_con_las_dos_prendas(self):
        maquina, salida = crear_maquina(["salir"], vision=sudadera_y_vaquero())
        maquina.ejecutar()
        self.assertIn("sudadera", salida.dichos[1])
        self.assertIn("vaquero", salida.dichos[1])

    def test_la_zona_pedida_elige_la_referencia(self):
        maquina, salida = crear_maquina(
            ["¿qué camiseta va con este pantalón?", "¿y qué me pongo abajo?"],
            vision=sudadera_y_vaquero(),
        )
        ctx = maquina.ejecutar()

        # Para la camiseta se combina con el vaquero; para abajo, con la sudadera
        camiseta, pantalon = salida.sugerencias
        self.assertIs(camiseta.prenda.zona, Zona.SUPERIOR)
        self.assertIn("vaquero", camiseta.motivo)
        self.assertIs(pantalon.prenda.zona, Zona.INFERIOR)
        self.assertEqual(ctx.prenda_actual.tipo, "sudadera")

    def test_describir_lo_de_abajo_no_contradice_lo_de_arriba(self):
        # Abajo no se ve nada: decir que lleva un chino no choca con la sudadera
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(
            ["llevo un chino beige", "¿qué camiseta me pongo?", "¿y abajo?"], vision=vision
        )
        ctx = maquina.ejecutar()

        self.assertNotIn("pero yo veo", salida.todo())
        self.assertIn("chino", salida.sugerencias[0].motivo)
        # Al volver a pedir abajo se usa la sudadera, y el chino confirmado no se pierde
        self.assertEqual(ctx.prenda_actual.tipo, "sudadera")
        self.assertEqual(ctx.confirmadas[Zona.INFERIOR].tipo, "chino")

    def test_lo_de_abajo_se_compara_con_lo_que_se_ve_abajo(self):
        maquina, salida = crear_maquina(["llevo un chino beige", "no"], vision=sudadera_y_vaquero(0.7))
        maquina.ejecutar()
        self.assertIn("pero yo veo vaquero de color azul", salida.todo())


class TestConLLM(unittest.TestCase):
    def test_ocasion_y_negacion_con_llm(self):
        frase_boda = "tengo una boda, ¿qué me pongo abajo?"
        boda = respuesta_llm(accion="pedir", zona="inferior", formalidad=3)
        cliente = ClienteGuion({frase_boda: boda})
        maquina, salida = crear_maquina(
            [frase_boda, "algo que no sea negro", "vale"],
            interprete=InterpreteLLM(cliente=cliente),
        )
        maquina.ejecutar()

        # La boda pide el pantalón de traje; al evitar el negro se relaja el estilo y se avisa
        self.assertEqual(salida.sugerencias[0].prenda.id, "inf-03")
        self.assertNotEqual(salida.sugerencias[1].prenda.color, "negro")
        self.assertIn("el estilo", salida.sugerencias[1].restricciones_relajadas)
        self.assertIs(maquina.estado, Estado.FIN)


class TestPoliticaFusion(unittest.TestCase):
    def test_confianza_baja_pide_confirmacion(self):
        maquina, salida = crear_maquina(["sí", "qué pantalón me pongo", "vale"], confianza=0.4)
        ctx = maquina.ejecutar()
        self.assertIn("no estoy seguro", salida.dichos[1])
        self.assertIs(ctx.prenda_actual.fuente, Fuente.USUARIO)
        self.assertEqual(len(salida.sugerencias), 1)

    def test_confianza_baja_el_usuario_corrige(self):
        maquina, _ = crear_maquina(["no, es una camisa blanca", "salir"], confianza=0.4)
        ctx = maquina.ejecutar()
        self.assertEqual((ctx.prenda_actual.tipo, ctx.prenda_actual.color), ("camisa", "blanco"))

    def test_sin_deteccion_pregunta_al_usuario(self):
        maquina, salida = crear_maquina(["una sudadera gris", "salir"], tipo=None)
        ctx = maquina.ejecutar()
        self.assertIn("No consigo ver", salida.dichos[1])
        self.assertEqual(ctx.prenda_actual.tipo, "sudadera")

    def test_contradiccion_con_vision_segura_gana_vision(self):
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con mi camisa verde?", "salir"], confianza=0.95
        )
        ctx = maquina.ejecutar()
        self.assertIn("La cámara ve con bastante claridad", salida.todo())
        self.assertEqual(ctx.prenda_actual.tipo, "camiseta")
        self.assertEqual(len(salida.sugerencias), 1)

    def test_si_el_usuario_insiste_se_le_hace_caso(self):
        maquina, _ = crear_maquina(
            ["llevo una camisa verde", "que no, llevo una camisa verde", "salir"], confianza=0.95
        )
        ctx = maquina.ejecutar()
        self.assertEqual((ctx.prenda_actual.tipo, ctx.prenda_actual.color), ("camisa", "verde"))

    def test_contradiccion_con_vision_dudosa_pide_aclaracion(self):
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con mi camisa verde?", "sí", "vale"], confianza=0.7
        )
        ctx = maquina.ejecutar()
        self.assertIn("pero yo veo", salida.todo())
        self.assertEqual(ctx.prenda_actual.tipo, "camisa")
        self.assertEqual(len(salida.sugerencias), 1)

    def test_voz_no_entendida_pasa_a_teclado(self):
        maquina, salida = crear_maquina(
            [None, "blablabla"], teclado=["qué pantalón va con esto", "salir"]
        )
        maquina.ejecutar()
        self.assertIn("No te he entendido", salida.todo())
        self.assertIn("Escríbelo con el teclado", salida.todo())
        self.assertEqual(len(salida.sugerencias), 1)

    def test_sin_prendas_compatibles_relaja_y_avisa(self):
        maquina, salida = crear_maquina(["quiero un pantalón rojo", "salir"])
        maquina.ejecutar()
        self.assertTrue(salida.sugerencias[0].restricciones_relajadas)
        self.assertIn("no he tenido en cuenta el color", salida.todo())


if __name__ == "__main__":
    unittest.main()
