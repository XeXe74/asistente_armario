"""Comprueba que todos los módulos se pueden importar, incluidos los que las demás pruebas no usan."""

import importlib
import pkgutil
import unittest

import asistente


class TestModulos(unittest.TestCase):
    def test_todos_los_modulos_importan(self):
        for modulo in pkgutil.walk_packages(asistente.__path__, "asistente."):
            with self.subTest(modulo=modulo.name):
                importlib.import_module(modulo.name)


if __name__ == "__main__":
    unittest.main()
