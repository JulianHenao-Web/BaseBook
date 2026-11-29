"""Aplicación web inicial de BaseBook."""

import hmac
import importlib
import logging
import os
import secrets
from datetime import date, datetime
from typing import Any

from nucleo.permisos import tiene_permiso
from nucleo.reglas_multa import evaluar_multa
from nucleo.reglas_prestamo import evaluar_prestamo, puede_devolverse

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

try:
    from dotenv import load_dotenv
except ModuleNotFoundError:
    pass
else:
    load_dotenv()


logger = logging.getLogger(__name__)
app = Flask(
    __name__,
    template_folder="interfaz/plantillas",
    static_folder="interfaz/estaticos",
    static_url_path="/static",
)
app.config.update(
    SECRET_KEY=os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.getenv("FLASK_COOKIE_SECURE") == "1",
)


class ServicioNoDisponible(Exception):
    """Un módulo opcional o una de sus dependencias no está instalado."""


class ErrorOperacion(Exception):
    """Error funcional que se puede mostrar en la interfaz."""

    def __init__(self, mensaje: str, codigo_http: int = 400) -> None:
        super().__init__(mensaje)
        self.codigo_http = codigo_http


def _cargar_servicio(nombre: str, simbolos: tuple[str, ...]) -> Any:
    try:
        modulo = importlib.import_module(nombre)
    except ModuleNotFoundError as error:
        logger.warning("No está disponible el módulo %s: %s", nombre, error)
        raise ServicioNoDisponible(
            "Este servicio no está disponible todavía. "
            "La interfaz puede seguir usándose."
        ) from error
    if any(not hasattr(modulo, simbolo) for simbolo in simbolos):
        logger.warning("El módulo %s todavía no implementa su servicio.", nombre)
        raise ServicioNoDisponible(
            "Este servicio no está implementado todavía. "
            "La interfaz puede seguir usándose."
        )
    return modulo


def _token_csrf() -> str:
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def exponer_token_csrf() -> dict[str, Any]:
    return {"csrf_token": _token_csrf}


@app.before_request
def proteger_formularios() -> None:
    if request.method != "POST":
        return

    token_enviado = request.form.get("csrf_token", "")
    token_sesion = session.get("_csrf_token", "")
    if not token_enviado or not token_sesion or not hmac.compare_digest(
        token_enviado, token_sesion
    ):
        abort(
            400,
            description="El formulario expiró. Recarga la página e inténtalo de nuevo.",
        )


def _buscar_libros(consulta: str) -> tuple[Any, ...]:
    api_libros = _cargar_servicio(
        "almacen.api_libros", ("ErrorBusquedaOpenLibrary", "buscar_libros")
    )
    try:
        return api_libros.buscar_libros(consulta, limite=8)
    except api_libros.ErrorBusquedaOpenLibrary as error:
        raise ErrorOperacion(str(error), 503) from error


def _operar_usuarios(
    operacion: str, *, error_http: int, **datos: Any
) -> Any:
    usuarios = _cargar_servicio(
        "almacen.usuarios",
        ("ErrorBaseDatos", "ErrorUsuarios", operacion),
    )
    try:
        return getattr(usuarios, operacion)(**datos)
    except usuarios.ErrorBaseDatos as error:
        raise ErrorOperacion(str(error), 503) from error
    except usuarios.ErrorUsuarios as error:
        raise ErrorOperacion(str(error), error_http) from error


@app.get("/")
def inicio():
    consulta = request.args.get("q", "").strip()
    libros = ()

    if consulta:
        try:
            libros = _buscar_libros(consulta)
        except ServicioNoDisponible as error:
            flash(str(error), "error")
        except ErrorOperacion as error:
            flash(str(error), "error")
        except ValueError as error:
            flash(str(error), "error")

    return render_template("index.html", consulta=consulta, libros=libros)


@app.post("/catalogo/agregar")
def agregar_libro_web():
    """Registra en el catálogo local un libro encontrado en Open Library."""
    usuario = session.get("usuario")

    if not usuario:
        return redirect(url_for("login"))

    rol = usuario.get("rol", "")

    if not tiene_permiso(rol, "catalogo.gestionar"):
        flash("No tienes permiso para agregar libros al catálogo.", "error")
        return redirect(url_for("inicio"))

    consulta = request.form.get("consulta", "").strip()
    isbn = request.form.get("isbn", "").strip()
    titulo = request.form.get("titulo", "").strip()
    autor = request.form.get("autor", "").strip() or None
    portada = request.form.get("portada", "").strip() or None
    anio_texto = request.form.get("anio", "").strip()

    try:
        total_ejemplares = int(request.form.get("total_ejemplares", ""))
    except ValueError:
        flash("La cantidad de ejemplares debe ser un número entero.", "error")
        return redirect(url_for("inicio", q=consulta))

    if not isbn.isdigit() or len(isbn) != 13:
        flash("El libro necesita un ISBN válido de 13 dígitos.", "error")
        return redirect(url_for("inicio", q=consulta))

    if not titulo:
        flash("El libro debe tener un título.", "error")
        return redirect(url_for("inicio", q=consulta))

    if total_ejemplares < 1:
        flash("Debes registrar al menos un ejemplar.", "error")
        return redirect(url_for("inicio", q=consulta))

    try:
        anio = int(anio_texto) if anio_texto else None
    except ValueError:
        flash("El año de publicación no es válido.", "error")
        return redirect(url_for("inicio", q=consulta))

    try:
        servicio_libros = _cargar_servicio(
            "almacen.libros",
            (
                "agregar_libro",
                "LibroYaRegistrado",
                "EjemplaresInvalidos",
                "ErrorBaseDatos",
            ),
        )
    except ServicioNoDisponible as error:
        flash(str(error), "error")
        return redirect(url_for("inicio", q=consulta))

    datos = {
        "isbn": isbn,
        "titulo": titulo,
        "autor": autor,
        "anio": anio,
        "portada": portada,
        "tema": None,
    }

    try:
        servicio_libros.agregar_libro(
            datos,
            total_ejemplares,
            actor_id=usuario["id"],
        )
    except servicio_libros.LibroYaRegistrado:
        flash("Este libro ya está registrado en el catálogo.", "error")
        return redirect(url_for("inicio", q=consulta))
    except servicio_libros.EjemplaresInvalidos as error:
        flash(str(error), "error")
        return redirect(url_for("inicio", q=consulta))
    except servicio_libros.ErrorBaseDatos as error:
        flash(str(error), "error")
        return redirect(url_for("inicio", q=consulta))
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("inicio", q=consulta))

    flash("Libro agregado correctamente al catálogo.", "success")
    return redirect(url_for("inicio", q=consulta))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    correo = request.form.get("correo", "").strip()
    contrasena = request.form.get("contrasena", "")
    if not correo or not contrasena:
        flash("Ingresa tu correo y contraseña.", "error")
        return render_template("login.html"), 400

    try:
        usuario = _operar_usuarios(
            "iniciar_sesion",
            error_http=401,
            correo=correo,
            contrasena=contrasena,
        )
    except (ServicioNoDisponible, ErrorOperacion) as error:
        flash(str(error), "error")
        codigo_http = (
            error.codigo_http if isinstance(error, ErrorOperacion) else 503
        )
        return render_template("login.html"), codigo_http

    session.clear()
    session["usuario"] = {
        "id": usuario.get("id"),
        "nombre": usuario.get("nombre") or "",
        "apellido": usuario.get("apellido") or "",
        "rol": usuario.get("rol") or "lector",
    }
    flash("Sesión iniciada correctamente.", "success")
    return redirect(url_for("inicio"))


@app.route("/registro", methods=["GET", "POST"])
def registro():
    if request.method == "GET":
        return render_template("registro.html")

    nombre = request.form.get("nombre", "").strip()
    apellido = request.form.get("apellido", "").strip()
    correo = request.form.get("correo", "").strip()
    documento = request.form.get("documento", "").strip()
    telefono = request.form.get("telefono", "").strip()
    contrasena = request.form.get("contrasena", "")
    confirmar_contrasena = request.form.get("confirmar_contrasena", "")

    if not nombre or not correo or not contrasena:
        flash("Nombre, correo y contraseña son obligatorios.", "error")
        return render_template("registro.html"), 400
    if len(contrasena) < 8:
        flash("La contraseña debe tener al menos 8 caracteres.", "error")
        return render_template("registro.html"), 400
    if contrasena != confirmar_contrasena:
        flash("Las contraseñas no coinciden.", "error")
        return render_template("registro.html"), 400

    try:
        _operar_usuarios(
            "registrar_usuario",
            error_http=400,
            correo=correo,
            contrasena=contrasena,
            nombre=nombre,
            apellido=apellido or None,
            documento=documento or None,
            telefono=telefono or None,
        )
    except (ServicioNoDisponible, ErrorOperacion) as error:
        flash(str(error), "error")
        codigo_http = (
            error.codigo_http if isinstance(error, ErrorOperacion) else 503
        )
        return render_template("registro.html"), codigo_http

    flash("Registro completado. Ya puedes iniciar sesión.", "success")
    return redirect(url_for("login"))


def _operar_servicio(
    modulo_nombre: str,
    operacion: str,
    *,
    error_http: int = 400,
    **datos: Any,
) -> Any:
    """Ejecuta una operación de almacen y normaliza sus errores."""
    usuarios = _cargar_servicio(
        "almacen.usuarios", ("ErrorBaseDatos", "ErrorUsuarios")
    )
    modulo = _cargar_servicio(modulo_nombre, (operacion,))
    try:
        return getattr(modulo, operacion)(**datos)
    except usuarios.ErrorBaseDatos as error:
        raise ErrorOperacion(str(error), 503) from error
    except usuarios.ErrorUsuarios as error:
        raise ErrorOperacion(str(error), error_http) from error


def _fecha_desde_bd(valor: Any) -> date:
    """Convierte una fecha ISO procedente de Supabase a date."""
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    if not isinstance(valor, str) or not valor:
        raise ValueError("El registro no contiene una fecha válida.")
    return date.fromisoformat(valor[:10])


def _enriquecer_prestamos(
    filas: list[dict[str, Any]], incluir_lector: bool
) -> list[dict[str, Any]]:
    """Añade título, nombre del lector y vencimiento para la plantilla."""
    libros_cache: dict[str, dict[str, Any] | None] = {}
    usuarios_cache: dict[str, dict[str, Any] | None] = {}
    resultado = []
    hoy = date.today()

    for fila in filas:
        prestamo = dict(fila)
        isbn = prestamo.get("isbn")
        if isbn not in libros_cache:
            libros_cache[isbn] = _operar_servicio(
                "almacen.libros", "obtener_libro", isbn=isbn
            )
        libro = libros_cache[isbn]
        prestamo["titulo_libro"] = (
            libro.get("titulo") if libro else "Libro no encontrado en catálogo"
        )

        if incluir_lector:
            usuario_id = prestamo.get("usuario_id")
            if usuario_id not in usuarios_cache:
                usuarios_cache[usuario_id] = _operar_servicio(
                    "almacen.usuarios",
                    "obtener_usuario_por_id",
                    usuario_id=usuario_id,
                )
            lector = usuarios_cache[usuario_id]
            prestamo["nombre_lector"] = (
                f"{lector.get('nombre', '')} {lector.get('apellido') or ''}".strip()
                if lector else "Lector no encontrado"
            )

        try:
            fecha_limite = _fecha_desde_bd(prestamo.get("fecha_limite"))
            prestamo["vencido"] = (
                prestamo.get("estado") == "activo" and hoy > fecha_limite
            )
        except ValueError:
            prestamo["vencido"] = False
        resultado.append(prestamo)

    return resultado


def _enriquecer_multas(
    filas: list[dict[str, Any]], incluir_lector: bool
) -> list[dict[str, Any]]:
    """Añade el nombre del lector a las multas del panel bibliotecario."""
    if not incluir_lector:
        return filas

    usuarios_cache: dict[str, dict[str, Any] | None] = {}
    resultado = []
    for fila in filas:
        multa = dict(fila)
        usuario_id = multa.get("usuario_id")
        if usuario_id not in usuarios_cache:
            usuarios_cache[usuario_id] = _operar_servicio(
                "almacen.usuarios",
                "obtener_usuario_por_id",
                usuario_id=usuario_id,
            )
        lector = usuarios_cache[usuario_id]
        multa["nombre_lector"] = (
            f"{lector.get('nombre', '')} {lector.get('apellido') or ''}".strip()
            if lector else "Lector no encontrado"
        )
        resultado.append(multa)
    return resultado


@app.get("/prestamos")
def prestamos_web():
    """Muestra los préstamos propios o todos los préstamos al bibliotecario."""
    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("login"))

    rol = usuario.get("rol")
    es_bibliotecario = rol == "bibliotecario" and tiene_permiso(
        rol, "prestamo.registrar"
    )
    es_lector = rol == "lector"
    if not (es_bibliotecario or es_lector):
        flash("No tienes permiso para consultar los préstamos.", "error")
        return redirect(url_for("inicio"))

    try:
        if es_bibliotecario:
            filas = _operar_servicio(
                "almacen.prestamos", "listar_prestamos"
            )
            lectores = _operar_servicio(
                "almacen.usuarios",
                "listar_usuarios",
                rol="lector",
                activo=True,
                limite=100,
                desplazamiento=0,
            )
        else:
            filas = _operar_servicio(
                "almacen.prestamos",
                "listar_prestamos",
                usuario_id=usuario["id"],
            )
            lectores = []
        filas = _enriquecer_prestamos(filas, es_bibliotecario)
    except (ServicioNoDisponible, ErrorOperacion) as error:
        flash(str(error), "error")
        return redirect(url_for("inicio"))

    return render_template(
        "prestamos.html",
        prestamos=filas,
        lectores=lectores,
        es_lector=es_lector,
        es_bibliotecario=es_bibliotecario,
    )


@app.post("/prestamos/nuevo")
def nuevo_prestamo():
    """Valida y registra un préstamo solicitado por el bibliotecario."""
    usuario_sesion = session.get("usuario")
    if not usuario_sesion:
        return redirect(url_for("login"))
    if not tiene_permiso(usuario_sesion.get("rol", ""), "prestamo.registrar"):
        flash("No tienes permiso para registrar préstamos.", "error")
        return redirect(url_for("inicio"))

    lector_id = request.form.get("usuario_id", "").strip()
    isbn = request.form.get("isbn", "").strip()
    if not lector_id or not isbn:
        flash("Selecciona un lector e ingresa el ISBN del libro.", "error")
        return redirect(url_for("prestamos_web"))

    try:
        lector = _operar_servicio(
            "almacen.usuarios",
            "obtener_usuario_por_id",
            usuario_id=lector_id,
            error_http=404,
        )
        libro = _operar_servicio(
            "almacen.libros", "obtener_libro", isbn=isbn, error_http=404
        )
        if lector is None or lector.get("rol") != "lector":
            flash("El usuario seleccionado no es un lector válido.", "error")
            return redirect(url_for("prestamos_web"))
        if libro is None:
            flash("El libro no está registrado en el catálogo local.", "error")
            return redirect(url_for("prestamos_web"))

        pendientes = _operar_servicio(
            "almacen.multas",
            "tiene_multas_pendientes",
            usuario_id=lector_id,
        )
        activos = _operar_servicio(
            "almacen.prestamos",
            "listar_prestamos_activos",
            usuario_id=lector_id,
        )
        dias = _operar_servicio(
            "almacen.parametros",
            "obtener_parametro",
            clave="dias_prestamo",
        )

        evaluacion = evaluar_prestamo(
            lector,
            libro,
            pendientes,
            activos,
            dias,
            hoy=date.today(),
        )
        if not evaluacion.permitido:
            flash(evaluacion.motivo or "No se puede registrar el préstamo.", "error")
            return redirect(url_for("prestamos_web"))

        datos = evaluacion.datos
        _operar_servicio(
            "almacen.prestamos",
            "crear_prestamo",
            usuario_id=lector_id,
            isbn=isbn,
            fecha_prestamo=datos["fecha_prestamo"],
            fecha_limite=datos["fecha_limite"],
            registrado_por=usuario_sesion["id"],
        )
    except (ServicioNoDisponible, ErrorOperacion, ValueError) as error:
        flash(str(error), "error")
        return redirect(url_for("prestamos_web"))

    flash("Préstamo registrado correctamente.", "success")
    return redirect(url_for("prestamos_web"))


@app.post("/prestamos/<int:prestamo_id>/devolver")
def devolver_prestamo(prestamo_id: int):
    """Registra la devolución y genera una multa si existe retraso."""
    usuario_sesion = session.get("usuario")
    if not usuario_sesion:
        return redirect(url_for("login"))
    if not tiene_permiso(usuario_sesion.get("rol", ""), "devolucion.registrar"):
        flash("No tienes permiso para registrar devoluciones.", "error")
        return redirect(url_for("inicio"))

    try:
        prestamo = _operar_servicio(
            "almacen.prestamos",
            "obtener_prestamo",
            id=prestamo_id,
            error_http=404,
        )
        if prestamo is None:
            flash("No se encontró el préstamo.", "error")
            return redirect(url_for("prestamos_web"))

        validacion = puede_devolverse(prestamo)
        if not validacion.permitido:
            flash(validacion.motivo or "El préstamo no se puede devolver.", "error")
            return redirect(url_for("prestamos_web"))

        fecha_limite = _fecha_desde_bd(prestamo.get("fecha_limite"))
        hoy = date.today()
        dias_retraso = max(0, (hoy - fecha_limite).days)
        evaluacion_multa = None
        if dias_retraso > 0:
            valor_dia = _operar_servicio(
                "almacen.parametros",
                "obtener_parametro",
                clave="valor_multa_dia",
            )
            evaluacion_multa = evaluar_multa(fecha_limite, hoy, valor_dia)
            if not evaluacion_multa.permitido:
                flash(evaluacion_multa.motivo or "No se pudo calcular la multa.", "error")
                return redirect(url_for("prestamos_web"))

        _operar_servicio(
            "almacen.prestamos",
            "marcar_devuelto",
            prestamo_id=prestamo_id,
            fecha_devolucion=hoy,
            actor_id=usuario_sesion["id"],
        )

        if evaluacion_multa and evaluacion_multa.datos["dias_retraso"] > 0:
            try:
                _operar_servicio(
                    "almacen.multas",
                    "crear_multa",
                    prestamo_id=prestamo_id,
                    usuario_id=prestamo["usuario_id"],
                    dias_retraso=evaluacion_multa.datos["dias_retraso"],
                    valor_dia=evaluacion_multa.datos["valor_dia"],
                    monto=evaluacion_multa.datos["monto"],
                    actor_id=usuario_sesion["id"],
                )
            except (ServicioNoDisponible, ErrorOperacion) as error:
                flash(
                    "El libro se devolvió, pero no se pudo guardar la multa: "
                    f"{error}. Revisa el préstamo para registrar la multa pendiente.",
                    "error",
                )
                return redirect(url_for("prestamos_web"))
            flash(
                "Devolución registrada. Se generó una multa de "
                f"${evaluacion_multa.datos['monto']:,}.".replace(",", "."),
                "success",
            )
        else:
            flash("Devolución registrada correctamente. No se generó multa.", "success")
    except (ServicioNoDisponible, ErrorOperacion, ValueError) as error:
        flash(str(error), "error")

    return redirect(url_for("prestamos_web"))


@app.get("/multas")
def multas_web():
    """Muestra las multas propias del lector o todas al bibliotecario."""
    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("login"))

    rol = usuario.get("rol")
    es_lector = rol == "lector" and tiene_permiso(rol, "multa.consultar_propias")
    es_bibliotecario = rol == "bibliotecario" and tiene_permiso(
        rol, "multa.administrar"
    )
    if not (es_lector or es_bibliotecario):
        flash("No tienes permiso para consultar las multas.", "error")
        return redirect(url_for("inicio"))

    try:
        if es_lector:
            filas = _operar_servicio(
                "almacen.multas",
                "listar_multas",
                usuario_id=usuario["id"],
            )
        else:
            filas = _operar_servicio("almacen.multas", "listar_multas")
            filas = _enriquecer_multas(filas, incluir_lector=True)
    except (ServicioNoDisponible, ErrorOperacion) as error:
        flash(str(error), "error")
        return redirect(url_for("inicio"))

    total_pendiente = sum(
        multa.get("monto", 0)
        for multa in filas
        if multa.get("estado") == "pendiente"
    )
    return render_template(
        "multas.html",
        multas=filas,
        total_pendiente=total_pendiente,
        es_lector=es_lector,
        es_bibliotecario=es_bibliotecario,
    )


@app.post("/multas/<int:multa_id>/pagar")
def pagar_multa(multa_id: int):
    """Registra manualmente el pago de una multa por parte del bibliotecario."""
    usuario = session.get("usuario")
    if not usuario:
        return redirect(url_for("login"))
    if not tiene_permiso(usuario.get("rol", ""), "multa.administrar"):
        flash("No tienes permiso para registrar pagos de multas.", "error")
        return redirect(url_for("inicio"))

    try:
        _operar_servicio(
            "almacen.multas",
            "marcar_pagada",
            multa_id=multa_id,
            actor_id=usuario["id"],
            fecha_pago=date.today(),
        )
    except (ServicioNoDisponible, ErrorOperacion) as error:
        flash(str(error), "error")
        return redirect(url_for("multas_web"))

    flash("Pago de multa registrado correctamente.", "success")
    return redirect(url_for("multas_web"))


@app.post("/logout")
def logout():
    session.clear()
    flash("Has cerrado sesión.", "success")
    return redirect(url_for("inicio"))


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=os.getenv("FLASK_DEBUG") == "1",
    )