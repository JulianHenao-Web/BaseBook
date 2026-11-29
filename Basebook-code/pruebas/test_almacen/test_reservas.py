
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from almacen.usuarios import ErrorBaseDatos
from almacen import reservas


def _respuesta(data=None):
    return SimpleNamespace(data=data)


class PruebasAlmacenReservas(unittest.TestCase):

    @patch("almacen.reservas.registrar_log")
    @patch("almacen.reservas.cliente_admin")
    def test_crear_reserva_guarda_datos_y_audita(self, cliente_admin, log):
        cliente = Mock()
        reserva = {
            "id": 1,
            "usuario_id": "u1",
            "isbn": "123",
            "estado": "en_espera",
        }

        (
            cliente.table.return_value.insert.return_value
            .select.return_value.execute.return_value
        ) = _respuesta([reserva])

        cliente_admin.return_value = cliente

        resultado = reservas.crear_reserva(
            "u1",
            "123",
            date(2026, 1, 1),
            date(2026, 1, 3),
            "b1",
        )

        self.assertEqual(resultado, reserva)

        datos = cliente.table.return_value.insert.call_args.args[0]
        self.assertEqual(datos["estado"], "en_espera")
        self.assertEqual(datos["fecha_reserva"], "2026-01-01")
        self.assertEqual(datos["fecha_limite_recogida"], "2026-01-03")

        log.assert_called_once_with(
            "b1",
            "reserva_creada",
            {
                "reserva_id": 1,
                "usuario_id": "u1",
                "isbn": "123",
            },
        )

    @patch("almacen.reservas.cliente_admin")
    def test_crear_reserva_rechaza_fecha_limite_anterior(
        self, cliente_admin
    ):
        with self.assertRaises(reservas.ErrorReservas):
            reservas.crear_reserva(
                "u1",
                "123",
                date(2026, 1, 5),
                date(2026, 1, 3),
            )

        cliente_admin.assert_not_called()

    @patch("almacen.reservas.cliente_admin")
    def test_crear_reserva_rechaza_datetime(self, cliente_admin):
        with self.assertRaises(reservas.ErrorReservas):
            reservas.crear_reserva(
                "u1",
                "123",
                datetime(2026, 1, 1, 10, 0),
                date(2026, 1, 3),
            )

        cliente_admin.assert_not_called()

    @patch("almacen.reservas.cliente_admin")
    def test_obtener_reserva_devuelve_registro(self, cliente_admin):
        cliente = Mock()
        reserva = {"id": 1, "estado": "en_espera"}

        (
            cliente.table.return_value.select.return_value
            .eq.return_value.limit.return_value.execute.return_value
        ) = _respuesta([reserva])

        cliente_admin.return_value = cliente

        self.assertEqual(reservas.obtener_reserva(1), reserva)

    @patch("almacen.reservas.cliente_admin")
    def test_obtener_reserva_devuelve_none_si_no_existe(
        self, cliente_admin
    ):
        cliente = Mock()

        (
            cliente.table.return_value.select.return_value
            .eq.return_value.limit.return_value.execute.return_value
        ) = _respuesta([])

        cliente_admin.return_value = cliente

        self.assertIsNone(reservas.obtener_reserva(999))

    @patch("almacen.reservas.cliente_admin")
    def test_listar_reservas_filtra_por_usuario_y_estado(
        self, cliente_admin
    ):
        cliente = Mock()
        tabla = cliente.table.return_value

        (
            tabla.select.return_value.eq.return_value.eq.return_value
            .order.return_value.execute.return_value
        ) = _respuesta([{"id": 1, "estado": "en_espera"}])

        cliente_admin.return_value = cliente

        resultado = reservas.listar_reservas(
            usuario_id="u1",
            estado="en_espera",
        )

        self.assertEqual(len(resultado), 1)
        tabla.select.return_value.eq.assert_called_once_with(
            "usuario_id", "u1"
        )
        (
            tabla.select.return_value.eq.return_value.eq
        ).assert_called_once_with("estado", "en_espera")

    @patch("almacen.reservas.cliente_admin")
    def test_listar_reservas_activas_filtra_estados(
        self, cliente_admin
    ):
        cliente = Mock()
        tabla = cliente.table.return_value

        (
            tabla.select.return_value.eq.return_value.in_.return_value
            .order.return_value.execute.return_value
        ) = _respuesta([{"id": 1, "estado": "lista"}])

        cliente_admin.return_value = cliente

        resultado = reservas.listar_reservas_activas("u1")

        self.assertEqual(len(resultado), 1)

        tabla.select.return_value.eq.assert_called_once_with(
            "usuario_id", "u1"
        )

        (
            tabla.select.return_value.eq.return_value.in_
        ).assert_called_once_with(
            "estado", ["en_espera", "lista"]
        )

    @patch("almacen.reservas.registrar_log")
    @patch("almacen.reservas.cliente_admin")
    def test_marcar_lista_actualiza_estado_y_audita(
        self, cliente_admin, log
    ):
        cliente = Mock()
        reserva = {"id": 1, "estado": "lista"}

        (
            cliente.table.return_value.update.return_value
            .eq.return_value.eq.return_value.select.return_value
            .execute.return_value
        ) = _respuesta([reserva])

        cliente_admin.return_value = cliente

        resultado = reservas.marcar_lista(1, "b1")

        self.assertEqual(resultado, reserva)

        datos = cliente.table.return_value.update.call_args.args[0]
        self.assertEqual(datos, {"estado": "lista"})

        log.assert_called_once_with(
            "b1",
            "reserva_lista",
            {"reserva_id": 1, "estado_nuevo": "lista"},
        )

    @patch("almacen.reservas.registrar_log")
    @patch("almacen.reservas.cliente_admin")
    def test_cancelar_reserva_permite_estados_activos(
        self, cliente_admin, log
    ):
        cliente = Mock()
        reserva = {"id": 1, "estado": "cancelada"}

        (
            cliente.table.return_value.update.return_value
            .eq.return_value.in_.return_value.select.return_value
            .execute.return_value
        ) = _respuesta([reserva])

        cliente_admin.return_value = cliente

        resultado = reservas.cancelar_reserva(1, "u1")

        self.assertEqual(resultado, reserva)

        (
            cliente.table.return_value.update.return_value
            .eq.return_value.in_
        ).assert_called_once_with(
            "estado", ["en_espera", "lista"]
        )

        log.assert_called_once_with(
            "u1",
            "reserva_cancelada",
            {"reserva_id": 1, "estado_nuevo": "cancelada"},
        )

    @patch("almacen.reservas.registrar_log")
    @patch("almacen.reservas.cliente_admin")
    def test_marcar_atendida_solo_cambia_estado(
        self, cliente_admin, log
    ):
        cliente = Mock()
        reserva = {"id": 1, "estado": "atendida"}

        (
            cliente.table.return_value.update.return_value
            .eq.return_value.eq.return_value.select.return_value
            .execute.return_value
        ) = _respuesta([reserva])

        cliente_admin.return_value = cliente

        resultado = reservas.marcar_atendida(1, "b1")

        self.assertEqual(resultado, reserva)

        datos = cliente.table.return_value.update.call_args.args[0]
        self.assertEqual(datos, {"estado": "atendida"})

        log.assert_called_once_with(
            "b1",
            "reserva_atendida",
            {"reserva_id": 1, "estado_nuevo": "atendida"},
        )

        cliente.rpc.assert_not_called()

    @patch("almacen.reservas.cliente_admin")
    def test_marcar_lista_rechaza_reserva_en_estado_incorrecto(
        self, cliente_admin
    ):
        cliente = Mock()

        (
            cliente.table.return_value.update.return_value
            .eq.return_value.eq.return_value.select.return_value
            .execute.return_value
        ) = _respuesta([])

        cliente_admin.return_value = cliente

        with self.assertRaises(reservas.ReservaNoDisponible):
            reservas.marcar_lista(1, "b1")

    @patch("almacen.reservas.cliente_admin")
    def test_fallo_de_supabase_se_convierte_en_error_base_datos(
        self, cliente_admin
    ):
        cliente = Mock()

        (
            cliente.table.return_value.select.return_value
            .eq.return_value.limit.return_value.execute.side_effect
        ) = RuntimeError("Fallo de conexión")

        cliente_admin.return_value = cliente

        with self.assertRaises(ErrorBaseDatos):
            reservas.obtener_reserva(1)


if __name__ == "__main__":
    unittest.main()
