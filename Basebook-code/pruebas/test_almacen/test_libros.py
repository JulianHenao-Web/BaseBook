import unittest
from unittest.mock import patch
from postgrest.exceptions import APIError

from almacen.libros import agregar_libro, LibroYaRegistrado
from almacen.libros import obtener_libro
from almacen.libros import buscar_en_catalogo
from almacen.libros import actualizar_libro, EjemplaresInvalidos
from almacen.libros import cambiar_estado_libro

class TestLibros(unittest.TestCase):

    @patch("almacen.libros.registrar_log")
    @patch("almacen.libros.cliente_admin")
    def test_cambiar_estado_libro(self, cliente_mock, log_mock):

        tabla = cliente_mock.return_value.table.return_value

        tabla.update.return_value.eq.return_value.execute.return_value.data = [
            {
                "isbn": "9780156012195",
                "estado": "inactivo"
            }
        ]

        resultado = cambiar_estado_libro(
            "9780156012195", "inactivo"
        )

        self.assertEqual(resultado["estado"], "inactivo")

        tabla.update.assert_called_once_with({
            "estado": "inactivo"
        })

        log_mock.assert_called_once()

    @patch("almacen.libros.cliente_admin")
    def test_estado_invalido(self, cliente_mock):

        with self.assertRaises(ValueError):
            cambiar_estado_libro(
                "9780156012195", "eliminado"
            )

        cliente_mock.assert_not_called()

    @patch("almacen.libros.registrar_log")
    @patch("almacen.libros.cliente_admin")
    @patch("almacen.libros.obtener_libro")
    def test_actualizar_libro(self, obtener_mock, cliente_mock, log_mock):

        obtener_mock.return_value = {
            "isbn": "9780156012195",
            "total_ejemplares": 10,
            "ejemplares_disponibles": 7
        }

        tabla = cliente_mock.return_value.table.return_value
        consulta = tabla.update.return_value

        consulta.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = [
            {
                "total_ejemplares": 5,
                "ejemplares_disponibles": 2
            }
        ]

        resultado = actualizar_libro(
            "9780156012195",
            {"total_ejemplares": 5}
        )

        tabla.update.assert_called_once_with({
            "total_ejemplares": 5,
            "ejemplares_disponibles": 2
        })

        self.assertEqual(resultado["ejemplares_disponibles"], 2)
        log_mock.assert_called_once()


    @patch("almacen.libros.cliente_admin")
    @patch("almacen.libros.obtener_libro")
    def test_actualizar_ejemplares_invalidos(
        self, obtener_mock, cliente_mock
    ):

        obtener_mock.return_value = {
            "total_ejemplares": 10,
            "ejemplares_disponibles": 7
        }

        with self.assertRaises(EjemplaresInvalidos):
            actualizar_libro(
                "9780156012195",
                {"total_ejemplares": 2}
            )

        cliente_mock.assert_not_called()

    @patch("almacen.libros.cliente_admin")
    def test_buscar_catalogo_titulo(self, cliente_mock):
        consulta = cliente_mock.return_value.table.return_value.select.return_value
        filtro = consulta.ilike.return_value
        orden = filtro.order.return_value
        orden.range.return_value.execute.return_value.data = [
            {"titulo": "Aprendiendo Python"}
        ]

        resultado = buscar_en_catalogo("Python", 10, 20)

        self.assertEqual(len(resultado), 1)
        consulta.ilike.assert_called_once_with("titulo", "%Python%")
        orden.range.assert_called_once_with(20, 29)


    @patch("almacen.libros.cliente_admin")
    def test_buscar_catalogo_autor(self, cliente_mock):
        consulta = cliente_mock.return_value.table.return_value.select.return_value
        consulta.ilike.return_value.order.return_value.range.return_value.execute.return_value.data = []

        resultado = buscar_en_catalogo("Gabriel", campo="autor")

        self.assertEqual(resultado, [])
        consulta.ilike.assert_called_once_with("autor", "%Gabriel%")  

    @patch("almacen.libros.cliente_admin")
    def test_busqueda_vacia(self, cliente_mock):
        resultado = buscar_en_catalogo("   ")

        self.assertEqual(resultado, [])
        cliente_mock.assert_not_called()

    @patch("almacen.libros.cliente_admin")
    def test_obtener_libro(self, cliente_mock):

        libro = {
            "isbn": "9780156012195",
            "titulo": "El principito"
        }

        consulta = cliente_mock.return_value.table.return_value.select.return_value
        consulta.eq.return_value.execute.return_value.data = [libro]

        resultado = obtener_libro("9780156012195")

        self.assertEqual(resultado, libro)
        consulta.eq.assert_called_once_with("isbn","9780156012195")

    @patch ("almacen.libros.cliente_admin")
    def test_obtener_libro_inexistente(self, cliente_mock):

        consulta = cliente_mock.return_value.table.return_value.select.return_value
        consulta.eq.return_value.execute.return_value.data = []

        resultado = obtener_libro("999")

        self.assertIsNone(resultado)

    @patch("almacen.libros.registrar_log")
    @patch("almacen.libros.cliente_admin")
    def test_agregar_libro(self, cliente_mock, log_mock):

        datos = {
            "isbn": "9780156012195",
            "titulo": "El principito"
        }

        cliente = cliente_mock.return_value

        cliente.table.return_value.insert.return_value.execute.return_value.data = [
            {**datos, "total_ejemplares": 5, "ejemplares_disponibles": 5}
        ]

        resultado = agregar_libro(datos, 5)

        self.assertEqual(resultado["total_ejemplares"], 5)
        self.assertEqual(resultado["ejemplares_disponibles"], 5)

        log_mock.assert_called_once()

    @patch("almacen.libros.registrar_log")
    @patch("almacen.libros.cliente_admin")
    
    def test_libro_duplicado(self, cliente_mock, log_mock):

        datos = {
            "isbn": "9780156012195",
            "titulo": "El principito"
        }

        cliente = cliente_mock.return_value

        cliente.table.return_value.insert.return_value.execute.side_effect = APIError({
            "code": "23505",
            "message": "ISBN duplicado"
        })

        with self.assertRaises(LibroYaRegistrado):
            agregar_libro(datos, 5)

        log_mock.assert_not_called()