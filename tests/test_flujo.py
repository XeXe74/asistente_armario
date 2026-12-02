"""Recorridos completos de la máquina de estados con módulos simulados."""

import unittest

from asistente.modelos import Fuente, ObservacionVisual, Zona
from asistente.nucleo import Estado
from asistente.voz.interprete_llm import InterpreteLLM
from tests.dobles import VisionFija, VisionQueSeAclara, crear_maquina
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

    def test_la_ayuda_usa_la_prenda_que_ve(self):
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(["pon música"], vision=vision)
        maquina.ejecutar()
        self.assertIn("¿qué pantalón va con esta sudadera?", salida.todo())

    def test_lo_de_abajo_se_compara_con_lo_que_se_ve_abajo(self):
        maquina, salida = crear_maquina(["llevo un chino beige", "no"], vision=sudadera_y_vaquero(0.7))
        maquina.ejecutar()
        self.assertIn("pero yo veo un vaquero azul", salida.todo())


class TestConjunto(unittest.TestCase):
    def sudadera(self) -> VisionFija:
        """La cámara solo ve la sudadera blanca: el pantalón no sale en el encuadre."""
        return VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))

    def test_no_pregunta_mientras_el_usuario_se_coloca(self):
        vision = VisionQueSeAclara(
            ObservacionVisual(Zona.SUPERIOR, "polo", "blanco", 0.4),
            ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9),
            consultas_dudosas=3,
        )
        maquina, salida = crear_maquina(["salir"], vision=vision, intentos_captura=6)
        maquina.ejecutar()
        self.assertNotIn("no estoy seguro", salida.todo())
        self.assertIn("una sudadera blanca", salida.todo())

    def test_con_una_sudadera_no_propone_un_pantalon_de_traje(self):
        maquina, salida = crear_maquina(["¿qué pantalón va con esta sudadera?"], vision=self.sudadera())
        maquina.ejecutar()
        self.assertNotEqual(salida.sugerencias[0].prenda.tipo, "pantalon de traje")

    def test_ese_pantalon_es_el_sugerido(self):
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con esta sudadera?", "y con ese pantalón ¿qué me pongo arriba?"],
            vision=self.sudadera(),
        )
        ctx = maquina.ejecutar()

        # Lo de arriba se combina con el pantalón propuesto, no con la sudadera
        pantalon, arriba = salida.sugerencias
        self.assertIs(arriba.prenda.zona, Zona.SUPERIOR)
        self.assertIs(ctx.prenda_actual.fuente, Fuente.SUGERENCIA)
        self.assertEqual(ctx.prenda_actual.tipo, pantalon.prenda.tipo)
        self.assertIn("que te he propuesto", arriba.motivo)


class TestReferenciaALaSugerencia(unittest.TestCase):
    def test_para_ese_chandal_es_el_sugerido(self):
        # La cámara solo ve la sudadera; el primer pantalón sugerido es el chándal gris
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con esta sudadera?", "¿y qué me recomiendas para ese chándal?"], vision=vision
        )
        ctx = maquina.ejecutar()

        chandal, arriba = salida.sugerencias
        self.assertEqual(chandal.prenda.tipo, "chandal")
        self.assertNotIn("Entendido, llevas", salida.todo())
        self.assertIs(arriba.prenda.zona, Zona.SUPERIOR)
        self.assertIn("el chándal gris que te he propuesto", arriba.motivo)


class TestNuncaLaMismaZona(unittest.TestCase):
    def test_si_no_ve_lo_de_abajo_lo_pregunta(self):
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(["quiero una camiseta", "llevo un vaquero azul"], vision=vision)
        maquina.ejecutar()

        self.assertIn("no lo veo en la cámara", salida.todo())
        # La única sugerencia llega después de saber qué lleva abajo, y se combina con eso
        sugerencia, = salida.sugerencias
        self.assertIs(sugerencia.prenda.zona, Zona.SUPERIOR)
        self.assertIn("vaquero azul", sugerencia.motivo)

    def test_si_lo_de_abajo_se_ve_con_dudas_lo_confirma(self):
        vision = sudadera_y_vaquero(confianza_abajo=0.5)
        maquina, salida = crear_maquina(["quiero una camiseta", "sí"], vision=vision)
        maquina.ejecutar()

        self.assertIn("Creo que es un vaquero azul", salida.todo())
        sugerencia, = salida.sugerencias
        self.assertIn("vaquero azul", sugerencia.motivo)

    def test_nunca_sugiere_con_una_prenda_de_la_misma_zona(self):
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(["quiero una camiseta", "no sé", "salir"], vision=vision)
        maquina.ejecutar()
        self.assertEqual(salida.sugerencias, [])


class TestAclaracion(unittest.TestCase):
    def vision(self) -> VisionFija:
        """La cámara ve la sudadera y, con dudas, un chándal negro abajo."""
        return VisionFija(
            ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9),
            ObservacionVisual(Zona.INFERIOR, "chandal", "negro", 0.7),
        )

    def test_pregunta_cual_de_las_dos_sin_mezclarlas(self):
        maquina, salida = crear_maquina(
            ["¿Y qué parte de arriba me recomiendas con este chino?", "el chino"], vision=self.vision()
        )
        ctx = maquina.ejecutar()

        # No se inventa el color del chino ni pregunta con un sí o no confuso
        self.assertIn("Dices que llevas un chino, pero yo veo un chándal negro. ¿Cuál es: el chino o el chándal?", salida.todo())
        self.assertIn("chino", salida.sugerencias[0].motivo)
        self.assertIn("chino", salida.sugerencias[0].motivo)

    def test_si_discrepa_solo_el_color_pregunta_el_color(self):
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "gris", 0.7))
        maquina, salida = crear_maquina(["mi sudadera es blanca", "blanca"], vision=vision)
        maquina.ejecutar()
        self.assertIn("¿De qué color es: blanca o gris?", salida.todo())


class TestMemoria(unittest.TestCase):
    """Solo cuentan la cámara, lo que el usuario corrige mientras valga y lo sugerido con «ese»."""

    def solo_sudadera(self) -> VisionFija:
        return VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))

    def test_lo_dicho_sin_camara_vale_solo_para_la_peticion_en_curso(self):
        maquina, salida = crear_maquina(
            ["quiero una camiseta", "llevo un vaquero azul", "otra", "quiero una camisa", "salir"],
            vision=self.solo_sudadera(),
        )
        maquina.ejecutar()

        # «Otra» sigue con el vaquero; la petición nueva vuelve a preguntar porque la cámara no lo ve
        self.assertEqual(len(salida.sugerencias), 2)
        self.assertEqual(salida.todo().count("no lo veo en la cámara"), 2)

    def test_lo_corregido_vale_mientras_la_camara_vea_lo_mismo(self):
        vision = VisionFija(
            ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9),
            ObservacionVisual(Zona.INFERIOR, "chandal", "negro", 0.7),
        )
        maquina, salida = crear_maquina(
            ["¿qué me pongo arriba con este chino?", "el chino", "quiero una camisa"], vision=vision
        )
        maquina.ejecutar()

        # La cámara sigue viendo el «chándal» que se corrigió: no vuelve a preguntar
        self.assertEqual(salida.todo().count("¿Cuál es"), 1)
        self.assertTrue(all("chino" in s.motivo for s in salida.sugerencias))

    def test_sin_ese_no_usa_lo_sugerido(self):
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con esta sudadera?", "¿qué me pongo arriba?", "salir"], vision=self.solo_sudadera()
        )
        maquina.ejecutar()
        self.assertEqual(len(salida.sugerencias), 1)
        self.assertIn("no lo veo en la cámara", salida.todo())


class TestExplicaciones(unittest.TestCase):
    def test_si_no_hay_nada_mas_informal_lo_dice(self):
        vision = VisionFija(ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.9))
        maquina, salida = crear_maquina(
            ["¿qué pantalón va con esta sudadera?", "algo más informal", "algo más informal"], vision=vision
        )
        maquina.ejecutar()

        # Los dos informales del catálogo de prueba ya se han enseñado: lo dice en vez de relajar en silencio
        self.assertIn("No tengo nada más informal para abajo", salida.todo())
        self.assertNotIn("no he tenido en cuenta el estilo", salida.todo())


class TestHallazgosDeLaPrueba(unittest.TestCase):
    """Fallos vistos en los registros de las sesiones con usuarios."""

    def vision(self, arriba: str) -> VisionFija:
        """Arriba se ve bien; el pantalón, mal (sale como un pantalón de traje morado poco seguro)."""
        return VisionFija(
            ObservacionVisual(Zona.SUPERIOR, arriba, "negro", 0.9),
            ObservacionVisual(Zona.INFERIOR, "pantalon de traje", "morado", 0.4),
        )

    def test_mas_informal_sigue_combinando_con_el_pantalon_sugerido(self):
        # P3: tras «¿y con ese pantalón?», «algo más informal» le preguntaba por su pantalón
        maquina, salida = crear_maquina(
            ["¿qué me recomiendas con este jersey?", "¿y con ese pantalón?", "algo más informal"],
            vision=self.vision("jersey"),
        )
        maquina.ejecutar()

        self.assertNotIn("necesito saber qué llevas abajo", salida.todo())
        self.assertEqual(len(salida.sugerencias), 3)
        self.assertIn("que te he propuesto", salida.sugerencias[2].motivo)

    def test_al_corregir_no_hereda_el_color_de_otra_zona(self):
        # P2: la cámara dudaba del pantalón morado y al decir «este jersey» salió «jersey morado»
        maquina, salida = crear_maquina(
            ["¿qué me pongo con este pantalón?", "¿qué me pongo con este jersey?"], vision=self.vision("chaqueta")
        )
        maquina.ejecutar()
        self.assertNotIn("jersey morado", salida.todo())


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
        self.assertIn("te he entendido", salida.todo())
        self.assertIn("Escríbelo con el teclado", salida.todo())
        self.assertEqual(len(salida.sugerencias), 1)

    def test_sin_prendas_compatibles_relaja_y_avisa(self):
        maquina, salida = crear_maquina(["quiero un pantalón rojo", "salir"])
        maquina.ejecutar()
        self.assertTrue(salida.sugerencias[0].restricciones_relajadas)
        self.assertIn("no he tenido en cuenta el color", salida.todo())


if __name__ == "__main__":
    unittest.main()
