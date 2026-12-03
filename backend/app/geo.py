"""Cálculo geográfico de las fincas: CRS, validación, superficies y cruce.

Reglas que sigue este módulo (ver docs/PLAN_FASE1.md):
- Sin CRS no se acepta la finca: nunca se supone uno.
- Una geometría no válida se rechaza explicando el motivo. Nunca se repara
  (nada de buffer(0) ni make_valid), porque repararla cambia la superficie.
- Los mensajes de error van dirigidos a personas que no son informáticas.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import shapely
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely.errors import GEOSException
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

TIPOS_POLIGONALES = ("Polygon", "MultiPolygon")

NOMBRES_TIPO = {
    "Point": "un punto",
    "MultiPoint": "varios puntos",
    "LineString": "una línea",
    "LinearRing": "una línea cerrada",
    "MultiLineString": "varias líneas",
    "GeometryCollection": "una colección de geometrías",
}

# Motivos de GEOS (explain_validity) traducidos a lenguaje llano.
MOTIVOS_INVALIDEZ = {
    "Self-intersection": "el límite se cruza consigo mismo",
    "Ring Self-intersection": "el límite se toca a sí mismo en un punto",
    "Too few points": "el contorno tiene menos de 3 vértices distintos",
    "Hole lies outside shell": "hay un hueco que queda fuera del contorno exterior",
    "Nested holes": "hay un hueco dentro de otro hueco",
    "Interior is disconnected": "los huecos dividen la finca en partes separadas",
    "Nested shells": "un polígono está dentro de otro",
    "Duplicate Rings": "hay contornos repetidos",
    "Invalid Coordinate": "hay coordenadas que no son números válidos",
    "Ring is not closed": "el contorno no se cierra",
}

_PATRON_VALIDEZ = re.compile(r"^(?P<motivo>.*?)\[(?P<x>\S+) (?P<y>\S+)\]$")


class FincaInvalida(ValueError):
    """La finca no se puede aceptar. `motivos` explica por qué, en lenguaje llano."""

    def __init__(self, motivos: list[str] | str):
        self.motivos = [motivos] if isinstance(motivos, str) else list(motivos)
        super().__init__("; ".join(self.motivos))


@dataclass(frozen=True)
class EntradaValidada:
    """Geometría y CRS que han pasado todas las comprobaciones de entrada."""

    geometria: BaseGeometry
    crs: CRS


def parse_crs(crs: str | None) -> CRS:
    """Interpreta el sistema de coordenadas indicado por el usuario.

    Si falta, se rechaza: nunca se supone uno. Solo se aceptan CRS de dos
    dimensiones, proyectados (metros) o geográficos (grados).
    """
    if crs is None or not str(crs).strip():
        raise FincaInvalida(
            "Falta el sistema de coordenadas. Indique en qué sistema están las "
            "coordenadas (por ejemplo, EPSG:23030 o EPSG:25830)."
        )
    texto = str(crs).strip()
    try:
        resultado = CRS.from_user_input(texto)
    except CRSError:
        raise FincaInvalida(
            f"El sistema de coordenadas «{texto}» es desconocido. Revise el código "
            "(por ejemplo, EPSG:23030 o EPSG:25830)."
        ) from None
    if len(resultado.axis_info) != 2 or not (resultado.is_projected or resultado.is_geographic):
        raise FincaInvalida(
            f"El sistema de coordenadas «{texto}» no sirve para un plano: debe ser "
            "un sistema de dos dimensiones, en metros o en grados."
        )
    return resultado


def parse_wkt(wkt: str | None) -> BaseGeometry:
    """Lee la geometría en formato WKT y comprueba que es un polígono no vacío.

    Si trae coordenada Z, se descarta: no cambia la superficie en planta y no
    es una reparación de la geometría (decisión D-07 del plan).
    """
    if wkt is None or not str(wkt).strip():
        raise FincaInvalida("Falta la geometría de la finca.")
    try:
        geometria = shapely.from_wkt(str(wkt))
    except GEOSException as error:
        raise FincaInvalida(_traducir_error_wkt(str(error))) from None
    if geometria.geom_type not in TIPOS_POLIGONALES:
        nombre = NOMBRES_TIPO.get(geometria.geom_type, "otro tipo de geometría")
        raise FincaInvalida(
            f"La geometría tiene que ser un polígono, pero se ha recibido {nombre}."
        )
    if geometria.is_empty:
        raise FincaInvalida("La geometría está vacía: no tiene ningún vértice.")
    if geometria.has_z:
        geometria = shapely.force_2d(geometria)
    return geometria


def validar_geometria(geometria: BaseGeometry) -> None:
    """Rechaza la geometría si no es válida, explicando el motivo. No la modifica."""
    if geometria.is_valid:
        return
    raise FincaInvalida(_traducir_invalidez(explain_validity(geometria)))


def validar_entrada(wkt: str | None, crs: str | None) -> EntradaValidada:
    """Comprueba CRS y geometría y reúne todos los motivos de rechazo (D-06)."""
    motivos: list[str] = []
    crs_validado: CRS | None = None
    geometria: BaseGeometry | None = None

    try:
        crs_validado = parse_crs(crs)
    except FincaInvalida as error:
        motivos.extend(error.motivos)

    try:
        geometria = parse_wkt(wkt)
        validar_geometria(geometria)
    except FincaInvalida as error:
        motivos.extend(error.motivos)

    if motivos:
        raise FincaInvalida(motivos)
    assert crs_validado is not None and geometria is not None
    return EntradaValidada(geometria=geometria, crs=crs_validado)


def _traducir_error_wkt(mensaje: str) -> str:
    if "closed linestring" in mensaje:
        return (
            "El contorno del polígono no se cierra: el último vértice tiene que "
            "ser igual que el primero."
        )
    return (
        "No se ha podido leer la geometría. Compruebe que está en formato WKT, "
        "por ejemplo: POLYGON ((x1 y1, x2 y2, x3 y3, x1 y1))."
    )


def _traducir_invalidez(explicacion: str) -> str:
    coincidencia = _PATRON_VALIDEZ.match(explicacion)
    motivo_geos = coincidencia["motivo"] if coincidencia else explicacion
    # GEOS añade a veces detalles al motivo («Too few points in geometry
    # component»), así que se compara por el principio del texto.
    motivo = next(
        (texto for clave, texto in MOTIVOS_INVALIDEZ.items() if motivo_geos.startswith(clave)),
        None,
    )
    if motivo is None:
        return f"La geometría no es válida (detalle técnico: {explicacion})."
    texto = f"La geometría no es válida: {motivo}"
    if coincidencia:
        texto += f" en el punto ({_num(coincidencia['x'])}, {_num(coincidencia['y'])})"
    return texto + ". Corrija el límite de la finca; no se repara automáticamente."


def _num(valor: str) -> str:
    return f"{float(valor):.6f}".rstrip("0").rstrip(".")
