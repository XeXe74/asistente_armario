import json
import unittest

from asistente.modelos import Accion, Zona
from asistente.voz.interprete_llm import InterpreteLLM, validar
from asistente.voz.interprete_reglas import InterpreteReglas


class TestInterpreteReglas(unittest.TestCase):
    def setUp(self):
        self.i = InterpreteReglas()

    def test_ordenes_cortas(self):
        casos = {
            "sí": Accion.CONFIRMAR,
            "Vale, me lo quedo": Accion.CONFIRMAR,
            "no": Accion.NEGAR,
            "no me gusta": Accion.NEGAR,
            "otra": Accion.OTRA,
            "dame otra": Accion.OTRA,
            "adiós": Accion.SALIR,
            "": Accion.DESCONOCIDA,
            "blablabla": Accion.DESCONOCIDA,
        }
        for texto, esperada in casos.items():
            with self.subTest(texto=texto):
                self.assertIs(self.i.interpretar(texto).accion, esperada)

    def test_peticion_con_deixis(self):
        r = self.i.interpretar("¿Qué pantalón va con esto?")
        self.assertIs(r.accion, Accion.PEDIR)
        self.assertIs(r.zona, Zona.INFERIOR)
        self.assertIsNone(r.prenda_puesta_tipo)

    def test_referencia_a_lo_puesto_tras_con(self):
        r = self.i.interpretar("¿qué pantalón va con mi camisa roja?")
        self.assertIs(r.zona, Zona.INFERIOR)
        self.assertIsNone(r.color)
        self.assertEqual((r.prenda_puesta_tipo, r.prenda_puesta_color), ("camisa", "rojo"))

    def test_otras_formas_de_pedir(self):
        # Transcripciones reales de Whisper, a veces sin tilde y con exclamación
        for frase in ("¡Que va mejor con esta sudadera!", "¿qué me queda mejor con este vaquero?"):
            with self.subTest(frase=frase):
                r = self.i.interpretar(frase)
                self.assertIs(r.accion, Accion.PEDIR)
                self.assertIsNotNone(r.prenda_puesta_tipo)

    def test_tipo_y_color(self):
        r = self.i.interpretar("quiero unos vaqueros azul marino")
        self.assertEqual((r.tipo, r.color, r.zona), ("vaquero", "marino", Zona.INFERIOR))

    def test_matices_de_formalidad(self):
        self.assertEqual(self.i.interpretar("algo más informal").ajuste_formalidad, -1)
        self.assertEqual(self.i.interpretar("menos informal").ajuste_formalidad, 1)
        r = self.i.interpretar("algo elegante")
        self.assertIs(r.accion, Accion.MATIZAR)
        self.assertEqual(r.formalidad, 3)

    def test_correcciones(self):
        r = self.i.interpretar("Llevo una camiseta negra")
        self.assertIs(r.accion, Accion.CORREGIR)
        self.assertEqual((r.prenda_puesta_tipo, r.prenda_puesta_color), ("camiseta", "negro"))
        r = self.i.interpretar("no es una camiseta, es una sudadera")
        self.assertEqual(r.prenda_puesta_tipo, "sudadera")

    def test_color_negado(self):
        r = self.i.interpretar("algo que no sea negro")
        self.assertIs(r.accion, Accion.MATIZAR)
        self.assertEqual((r.color, r.evitar_color), (None, "negro"))
        r = self.i.interpretar("quiero una camisa que no sea blanca, mejor azul")
        self.assertEqual((r.tipo, r.color, r.evitar_color), ("camisa", "azul", "blanco"))
        self.assertIsNone(self.i.interpretar("algo menos formal").evitar_color)


class ClienteFalso:
    """Imita al cliente de Ollama: devuelve una respuesta fija o lanza un error."""

    def __init__(self, respuesta=None, error=None):
        self.respuesta = respuesta
        self.error = error
        self.llamadas = 0

    def chat(self, **_kwargs):
        self.llamadas += 1
        if self.error:
            raise self.error
        return {"message": {"content": json.dumps(self.respuesta)}}


def respuesta_llm(**campos) -> dict:
    """JSON completo del esquema con los campos indicados y el resto a null."""
    base = {
        "accion": "desconocida", "zona": None, "tipo": None, "color": None,
        "evitar_color": None, "formalidad": None, "ajuste_formalidad": 0,
        "prenda_puesta_tipo": None, "prenda_puesta_color": None, "matiz": None,
    }
    return {**base, **campos}


class TestInterpreteLLM(unittest.TestCase):
    def test_ordenes_cortas_no_llaman_al_llm(self):
        cliente = ClienteFalso(respuesta_llm(accion="pedir"))
        i = InterpreteLLM(cliente=cliente)
        self.assertIs(i.interpretar("otra").accion, Accion.OTRA)
        self.assertIs(i.interpretar("sí").accion, Accion.CONFIRMAR)
        self.assertEqual(cliente.llamadas, 0)

    def test_frase_abierta_usa_el_llm(self):
        cliente = ClienteFalso(respuesta_llm(accion="pedir", zona="inferior", formalidad=3))
        r = InterpreteLLM(cliente=cliente).interpretar("tengo una boda, ¿qué me pongo abajo?")
        self.assertEqual(cliente.llamadas, 1)
        self.assertEqual((r.accion, r.zona, r.formalidad), (Accion.PEDIR, Zona.INFERIOR, 3))

    def test_respaldo_si_falla(self):
        cliente = ClienteFalso(error=TimeoutError("sin respuesta"))
        r = InterpreteLLM(cliente=cliente).interpretar("¿qué pantalón va con esto?")
        self.assertIs(r.accion, Accion.PEDIR)
        self.assertIs(r.zona, Zona.INFERIOR)

    def test_dice_quien_ha_entendido_la_frase(self):
        i = InterpreteLLM(cliente=ClienteFalso(respuesta_llm(accion="pedir", zona="inferior")))
        i.interpretar("otra")
        self.assertIn("orden corta", i.ultimo_origen)
        i.interpretar("¿qué me pongo abajo para salir?")
        self.assertTrue(i.ultimo_origen.startswith("LLM"))

        # Si el LLM no responde, el aviso dice que se han usado las reglas y por qué
        i = InterpreteLLM(cliente=ClienteFalso(error=TimeoutError("timed out")), timeout_s=8)
        i.interpretar("¿qué pantalón va con esto?")
        self.assertIn("reglas", i.ultimo_origen)
        self.assertIn("tardó más de 8 s", i.ultimo_origen)

    def test_mientras_carga_el_modelo_usa_las_reglas_sin_esperar(self):
        cliente = ClienteFalso(respuesta_llm(accion="pedir"))
        i = InterpreteLLM(cliente=cliente)
        i._cargado.clear()
        r = i.interpretar("¿qué pantalón va con esta sudadera?")
        self.assertIs(r.accion, Accion.PEDIR)
        self.assertEqual(cliente.llamadas, 0)
        self.assertIn("cargando", i.ultimo_origen)

    def test_avisa_al_terminar_de_cargar_aunque_se_suscriba_tarde(self):
        i = InterpreteLLM(cliente=ClienteFalso(respuesta_llm()))
        avisos = []
        # Si la carga termina antes de que la interfaz se suscriba, el mensaje se guarda
        i._anunciar_carga("LLM listo: qwen2.5:3b cargado en 2,1 s")
        i.avisar_al_cargar(avisos.append)
        self.assertEqual(avisos, ["LLM listo: qwen2.5:3b cargado en 2,1 s"])
        # Si ya estaba suscrita, se avisa en el momento
        i._anunciar_carga("otro aviso")
        self.assertEqual(avisos[-1], "otro aviso")

    def test_respaldo_si_json_invalido(self):
        cliente = ClienteFalso({"accion": "bailar"})
        r = InterpreteLLM(cliente=cliente).interpretar("quiero unos vaqueros azules por favor")
        self.assertEqual((r.accion, r.tipo), (Accion.PEDIR, "vaquero"))

    def test_reglas_mandan_si_el_llm_no_entiende(self):
        cliente = ClienteFalso(respuesta_llm(accion="desconocida"))
        r = InterpreteLLM(cliente=cliente).interpretar("vale, me lo quedo, muchas gracias")
        self.assertIs(r.accion, Accion.CONFIRMAR)

    def test_validar_descarta_lo_desconocido(self):
        datos = respuesta_llm(accion="pedir", tipo="vaqueros", color="fucsia", matiz=" striped ")
        r = validar(datos, "unos vaqueros fucsia de rayas")
        self.assertEqual((r.tipo, r.zona, r.color), ("vaquero", Zona.INFERIOR, None))
        self.assertEqual(r.matiz, "striped")

    def test_validar_descarta_lo_que_no_dice_la_frase(self):
        # El LLM se inventa el tipo y repite lo puesto como pedido: se descarta
        datos = respuesta_llm(
            accion="pedir", zona="superior", tipo="jersey", color="verde", ajuste_formalidad=-1,
            prenda_puesta_tipo="jersey", prenda_puesta_color="verde",
        )
        r = validar(datos, "llevo un jersey verde, ¿qué va abajo?")
        self.assertEqual((r.tipo, r.color, r.ajuste_formalidad), (None, None, 0))
        self.assertEqual((r.prenda_puesta_tipo, r.prenda_puesta_color), ("jersey", "verde"))
        r = validar(respuesta_llm(accion="pedir", tipo="camiseta"), "algo para el gimnasio")
        self.assertEqual((r.tipo, r.zona), (None, None))

    def test_reglas_mandan_y_el_llm_completa(self):
        # El LLM se inventa la formalidad intermedia; las reglas ya entendieron la frase
        cliente = ClienteFalso(respuesta_llm(accion="pedir", formalidad=2, evitar_color="negro"))
        r = InterpreteLLM(cliente=cliente).interpretar("algo que no sea negro")
        self.assertEqual((r.accion, r.evitar_color, r.formalidad), (Accion.MATIZAR, "negro", None))

        # La ocasión y el matiz sí los aporta el LLM
        datos = respuesta_llm(accion="pedir", tipo="camisa", formalidad=3, matiz="striped")
        i = InterpreteLLM(cliente=ClienteFalso(datos))
        r = i.interpretar("una camisa de rayas para una boda")
        self.assertEqual((r.tipo, r.formalidad, r.matiz), ("camisa", 3, "striped"))

    def test_acciones_finales_necesitan_a_las_reglas(self):
        cliente = ClienteFalso(respuesta_llm(accion="salir"))
        r = InterpreteLLM(cliente=cliente).interpretar("¿qué tiempo hace hoy en Madrid?")
        self.assertIs(r.accion, Accion.DESCONOCIDA)


if __name__ == "__main__":
    unittest.main()
