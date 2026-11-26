"""Pruebas de la escritura del catálogo que usa el alta de prendas."""

import tempfile
import unittest
from pathlib import Path

from asistente.catalogo import cargar_catalogo, guardar_catalogo, siguiente_id
from asistente.modelos import Zona


class TestSiguienteId(unittest.TestCase):
    def test_catalogo_vacio(self):
        self.assertEqual(siguiente_id([], Zona.SUPERIOR), "sup-01")
        self.assertEqual(siguiente_id([], Zona.INFERIOR), "inf-01")

    def test_continua_la_numeracion_de_su_zona(self):
        prendas = [{"id": "sup-01"}, {"id": "sup-07"}, {"id": "inf-03"}, {"id": "a-mano"}]
        self.assertEqual(siguiente_id(prendas, Zona.SUPERIOR), "sup-08")
        self.assertEqual(siguiente_id(prendas, Zona.INFERIOR), "inf-04")


class TestGuardarCatalogo(unittest.TestCase):
    def test_lo_guardado_se_puede_cargar(self):
        datos = {
            "_comentario": "prueba",
            "prendas": [
                {"id": "sup-01", "zona": "superior", "tipo": "camiseta", "color": "rojo",
                 "formalidad": 1, "imagen": "sup-01.jpg", "confianza": 0.4, "revisar": True},
                {"id": "inf-01", "zona": "inferior", "tipo": "vaquero", "color": "azul",
                 "formalidad": 2, "imagen": "inf-01.jpg"},
            ],
        }
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "catalogo.json"
            guardar_catalogo(ruta, datos)
            prendas = cargar_catalogo(ruta)

            # Una prenda por línea para corregirlo a mano con comodidad
            self.assertEqual(len(ruta.read_text(encoding="utf-8").splitlines()), 7)

        self.assertEqual([p.id for p in prendas], ["sup-01", "inf-01"])
        self.assertEqual(prendas[1].zona, Zona.INFERIOR)


if __name__ == "__main__":
    unittest.main()
