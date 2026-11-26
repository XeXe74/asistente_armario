"""Pruebas de la parte de la visión que no necesita modelos ni cámara."""

import unittest

from asistente.modelos import Zona
from asistente.vision.color import nombre_color
from asistente.vision.suavizado import Lectura, Suavizador
from asistente.vision.yolo_clip import CANDIDATOS
from asistente.vocabulario import PROMPTS_CLIP, TIPOS


def _lectura(tipo="camiseta", color="rojo", confianza=0.9):
    return Lectura(zona=TIPOS[tipo], tipo=tipo, color=color, confianza=confianza)


class TestNombreColor(unittest.TestCase):
    def test_colores_basicos(self):
        casos = {
            (10, 10, 10): "negro",
            (240, 240, 240): "blanco",
            (128, 128, 128): "gris",
            (200, 30, 30): "rojo",
            (30, 60, 200): "azul",
            (20, 30, 80): "marino",
            (40, 150, 60): "verde",
            (230, 210, 40): "amarillo",
            (230, 130, 20): "naranja",
            (110, 70, 30): "marron",
            (215, 195, 160): "beige",
            (240, 170, 190): "rosa",
            (120, 40, 160): "morado",
        }
        for rgb, esperado in casos.items():
            with self.subTest(rgb=rgb):
                self.assertEqual(nombre_color(*rgb), esperado)


class TestSuavizador(unittest.TestCase):
    def test_pocas_lecturas_no_opina(self):
        s = Suavizador(ventana=8, minimo=3)
        s.anadir(_lectura())
        s.anadir(_lectura())
        self.assertIsNone(s.observacion())

    def test_gana_el_tipo_mas_repetido(self):
        s = Suavizador(ventana=4)
        for tipo in ("camiseta", "camisa", "camiseta", "camiseta"):
            s.anadir(_lectura(tipo))
        obs = s.observacion()
        self.assertEqual(obs.tipo, "camiseta")
        self.assertEqual(obs.zona, Zona.SUPERIOR)

    def test_inestable_baja_la_confianza(self):
        estable, inestable = Suavizador(ventana=4), Suavizador(ventana=4)
        for tipo in ("camiseta",) * 4:
            estable.anadir(_lectura(tipo))
        for tipo in ("camiseta", "camisa", "camiseta", "polo"):
            inestable.anadir(_lectura(tipo))
        self.assertLess(inestable.observacion().confianza, estable.observacion().confianza)

    def test_sin_prenda_la_mayoria_devuelve_none(self):
        s = Suavizador(ventana=4)
        for lectura in (None, None, _lectura(), None):
            s.anadir(lectura)
        self.assertIsNone(s.observacion())

    def test_ventana_olvida_lo_antiguo(self):
        s = Suavizador(ventana=3)
        for tipo in ("camisa", "camisa", "camisa", "sudadera", "sudadera", "sudadera"):
            s.anadir(_lectura(tipo))
        self.assertEqual(s.observacion().tipo, "sudadera")


class TestVocabularioVision(unittest.TestCase):
    def test_candidatos_y_prompts_usan_el_vocabulario(self):
        for tipos in CANDIDATOS.values():
            for tipo in tipos:
                self.assertIn(tipo, TIPOS)
                self.assertIn(tipo, PROMPTS_CLIP)

    def test_candidatos_de_una_clase_comparten_zona(self):
        for clase, tipos in CANDIDATOS.items():
            with self.subTest(clase=clase):
                self.assertEqual(len({TIPOS[t] for t in tipos}), 1)


if __name__ == "__main__":
    unittest.main()
