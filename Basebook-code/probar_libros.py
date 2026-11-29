import os
import unittest
from uuid import uuid4

from almacen.conexion import cliente_admin
from almacen.libros import (
    agregar_libro,
    obtener_libro,
    descontar_ejemplar,
    devolver_ejemplar,
    LibroYaRegistrado,
    SinEjemplaresDisponibles,
    EjemplaresInvalidos,
)


@unittest.skipUnless(
    os.getenv("BASEBOOK_PRUEBAS_INTEGRACION") == "1",
    "Entorno de pruebas pendiente de autorizacion."
)
class TestIntegracionLibros(unittest.TestCase):

    def test_ciclo_de_ejemplares(self):
        isbn = f"prueba-{uuid4().hex}"

        datos = {
            "isbn": isbn,
            "titulo": "Libro temporal de prueba",
            "autor": "BaseBook"
        }

        libro = agregar_libro(datos, 1)

        try:
            self.assertEqual(libro["total_ejemplares"], 1)
            self.assertEqual(libro["ejemplares_disponibles"], 1)

            with self.assertRaises(LibroYaRegistrado):
                agregar_libro(datos, 1)

            descontar_ejemplar(isbn)

            self.assertEqual(
                obtener_libro(isbn)["ejemplares_disponibles"], 0
            )

            with self.assertRaises(SinEjemplaresDisponibles):
                descontar_ejemplar(isbn)

            devolver_ejemplar(isbn)

            self.assertEqual(
                obtener_libro(isbn)["ejemplares_disponibles"], 1
            )

            with self.assertRaises(EjemplaresInvalidos):
                devolver_ejemplar(isbn)

        finally:
            cliente_admin().table("libros").delete().eq(
                "isbn", isbn
            ).execute()


if __name__ == "__main__":
    unittest.main(verbosity=2)