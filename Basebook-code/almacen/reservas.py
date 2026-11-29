
"""Acceso a datos de reservas de libros."""

from datetime import date, datetime
from typing import Any

from almacen.conexion import cliente_admin
from almacen.usuarios import ErrorUsuarios, _proteger, registrar_log
from nucleo.tipos import (
    RESERVA_EN_ESPERA,
    RESERVA_LISTA,
    RESERVA_CANCELADA,
    RESERVA_ATENDIDA,
)


class ErrorReservas(ErrorUsuarios):
    """Error funcional relacionado con las reservas."""


class ReservaNoEncontrada(ErrorReservas):
    """La reserva no existe o no se puede modificar."""


class ReservaNoDisponible(ErrorReservas):
    """La reserva no se encuentra en el estado requerido."""


def _filas(respuesta: Any) -> list[dict[str, Any]]:
    """Convierte la respuesta de Supabase en una lista de registros."""
    datos = respuesta.data
    if datos is None:
        return []
    if isinstance(datos, dict):
        return [datos]
    return list(datos)


def _validar_fecha(valor: date, campo: str) -> None:
    """Comprueba que el valor sea una fecha válida."""
    if not isinstance(valor, date) or isinstance(valor, datetime):
        raise ErrorReservas(f"{campo} debe ser una fecha válida.")


@_proteger
def crear_reserva(
    usuario_id: str,
    isbn: str,
    fecha_reserva: date,
    fecha_limite_recogida: date,
    registrado_por: str | None = None,
) -> dict[str, Any]:
    """Registra una reserva nueva en estado de espera."""
    _validar_fecha(fecha_reserva, "La fecha de reserva")
    _validar_fecha(fecha_limite_recogida, "La fecha límite de recogida")

    if fecha_limite_recogida < fecha_reserva:
        raise ErrorReservas(
            "La fecha límite no puede ser anterior a la fecha de reserva."
        )

    datos = {
        "usuario_id": usuario_id,
        "isbn": isbn,
        "estado": RESERVA_EN_ESPERA,
        "fecha_reserva": fecha_reserva.isoformat(),
        "fecha_limite_recogida": fecha_limite_recogida.isoformat(),
    }

    respuesta = (
        cliente_admin()
        .table("reservas")
        .insert(datos)
        .select("*")
        .execute()
    )

    reservas = _filas(respuesta)
    if not reservas:
        raise ErrorReservas(
            "No se recibieron los datos de la reserva registrada."
        )

    reserva = reservas[0]

    registrar_log(
        registrado_por,
        "reserva_creada",
        {
            "reserva_id": reserva.get("id"),
            "usuario_id": usuario_id,
            "isbn": isbn,
        },
    )

    return reserva


@_proteger
def obtener_reserva(reserva_id: int) -> dict[str, Any] | None:
    """Obtiene una reserva por su identificador."""
    respuesta = (
        cliente_admin()
        .table("reservas")
        .select("*")
        .eq("id", reserva_id)
        .limit(1)
        .execute()
    )

    reservas = _filas(respuesta)
    return reservas[0] if reservas else None


@_proteger
def listar_reservas(
    usuario_id: str | None = None,
    estado: str | None = None,
) -> list[dict[str, Any]]:
    """Lista reservas con filtros opcionales por usuario y estado."""
    consulta = cliente_admin().table("reservas").select("*")

    if usuario_id is not None:
        consulta = consulta.eq("usuario_id", usuario_id)

    if estado is not None:
        consulta = consulta.eq("estado", estado)

    respuesta = consulta.order("fecha_reserva").execute()
    return _filas(respuesta)


@_proteger
def listar_reservas_activas(
    usuario_id: str,
) -> list[dict[str, Any]]:
    """Lista las reservas en espera o listas de un usuario."""
    respuesta = (
        cliente_admin()
        .table("reservas")
        .select("*")
        .eq("usuario_id", usuario_id)
        .in_("estado", [RESERVA_EN_ESPERA, RESERVA_LISTA])
        .order("fecha_reserva")
        .execute()
    )

    return _filas(respuesta)


def _cambiar_estado(
    reserva_id: int,
    estado_actual: str | list[str],
    estado_nuevo: str,
    actor_id: str | None,
    accion: str,
) -> dict[str, Any]:
    """Cambia el estado solo si la reserva conserva el estado esperado."""
    consulta = (
        cliente_admin()
        .table("reservas")
        .update({"estado": estado_nuevo})
        .eq("id", reserva_id)
    )

    if isinstance(estado_actual, list):
        consulta = consulta.in_("estado", estado_actual)
    else:
        consulta = consulta.eq("estado", estado_actual)

    respuesta = consulta.select("*").execute()
    reservas = _filas(respuesta)

    if not reservas:
        raise ReservaNoDisponible(
            "La reserva no existe o no se encuentra en el estado requerido."
        )

    reserva = reservas[0]

    registrar_log(
        actor_id,
        accion,
        {
            "reserva_id": reserva_id,
            "estado_nuevo": estado_nuevo,
        },
    )

    return reserva


@_proteger
def cancelar_reserva(
    reserva_id: int,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Cancela una reserva que esté en espera o lista."""
    return _cambiar_estado(
        reserva_id,
        [RESERVA_EN_ESPERA, RESERVA_LISTA],
        RESERVA_CANCELADA,
        actor_id,
        "reserva_cancelada",
    )


@_proteger
def marcar_lista(
    reserva_id: int,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Marca como lista una reserva que estaba en espera."""
    return _cambiar_estado(
        reserva_id,
        RESERVA_EN_ESPERA,
        RESERVA_LISTA,
        actor_id,
        "reserva_lista",
    )


@_proteger
def marcar_atendida(
    reserva_id: int,
    actor_id: str | None = None,
) -> dict[str, Any]:
    """Finaliza una reserva lista, sin crear el préstamo."""
    return _cambiar_estado(
        reserva_id,
        RESERVA_LISTA,
        RESERVA_ATENDIDA,
        actor_id,
        "reserva_atendida",
    )
