"""Dónde se guardan las fincas.

La API solo conoce la interfaz RepositorioFincas. Hay dos implementaciones:
en memoria (tests y desarrollo sin base de datos) y PostgreSQL (Docker Compose).

Una finca se guarda como el documento JSON que devuelve la API, sin el id; el
id lo asigna el repositorio.
"""

from __future__ import annotations

import copy
import threading
from typing import Any, Protocol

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
