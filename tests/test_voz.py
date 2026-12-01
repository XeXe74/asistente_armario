"""Pruebas de la limpieza de transcripciones de Whisper (sin modelo ni micrófono)."""

import unittest

from asistente.modelos import Accion
from asistente.voz.interprete_reglas import InterpreteReglas
from asistente.voz.whisper import texto_valido


class TestTextoValido(unittest.TestCase):
    def test_vacio_es_none(self):
        self.assertIsNone(texto_valido(""))
        self.assertIsNone(texto_valido("  . "))

    def test_descarta_alucinaciones(self):
        self.assertIsNone(texto_valido("Subtítulos realizados por la comunidad de Amara.org"))
        self.assertIsNone(texto_valido("¡Gracias por ver el vídeo!"))

    def test_descarta_trozos_copiados_de_la_pista(self):
        pista = "Prendas y colores: camiseta, sudadera, vaquero, negro, blanco."
        self.assertIsNone(texto_valido("Prendas y colores", pista))
        self.assertIsNone(texto_valido("Sudadera, vaquero.", pista))
        self.assertEqual(texto_valido("¿Qué va con esta sudadera?", pista), "¿Qué va con esta sudadera?")
        self.assertEqual(texto_valido("Sudadera.", pista), "Sudadera")

    def test_conserva_la_frase(self):
        self.assertEqual(texto_valido(" Dame otra. "), "Dame otra")


class TestTranscripcionesReales(unittest.TestCase):
    """Frases tal como las devolvió Whisper con voces sintéticas en español."""

    def test_el_interprete_las_entiende(self):
        interprete = InterpreteReglas()
        casos = {
            "¡Qué pantalón va con esto!": Accion.PEDIR,
            "Algo más informal": Accion.MATIZAR,
            "Llevo una sudadera gris": Accion.CORREGIR,
            "Dame otra": Accion.OTRA,
            "Sí, me lo quedó": Accion.CONFIRMAR,
        }
        for texto, accion in casos.items():
            with self.subTest(texto=texto):
                self.assertIs(interprete.interpretar(texto).accion, accion)

    def test_beis_es_beige(self):
        self.assertEqual(InterpreteReglas().interpretar("quiero unos chinos beis").color, "beige")


if __name__ == "__main__":
    unittest.main()
