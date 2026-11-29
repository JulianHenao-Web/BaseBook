""" Gestion del catalogo de libros BaseBook."""

import logging
from almacen import api_libros
from almacen.conexion import cliente_admin
from almacen.usuarios import registrar_log, ErrorBaseDatos
from postgrest.exceptions import APIError

logger = logging.getLogger(__name__)


class LibroYaRegistrado(Exception):
    """El libro ya existe en el catalogo."""


class LibroNoEncontrado(Exception):
    """El libro no existe en el catalogo."""


class EjemplaresInvalidos(Exception):
    """La cantidad de ejemplares no es valida."""


class SinEjemplaresDisponibles(Exception):
    """No hay ejemplares disponibles para prestar."""


def buscar_en_api(consulta: str, limite: int = 10):
    """Busca informacion bibliografica en Open Library."""
    return api_libros.buscar_libros(consulta, limite)


def _seleccionar_isbn(isbns):
    """Seleccionar un ISBN de 13 digitos."""
    for isbn in isbns:
        if len(isbn) == 13 and isbn.isdigit():
            return isbn
    return None


def a_datos_catalogo(libro: api_libros.LibroExterno) -> dict:
    """Transforma los datos externos al formato del catalogo."""
    return {
        "isbn": _seleccionar_isbn(libro.isbn),
        "titulo": libro.titulo,
        "autor": ", ".join(libro.autores) or None,
        "anio": libro.anio_primera_publicacion,
        "portada": libro.portada_url,
        "tema": None,
    }


def _validar_ejemplares(cantidad):
    """Comprueba que la cantidad de ejemplares sea valida."""

    if (
        not isinstance(cantidad, int)
        or isinstance(cantidad, bool)
        or cantidad < 0
    ):
        raise EjemplaresInvalidos(
            "La cantidad de ejemplares debe ser un entero no negativo")


def agregar_libro(datos, total_ejemplares, actor_id=None):
    """Registra un libro en el catalogo."""

    isbn = datos.get("isbn")

    if not isbn:
        raise ValueError("El libro debe tener un ISBN.")

    _validar_ejemplares(total_ejemplares)

    registro = {
        "isbn": isbn,
        "titulo": datos.get("titulo"),
        "autor": datos.get("autor"),
        "anio": datos.get("anio"),
        "portada": datos.get("portada"),
        "tema": datos.get("tema"),
        "total_ejemplares": total_ejemplares,
        "ejemplares_disponibles": total_ejemplares,
        "estado": "activo",
    }

    try:
        respuesta = (
            cliente_admin()
            .table("libros")
            .insert(registro)
            .execute()
        )

    except APIError as error:
        if error.code == "23505":
            raise LibroYaRegistrado(
                "El libro ya está registrado."
            ) from error

        logger.exception("Fallo tecnico al registrar el libro.")

        raise ErrorBaseDatos(
            "No se pudo registrar el libro."
        ) from error

    except Exception as error:
        logger.exception("Fallo tecnico al registrar el libro.")

        raise ErrorBaseDatos(
            "No se pudo registrar el libro."
        ) from error

    if not respuesta.data:
        raise ErrorBaseDatos(
            "No se recibieron los datos del libro registrado."
        )

    registrar_log(actor_id, "agregar_libro", {"isbn": isbn})

    return respuesta.data[0]


def obtener_libro(isbn):
    """Consulta un libro por su ISBN."""

    try:
        respuesta = (
            cliente_admin()
            .table("libros")
            .select("*")
            .eq("isbn", isbn)
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al consultar el libro.")
        raise ErrorBaseDatos(
            "No se pudo consultar el libro."
        )from error

    if not respuesta.data:
        return None

    return respuesta.data[0]


def buscar_en_catalogo(consulta, limite=10, desplazamiento=0, campo="titulo"):
    """Busca libros del catalogo por coincidencia parcial en el titulo."""

    if not isinstance(consulta, str) or not consulta.strip():
        return []

    if type(limite) is not int or not 1 <= limite <= 100:
        raise ValueError("El limite debe estar entre 1 y 100.")

    if type(desplazamiento) is not int or desplazamiento < 0:
        raise ValueError("El desplazamiento debe ser un entero no negativo.")

    if campo not in ("titulo", "autor"):
        raise ValueError("El campo de busqueda no es valido.")

    texto = "".join(
        c for c in consulta
        if c.isalnum() or c.isspace()
    ).strip()

    if not texto:
        return []

    try:
        respuesta = (
            cliente_admin()
            .table("libros")
            .select("*")
            .ilike(campo, f"%{texto}%")
            .order("titulo")
            .range(desplazamiento, desplazamiento + limite - 1)
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al consultar el catalogo.")
        raise ErrorBaseDatos(
            "No se puede consultar el catalogo."
        ) from error

    return respuesta.data or []


def actualizar_libro(isbn, datos, actor_id=None):
    """Actualiza la informacion de un libro del catalogo."""

    libro = obtener_libro(isbn)

    if libro is None:
        raise LibroNoEncontrado("El libro no existe.")

    campos_permitidos = (
        "titulo", "autor", "anio", "portada", "tema"
    )

    cambios = {
        campo: datos[campo]
        for campo in campos_permitidos
        if campo in datos
    }

    if "total_ejemplares" in datos:
        nuevo_total = datos["total_ejemplares"]

        _validar_ejemplares(nuevo_total)

        prestados = (
            libro["total_ejemplares"]
            - libro["ejemplares_disponibles"]
        )

        if nuevo_total < prestados:
            raise EjemplaresInvalidos(
                "El total no puede ser menor que los ejemplares prestados."
            )

        cambios["total_ejemplares"] = nuevo_total
        cambios["ejemplares_disponibles"] = nuevo_total - prestados

    if not cambios:
        return libro

    try:
        respuesta = (
            cliente_admin()
            .table("libros")
            .update(cambios)
            .eq("isbn", isbn)
            .eq("total_ejemplares", libro["total_ejemplares"])
            .eq("ejemplares_disponibles", libro["ejemplares_disponibles"])
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al actualizar el libro.")
        raise ErrorBaseDatos(
            "No se pudo actualizar el libro."
        )from error

    if not respuesta.data:
        raise ErrorBaseDatos(
            "El libro cambio durante la actualizacion. Intenta nuevamente."
        )

    registrar_log(actor_id, "actualizar_libro", {"isbn": isbn})

    return respuesta.data[0]


def cambiar_estado_libro(isbn, estado, actor_id=None):
    """cambia el estado de un libro del catalogo."""

    if estado not in ("activo", "inactivo"):
        raise ValueError("El estado del libro no es valido.")

    try:
        respuesta = (
            cliente_admin()
            .table("libros")
            .update({"estado": estado})
            .eq("isbn", isbn)
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al cambiar el estado.")
        raise ErrorBaseDatos(
            "No se pudo cambiar el estado del libro."
        )from error

    if not respuesta.data:
        raise LibroNoEncontrado("El libro no existe.")

    registrar_log(
        actor_id,
        "cambiar_estado_libro",
        {"isbn": isbn, "estado": estado}
    )
    return respuesta.data[0]


def descontar_ejemplar(isbn):
    """Descuenta un ejemplar disponible del catalogo."""

    try:
        respuesta = (
            cliente_admin()
            .rpc("descontar_ejemplar", {"p_isbn": isbn})
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al descontar el ejemplar.")
        raise ErrorBaseDatos(
            "No se pudo descontar  el ejemplar."
        )from error

    if not respuesta.data:
        libro = obtener_libro(isbn)

        if libro is None:
            raise LibroNoEncontrado("El libro no existe.")

        raise SinEjemplaresDisponibles(
            "No hay ejemplares disponibles para prestar."
        )

    return respuesta.data[0]


def devolver_ejemplar(isbn):
    """Devuelve un ejemplar al catálogo."""

    try:
        respuesta = (
            cliente_admin()
            .rpc("devolver_ejemplar", {"p_isbn": isbn})
            .execute()
        )

    except Exception as error:
        logger.exception("Fallo al devolver el ejemplar.")
        raise ErrorBaseDatos(
            "No se pudo devolver el ejemplar."
        ) from error

    if not respuesta.data:
        libro = obtener_libro(isbn)

        if libro is None:
            raise LibroNoEncontrado("El libro no existe.")

        raise EjemplaresInvalidos(
            "No hay ejemplares pendientes de devolución."
        )

    return respuesta.data[0]
