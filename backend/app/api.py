"""API de fincas (contrato del enunciado, apartado 5, Parte B).

- POST /fincas  {"nombre", "geometria" (WKT), "crs"} → 201 con la finca, o 4xx
  con {"detail": "mensaje"} si la entrada no es válida.
- GET /fincas → 200 con [{"id", "nombre", "superficie_ha"}].
- GET /fincas/{id} → 200 con la finca, o 404.

Todo error 4xx devuelve {"detail": "texto"}: también los de validación de
FastAPI (que por defecto son un 422 con una lista) y los 404/405 de rutas. Los
mensajes son para alguien que no es informático.

Si el Catastro falla, la finca se guarda igualmente (201) con la capa
«catastro» en estado fallida y su motivo (analisis.py nunca lanza por eso).

Campos añadidos al contrato (se pueden añadir, nunca quitar ni renombrar):
crs, huso, transformacion, sin_cubrir_ha, geojson (finca en lon/lat), geojson
de cada parcela (la parte recortada, en lon/lat), y detalle (técnico) y origen
(si es fallida: "servicio" u "analisis") en la capa.
"""

from __future__ import annotations

import json
import logging
import os
from http import HTTPStatus

import shapely
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from shapely.geometry.base import BaseGeometry
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.analisis import analizar_catastro
from app.geo import FincaInvalida, RejillaNoDisponible, preparar_finca
from app.repositorio import Finca, RepositorioFincas, RepositorioMemoria

log = logging.getLogger(__name__)

MAX_NOMBRE = 200

MENSAJE_ERROR_INTERNO = (
    "Ha ocurrido un error inesperado en el servidor. Inténtelo de nuevo más tarde."
)


class FincaEntrada(BaseModel):
    # Opcionales a propósito: si faltan, el mensaje lo da la validación del
    # dominio («Falta el sistema de coordenadas…»), no un error genérico.
    nombre: str | None = None
    geometria: str | None = None
    crs: str | None = None


def _geojson(geometria: BaseGeometry) -> dict:
    return json.loads(shapely.to_geojson(geometria))


def construir_finca(entrada: FincaEntrada) -> Finca:
    """Valida, calcula superficie y cruza con el Catastro. Lanza FincaInvalida."""
    motivos: list[str] = []
    nombre = (entrada.nombre or "").strip()
    if not nombre:
        motivos.append("Falta el nombre de la finca.")
    elif len(nombre) > MAX_NOMBRE:
        motivos.append(f"El nombre es demasiado largo (máximo {MAX_NOMBRE} caracteres).")
    try:
        finca = preparar_finca(entrada.geometria, entrada.crs)
    except FincaInvalida as error:
        raise FincaInvalida(motivos + error.motivos) from None
    if motivos:
        raise FincaInvalida(motivos)

    capa, cruce = analizar_catastro(finca.geometria_etrs89)
    cruces = sorted(cruce.cruces, key=lambda c: c.m2_dentro, reverse=True) if cruce else []
    return {
        "nombre": nombre,
        "superficie_ha": round(finca.superficie_ha, 4),
        "parcelas": [
            {
                "refcat": c.refcat,
                "ha_dentro": round(c.ha_dentro, 4),
                "pct_finca": round(c.pct_finca, 2),
                "pct_parcela": round(c.pct_parcela, 2),
                "geojson": _geojson(c.geometria),
            }
            for c in cruces
        ],
        "capas": [
            {
                "capa": "catastro",
                "estado": capa.estado,
                "motivo": capa.motivo,
                "detalle": capa.detalle,
                "origen": capa.origen,
            }
        ],
        "crs": entrada.crs.strip(),
        "huso": finca.huso,
        "transformacion": finca.operacion,
        "sin_cubrir_ha": round(cruce.sin_cubrir_m2 / 10_000, 4) if cruce else None,
        "geojson": _geojson(finca.geometria_etrs89),
    }


# --- Mensajes de error -------------------------------------------------------

_FRASES_HTTP = {s.phrase for s in HTTPStatus}

_MENSAJES_HTTP = {
    404: "La dirección solicitada no existe.",
    405: "Esta operación no está permitida en esta dirección.",
}


def _mensaje_validacion(errores: list[dict]) -> str:
    """Traduce los errores de validación de FastAPI a un texto legible."""
    mensajes: list[str] = []
    for error in errores:
        tipo = error.get("type", "")
        loc = [str(p) for p in error.get("loc", ()) if p != "body"]
        campo = loc[0] if loc else None
        if tipo == "json_invalid":
            texto = "Los datos enviados no son un JSON válido."
        elif tipo == "missing" and campo is None:
            texto = "Faltan los datos de la finca: envíe nombre, geometria y crs."
        elif campo is None or tipo in ("model_attributes_type", "dict_type"):
            texto = (
                "Los datos de la finca deben enviarse como un objeto JSON con "
                "nombre, geometria y crs."
            )
        elif tipo == "string_type":
            texto = f"El campo «{campo}» debe ser un texto."
        else:
            texto = f"El campo «{campo}» no es correcto."
        if texto not in mensajes:
            mensajes.append(texto)
    return " ".join(mensajes) or "Los datos enviados no son correctos."


# Orígenes del frontend que pueden llamar a la API desde el navegador: el de
# desarrollo (Vite, 5173) y el de Docker Compose (8080). CORS_ORIGINS los
# sustituye por una lista separada por comas.
ORIGENES_POR_DEFECTO = (
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
)


def origenes_cors() -> list[str]:
    valor = os.environ.get("CORS_ORIGINS") or ORIGENES_POR_DEFECTO
    return [o.strip().rstrip("/") for o in valor.split(",") if o.strip()]


def _detalle(status: int, mensaje: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": mensaje})


# --- Aplicación --------------------------------------------------------------


def crear_app(repositorio: RepositorioFincas | None = None) -> FastAPI:
    repo: RepositorioFincas = repositorio if repositorio is not None else RepositorioMemoria()
    app = FastAPI(title="Fincas y Catastro")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origenes_cors(),
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def _validacion(_: Request, error: RequestValidationError) -> JSONResponse:
        return _detalle(422, _mensaje_validacion(error.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, error: StarletteHTTPException) -> JSONResponse:
        mensaje = error.detail if isinstance(error.detail, str) else None
        if mensaje is None or mensaje in _FRASES_HTTP:
            mensaje = _MENSAJES_HTTP.get(error.status_code, "La petición no es correcta.")
        return JSONResponse(
            status_code=error.status_code, content={"detail": mensaje}, headers=error.headers
        )

    @app.exception_handler(FincaInvalida)
    async def _finca_invalida(_: Request, error: FincaInvalida) -> JSONResponse:
        return _detalle(422, " ".join(error.motivos))

    @app.exception_handler(RejillaNoDisponible)
    async def _rejilla(_: Request, error: RejillaNoDisponible) -> JSONResponse:
        log.error("Rejilla no disponible: %s", error)
        return _detalle(
            500,
            "El servidor no puede transformar coordenadas desde ED50 ahora mismo. "
            "Avise al administrador.",
        )

    @app.exception_handler(Exception)
    async def _interno(_: Request, error: Exception) -> JSONResponse:
        log.exception("Error no controlado", exc_info=error)
        return _detalle(500, MENSAJE_ERROR_INTERNO)

    # Funciones síncronas: FastAPI las ejecuta en un hilo aparte, así que la
    # consulta al Catastro (hasta 30 s) no bloquea las demás peticiones.

    @app.post("/fincas", status_code=201)
    def crear_finca(entrada: FincaEntrada) -> Finca:
        return repo.guardar(construir_finca(entrada))

    @app.get("/fincas")
    def listar_fincas() -> list[Finca]:
        return repo.listar()

    @app.get("/fincas/{id_finca}")
    def obtener_finca(id_finca: str) -> Finca:
        # El id se recibe como texto: «/fincas/abc» es una finca que no existe
        # (404), no un error de formato (422).
        finca = repo.obtener(int(id_finca)) if id_finca.isdecimal() else None
        if finca is None:
            raise StarletteHTTPException(404, f"No existe ninguna finca con el id {id_finca}.")
        return finca

    return app


app = crear_app()
