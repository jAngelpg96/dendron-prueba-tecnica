"""Dónde se guardan las fincas.

La API solo conoce la interfaz RepositorioFincas. Hay dos implementaciones:
en memoria (tests y desarrollo sin base de datos) y PostgreSQL (Docker Compose).
repositorio_desde_entorno() elige: PostgreSQL si hay DATABASE_URL; si no, memoria.

Una finca se guarda como el documento JSON que devuelve la API, sin el id; el
id lo asigna el repositorio.
"""

from __future__ import annotations

import copy
import logging
import os
import threading
import time
from typing import Any, Protocol

import psycopg
from psycopg.types.json import Json

log = logging.getLogger(__name__)

Finca = dict[str, Any]


class RepositorioFincas(Protocol):
    def guardar(self, finca: Finca) -> Finca:
        """Guarda la finca (sin id) y la devuelve con su id."""

    def listar(self) -> list[Finca]:
        """Resumen de todas las fincas, por id: [{"id", "nombre", "superficie_ha"}]."""

    def obtener(self, id_finca: int) -> Finca | None:
        """La finca completa, o None si no existe."""


class RepositorioMemoria:
    """Repositorio en memoria. Se pierde al parar el proceso."""

    def __init__(self) -> None:
        self._fincas: dict[int, Finca] = {}
        self._siguiente = 1
        self._cerrojo = threading.Lock()  # FastAPI atiende las peticiones en varios hilos

    def guardar(self, finca: Finca) -> Finca:
        with self._cerrojo:
            id_finca = self._siguiente
            self._siguiente += 1
            guardada = {"id": id_finca, **copy.deepcopy(finca)}
            self._fincas[id_finca] = guardada
        return copy.deepcopy(guardada)

    def listar(self) -> list[Finca]:
        with self._cerrojo:
            return [
                {"id": f["id"], "nombre": f["nombre"], "superficie_ha": f["superficie_ha"]}
                for _, f in sorted(self._fincas.items())
            ]

    def obtener(self, id_finca: int) -> Finca | None:
        with self._cerrojo:
            finca = self._fincas.get(id_finca)
            return copy.deepcopy(finca) if finca is not None else None


# --- PostgreSQL ---------------------------------------------------------------

# Una tabla. La finca entera va en una columna JSON (no JSONB, para conservar el
# orden de las claves tal como lo devuelve la API); nombre y superficie se
# repiten en columnas propias para listar sin leer el documento. No se usa
# PostGIS: el mapa solo necesita el GeoJSON y no se hacen consultas espaciales.
_CREAR_TABLA = """
CREATE TABLE IF NOT EXISTS fincas (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre       TEXT NOT NULL,
    superficie_ha DOUBLE PRECISION NOT NULL,
    datos        JSON NOT NULL,
    creada       TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

CONNECT_TIMEOUT_S = 5

_MAX_ID = 2**63 - 1  # BIGINT: un id mayor no puede existir (y Postgres daría error)


class RepositorioPostgres:
    """Repositorio en PostgreSQL. Abre una conexión por operación (suficiente
    para esta demo; con más carga se usaría un pool)."""

    def __init__(self, url: str, espera_s: float = 30.0) -> None:
        self._url = url
        self._crear_tabla(espera_s)

    def _conectar(self) -> psycopg.Connection:
        # connect_timeout: sin él, una conexión que no responde (p. ej. «localhost»
        # resuelto a ::1 en Windows con Docker escuchando solo en IPv4) espera sin límite.
        return psycopg.connect(self._url, connect_timeout=CONNECT_TIMEOUT_S)

    def _crear_tabla(self, espera_s: float) -> None:
        """Crea la tabla, esperando a que la base de datos acepte conexiones."""
        limite = time.monotonic() + espera_s
        while True:
            try:
                with self._conectar() as conexion:
                    conexion.execute(_CREAR_TABLA)
                return
            except psycopg.OperationalError:
                if time.monotonic() >= limite:
                    raise
                log.info("Esperando a que PostgreSQL acepte conexiones…")
                time.sleep(1)

    def guardar(self, finca: Finca) -> Finca:
        with self._conectar() as conexion:
            (id_finca,) = conexion.execute(
                "INSERT INTO fincas (nombre, superficie_ha, datos) VALUES (%s, %s, %s) RETURNING id",
                (finca["nombre"], finca["superficie_ha"], Json(finca)),
            ).fetchone()
        return {"id": id_finca, **copy.deepcopy(finca)}

    def listar(self) -> list[Finca]:
        with self._conectar() as conexion:
            filas = conexion.execute(
                "SELECT id, nombre, superficie_ha FROM fincas ORDER BY id"
            ).fetchall()
        return [{"id": i, "nombre": n, "superficie_ha": s} for i, n, s in filas]

    def obtener(self, id_finca: int) -> Finca | None:
        if not 1 <= id_finca <= _MAX_ID:
            return None
        with self._conectar() as conexion:
            fila = conexion.execute(
                "SELECT id, datos FROM fincas WHERE id = %s", (id_finca,)
            ).fetchone()
        if fila is None:
            return None
        return {"id": fila[0], **fila[1]}


def repositorio_desde_entorno() -> RepositorioFincas:
    """PostgreSQL si está DATABASE_URL; si no, memoria (y se avisa en el log)."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return RepositorioPostgres(url)
    log.warning("Sin DATABASE_URL: las fincas se guardan en memoria y se pierden al parar.")
    return RepositorioMemoria()
