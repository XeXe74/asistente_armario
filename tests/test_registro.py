"""Pruebas del registro de sesiones para la prueba con usuarios."""

import json
import tempfile
import unittest
from pathlib import Path

from asistente.registro import InterpreteRegistrado, RegistroSesion, SalidaRegistrada, puntuacion_sus
from tests.dobles import crear_maquina


class TestRegistro(unittest.TestCase):
    def test_sesion_completa(self):
        with tempfile.TemporaryDirectory() as carpeta:
            registro = RegistroSesion("P1", Path(carpeta), {"voz": {"modo": "simulada", "interprete": "reglas"}})
            maquina, salida = crear_maquina(["¿qué pantalón va con esto?", "pon música", "otra", "me lo quedo"])
            maquina.interprete = InterpreteRegistrado(maquina.interprete, registro, lambda: "escrito")
            maquina.salida = SalidaRegistrada(salida, registro)
            maquina.ejecutar()
            resumen = registro.cerrar()

            self.assertEqual(resumen["turnos"], 4)
            self.assertEqual(resumen["no_entendidas"], 1)
            self.assertEqual(resumen["sugerencias"], 2)
            self.assertTrue(resumen["acepto_prenda"])
            self.assertEqual(resumen["entrada"], {"escrito": 4})

            # Un evento por línea y el resumen en su propio fichero
            lineas = registro.ruta.read_text(encoding="utf-8").splitlines()
            self.assertEqual(json.loads(lineas[0])["evento"], "inicio")
            self.assertTrue(registro.ruta.with_name(registro.ruta.stem + "_resumen.json").is_file())

            # Lo que dice el asistente sigue llegando a la salida de verdad
            self.assertIn("Te quedas con", salida.todo())


    def test_puntuacion_sus(self):
        # Lo mejor posible, lo peor posible y todo neutro
        self.assertEqual(puntuacion_sus([5, 1] * 5), 100)
        self.assertEqual(puntuacion_sus([1, 5] * 5), 0)
        self.assertEqual(puntuacion_sus([3] * 10), 50)

if __name__ == "__main__":
    unittest.main()
