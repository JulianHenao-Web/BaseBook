import unittest
from datetime import date, timedelta
from unittest.mock import patch

import main
from almacen.api_libros import LibroExterno


class PruebasInterfazWeb(unittest.TestCase):
    def setUp(self):
        main.app.config.update(TESTING=True, SECRET_KEY="clave-de-prueba")
        self.cliente = main.app.test_client()

    def _token_csrf(self, ruta):
        self.cliente.get(ruta)
        with self.cliente.session_transaction() as sesion:
            return sesion["_csrf_token"]

    def test_paginas_principales_y_estilos_cargan(self):
        for ruta in ("/", "/login", "/registro", "/static/styles.css"):
            with self.subTest(ruta=ruta):
                respuesta = self.cliente.get(ruta)
                try:
                    self.assertEqual(respuesta.status_code, 200)
                finally:
                    respuesta.close()

    def test_login_sigue_mostrando_la_interfaz_si_falta_supabase(self):
        token = self._token_csrf("/login")

        with patch(
            "main._operar_usuarios",
            side_effect=main.ServicioNoDisponible(
                "El servicio no esta disponible"
            ),
        ):
            respuesta = self.cliente.post(
                "/login",
                data={
                    "csrf_token": token,
                    "correo": "lector@example.com",
                    "contrasena": "contrasena-segura",
                },
            )

        self.assertEqual(respuesta.status_code, 503)
        self.assertIn(b"El servicio no esta disponible", respuesta.data)

    def test_login_crea_sesion_sin_guardar_credenciales(self):
        token = self._token_csrf("/login")
        usuario = {
            "id": "usuario-1",
            "nombre": "Lector",
            "apellido": "Prueba",
            "rol": "lector",
            "sesion": {"access_token": "secreto"},
        }

        with patch("main._operar_usuarios", return_value=usuario):
            respuesta = self.cliente.post(
                "/login",
                data={
                    "csrf_token": token,
                    "correo": "lector@example.com",
                    "contrasena": "contrasena-segura",
                },
            )

        self.assertEqual(respuesta.status_code, 302)
        with self.cliente.session_transaction() as sesion:
            self.assertEqual(sesion["usuario"]["id"], "usuario-1")
            self.assertNotIn("sesion", sesion["usuario"])
            self.assertNotIn("contrasena", sesion)

    def test_catalogo_sigue_cargando_si_falta_la_api(self):
        with patch(
            "main.importlib.import_module",
            side_effect=ModuleNotFoundError("almacen.api_libros"),
        ):
            respuesta = self.cliente.get("/?q=libro")

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn(b"Este servicio no est", respuesta.data)

    def test_registro_valida_contrasena_antes_de_acceder_al_servicio(self):
        token = self._token_csrf("/registro")

        respuesta = self.cliente.post(
            "/registro",
            data={
                "csrf_token": token,
                "nombre": "Lector",
                "correo": "lector@example.com",
                "contrasena": "corta",
                "confirmar_contrasena": "corta",
            },
        )

        self.assertEqual(respuesta.status_code, 400)
        self.assertIn(b"al menos 8 caracteres", respuesta.data)

    def test_registro_envia_datos_al_modulo_de_usuarios(self):
        token = self._token_csrf("/registro")

        with patch("main._operar_usuarios") as operar_mock:
            respuesta = self.cliente.post(
                "/registro",
                data={
                    "csrf_token": token,
                    "nombre": "Lector",
                    "apellido": "Prueba",
                    "correo": "lector@example.com",
                    "documento": "12345",
                    "telefono": "",
                    "contrasena": "contrasena-segura",
                    "confirmar_contrasena": "contrasena-segura",
                },
            )

        self.assertEqual(respuesta.status_code, 302)
        operar_mock.assert_called_once_with(
            "registrar_usuario",
            error_http=400,
            correo="lector@example.com",
            contrasena="contrasena-segura",
            nombre="Lector",
            apellido="Prueba",
            documento="12345",
            telefono=None,
        )

    @patch("main._buscar_libros")
    def test_muestra_datos_del_catalogo(self, buscar_mock):
        buscar_mock.return_value = (
            LibroExterno(
                clave="/works/OL1W",
                titulo="Libro de ejemplo",
                autores=("Autora de prueba",),
                anio_primera_publicacion=2020,
                editoriales=("Editorial",),
                isbn=("1234567890",),
                idiomas=("spa",),
                cantidad_ediciones=2,
                portada_url=None,
                url_openlibrary="https://openlibrary.org/works/OL1W",
            ),
        )

        respuesta = self.cliente.get("/?q=ejemplo")

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn(b"Libro de ejemplo", respuesta.data)
        self.assertIn(b"Autora de prueba", respuesta.data)

    def _iniciar_sesion_prueba(self, rol="bibliotecario"):
        with self.cliente.session_transaction() as sesion:
            sesion["usuario"] = {
                "id": "usuario-prueba",
                "nombre": "Usuario",
                "apellido": "Prueba",
                "rol": rol,
            }
            sesion["_csrf_token"] = "csrf-prueba"
        return "csrf-prueba"

    def test_bibliotecario_registra_prestamo_con_reglas_y_parametros(self):
        token = self._iniciar_sesion_prueba("bibliotecario")
        lector = {"id": "lector-1", "rol": "lector", "activo": True}
        libro = {
            "isbn": "9788478886135",
            "estado": "activo",
            "ejemplares_disponibles": 1,
        }

        with patch("main._operar_servicio") as operar:
            operar.side_effect = [lector, libro, 0, [], 7, {"id": 15}]
            respuesta = self.cliente.post(
                "/prestamos/nuevo",
                data={
                    "csrf_token": token,
                    "usuario_id": "lector-1",
                    "isbn": "9788478886135",
                },
            )

        self.assertEqual(respuesta.status_code, 302)
        self.assertEqual(
            operar.call_args.args,
            ("almacen.prestamos", "crear_prestamo"),
        )
        datos = operar.call_args.kwargs
        self.assertEqual(datos["usuario_id"], "lector-1")
        self.assertEqual(datos["isbn"], "9788478886135")
        self.assertEqual(datos["registrado_por"], "usuario-prueba")
        self.assertEqual(
            datos["fecha_limite"],
            date.today() + timedelta(days=7),
        )

    def test_lector_no_puede_registrar_prestamo(self):
        token = self._iniciar_sesion_prueba("lector")
        with patch("main._operar_servicio") as operar:
            respuesta = self.cliente.post(
                "/prestamos/nuevo",
                data={
                    "csrf_token": token,
                    "usuario_id": "lector-1",
                    "isbn": "9788478886135",
                },
            )

        self.assertEqual(respuesta.status_code, 302)
        operar.assert_not_called()

    def test_devolucion_tardia_genera_multa_con_actor(self):
        token = self._iniciar_sesion_prueba("bibliotecario")
        prestamo = {
            "id": 15,
            "usuario_id": "lector-1",
            "isbn": "9788478886135",
            "estado": "activo",
            "fecha_limite": (date.today() - timedelta(days=2)).isoformat(),
        }

        with patch("main._operar_servicio") as operar:
            operar.side_effect = [
                prestamo,
                1000,
                {"estado": "devuelto"},
                {"id": 4},
            ]
            respuesta = self.cliente.post(
                "/prestamos/15/devolver",
                data={"csrf_token": token},
            )

        self.assertEqual(respuesta.status_code, 302)
        llamada_multa = operar.call_args_list[-1]
        self.assertEqual(
            llamada_multa.args,
            ("almacen.multas", "crear_multa"),
        )
        self.assertEqual(llamada_multa.kwargs["dias_retraso"], 2)
        self.assertEqual(llamada_multa.kwargs["valor_dia"], 1000)
        self.assertEqual(llamada_multa.kwargs["monto"], 2000)
        self.assertEqual(llamada_multa.kwargs["actor_id"], "usuario-prueba")

    def test_devolucion_a_tiempo_no_consulta_ni_crea_multa(self):
        token = self._iniciar_sesion_prueba("bibliotecario")
        prestamo = {
            "id": 16,
            "usuario_id": "lector-1",
            "isbn": "9788478886135",
            "estado": "activo",
            "fecha_limite": (date.today() + timedelta(days=2)).isoformat(),
        }

        with patch("main._operar_servicio") as operar:
            operar.side_effect = [prestamo, {"estado": "devuelto"}]
            respuesta = self.cliente.post(
                "/prestamos/16/devolver",
                data={"csrf_token": token},
            )

        self.assertEqual(respuesta.status_code, 302)
        nombres = [llamada.args[1] for llamada in operar.call_args_list]
        self.assertEqual(nombres, ["obtener_prestamo", "marcar_devuelto"])

    def test_bibliotecario_registra_pago_de_multa(self):
        token = self._iniciar_sesion_prueba("bibliotecario")
        with patch("main._operar_servicio", return_value={"id": 5}) as operar:
            respuesta = self.cliente.post(
                "/multas/5/pagar",
                data={"csrf_token": token},
            )

        self.assertEqual(respuesta.status_code, 302)
        operar.assert_called_once()
        self.assertEqual(
            operar.call_args.args,
            ("almacen.multas", "marcar_pagada"),
        )
        self.assertEqual(operar.call_args.kwargs["multa_id"], 5)
        self.assertEqual(operar.call_args.kwargs["actor_id"], "usuario-prueba")

    def test_lector_no_puede_registrar_pago_de_multa(self):
        token = self._iniciar_sesion_prueba("lector")
        with patch("main._operar_servicio") as operar:
            respuesta = self.cliente.post(
                "/multas/5/pagar",
                data={"csrf_token": token},
            )

        self.assertEqual(respuesta.status_code, 302)
        operar.assert_not_called()


if __name__ == "__main__":
    unittest.main()