"""Pruebas de la parte de la visión que no necesita modelos ni cámara."""

import unittest

from asistente.modelos import ObservacionVisual, Zona
from asistente.vision.color import combinar_color, nombre_color
from asistente.vision.suavizado import Lectura, Suavizador
from asistente.vision.yolo_clip import CANDIDATOS, mas_visible
from asistente.vocabulario import COLOR_CLIP, COLORES, PROMPTS_CLIP, TIPO_CLIP, TIPOS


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


    def test_blanco_con_luz_de_color(self):
        # Sudadera blanca bajo una luz que la tiñe de magenta (valores medidos con la webcam)
        self.assertEqual(nombre_color(170, 136, 170), "blanco")
        self.assertEqual(nombre_color(166, 136, 162), "blanco")

    def test_prendas_reales_del_catalogo(self):
        # Colores dominantes medidos en las fotos del catálogo
        self.assertEqual(nombre_color(188, 175, 158), "beige")
        self.assertEqual(nombre_color(155, 149, 138), "beige")
        self.assertEqual(nombre_color(140, 126, 109), "beige")
        self.assertEqual(nombre_color(59, 27, 33), "rojo")
        self.assertEqual(nombre_color(222, 221, 217), "blanco")



class TestCombinarColor(unittest.TestCase):
    def test_clip_seguro_decide_aunque_las_reglas_digan_otra_cosa(self):
        # Gris claro que las reglas leen como blanco (sup-02 del catálogo)
        self.assertEqual(combinar_color({"gris": 0.83, "beige": 0.13, "blanco": 0.04}, "blanco"), "gris")

    def test_si_clip_duda_desempatan_las_reglas(self):
        # Chino beige: CLIP duda entre blanco y beige (inf-02 del catálogo)
        self.assertEqual(combinar_color({"blanco": 0.51, "beige": 0.43, "gris": 0.06}, "beige"), "beige")

    def test_las_reglas_solo_desempatan_entre_los_dos_mejores(self):
        # Vaquero desteñido: las reglas dicen blanco, que CLIP ni considera (inf-03 del catálogo)
        self.assertEqual(combinar_color({"azul": 0.54, "gris": 0.27, "blanco": 0.1}, "blanco"), "azul")
        self.assertEqual(combinar_color({"azul": 0.54, "gris": 0.27}, None), "azul")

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

    def test_color_inestable_baja_la_confianza(self):
        estable, inestable = Suavizador(ventana=4), Suavizador(ventana=4)
        for color in ("blanco",) * 4:
            estable.anadir(_lectura("sudadera", color))
        for color in ("blanco", "gris", "blanco", "gris"):
            inestable.anadir(_lectura("sudadera", color))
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

    def test_clip_conoce_todos_los_tipos_y_colores(self):
        self.assertEqual(set(TIPO_CLIP), set(TIPOS))
        self.assertEqual(set(COLOR_CLIP), COLORES)

    def test_candidatos_de_una_clase_comparten_zona(self):
        for clase, tipos in CANDIDATOS.items():
            with self.subTest(clase=clase):
                self.assertEqual(len({TIPOS[t] for t in tipos}), 1)



class TestDosZonas(unittest.TestCase):
    def test_sin_zona_gana_la_prenda_que_mejor_se_ve(self):
        arriba = ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.6)
        abajo = ObservacionVisual(Zona.INFERIOR, "vaquero", "azul", 0.8)
        self.assertIs(mas_visible([arriba, abajo], Zona.SUPERIOR), abajo)
        self.assertIsNone(mas_visible([], Zona.SUPERIOR))

    def test_si_empatan_gana_la_zona_preferida(self):
        arriba = ObservacionVisual(Zona.SUPERIOR, "sudadera", "blanco", 0.8)
        abajo = ObservacionVisual(Zona.INFERIOR, "vaquero", "azul", 0.8)
        self.assertIs(mas_visible([abajo, arriba], Zona.SUPERIOR), arriba)

if __name__ == "__main__":
    unittest.main()
