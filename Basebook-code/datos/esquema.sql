-- =========================================
-- DEPENDENCIA PREVIA: TABLA usuarios
-- =========================================
-- La tabla public.usuarios fue creada previamente en el proyecto Supabase
-- por el responsable del modulo de usuarios. No se vuelve a crear aqui.
-- Sus perfiles se generan mediante un trigger asociado a auth.users: cuando
-- una persona se registra en Supabase Auth, el trigger crea su perfil y usa
-- el mismo UUID de auth.users.id como usuarios.id (rol inicial: lector).
-- Las tablas parametros, prestamos, multas y reservas dependen de usuarios(id).
-- Por eso, public.usuarios debe existir antes de ejecutar este esquema.

-- =========================================
-- TABLA DE LIBROS
-- =========================================

create table libros (
  isbn text primary key,
  titulo text not null,
  autor text,
  anio int,
  portada text,
  tema text,
  total_ejemplares int not null default 1
    check (total_ejemplares >= 0),
  ejemplares_disponibles int not null default 1,
  estado text not null default 'activo'
    check (estado in ('activo', 'inactivo')),
  creado_en timestamptz not null default now(),
  constraint ejemplares_validos
    check (ejemplares_disponibles between 0 and total_ejemplares)
);

-- Funcion para descontar ejemplares
create function descontar_ejemplar(p_isbn text)
returns setof libros as $$
  update libros
  set ejemplares_disponibles = ejemplares_disponibles - 1
  where isbn = p_isbn and ejemplares_disponibles > 0
  returning *;
$$ language sql;

-- Funcion para devolver ejemplares
create function devolver_ejemplar(p_isbn text)
returns setof libros as $$
  update libros
  set ejemplares_disponibles = ejemplares_disponibles + 1
  where isbn = p_isbn
    and ejemplares_disponibles < total_ejemplares
  returning *;
$$ language sql;


-- =========================================
-- TABLA DE PARAMETROS
-- =========================================

create table parametros (
    clave text primary key,
    valor integer not null,
    actualizado_en timestamptz not null default now(),
    actualizado_por uuid references usuarios(id)
);

-- Valores iniciales de los parametros del sistema
insert into parametros (clave, valor)
values
    ('dias_prestamo', 7),
    ('valor_multa_dia', 1000)
on conflict (clave) do nothing;


-- =========================================
-- TABLA DE PRESTAMOS
-- =========================================

create table prestamos (
    id bigserial primary key,
    usuario_id uuid not null references usuarios(id),
    isbn text not null references libros(isbn),
    fecha_prestamo date not null default current_date,
    fecha_limite date not null,
    fecha_devolucion date,
    estado text not null default 'activo'
        check (estado in ('activo', 'devuelto')),
    registrado_por uuid references usuarios(id)
);


-- =========================================
-- TABLA DE MULTAS
-- =========================================

create table multas (
    id bigserial primary key,
    prestamo_id bigint not null unique references prestamos(id),
    usuario_id uuid not null references usuarios(id),
    dias_retraso integer not null check (dias_retraso > 0),
    valor_dia integer not null check (valor_dia >= 0),
    monto integer not null check (monto >= 0),
    estado text not null default 'pendiente'
        check (estado in ('pendiente', 'pagada')),
    fecha_generacion date not null default current_date,
    fecha_pago date
);

-- Indice para consultar multas por usuario y estado
create index idx_multas_usuario_estado
on multas (usuario_id, estado);


-- =========================================
-- TABLA DE RESERVAS
-- =========================================

create table reservas (
    id bigserial primary key,
    usuario_id uuid not null references usuarios(id),
    isbn text not null references libros(isbn),
    estado text not null default 'en_espera'
        check (
            estado in (
                'en_espera',
                'lista',
                'cancelada',
                'atendida'
            )
        ),
    fecha_reserva date not null default current_date,
    fecha_limite_recogida date not null,
    constraint fechas_reserva_validas
        check (fecha_limite_recogida >= fecha_reserva)
);

-- Indice para consultar reservas por usuario y estado
create index idx_reservas_usuario_estado
on reservas (usuario_id, estado);

-- Indice para consultar reservas por libro y estado
create index idx_reservas_isbn_estado
on reservas (isbn, estado);
