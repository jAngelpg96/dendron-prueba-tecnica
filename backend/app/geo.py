"""Cálculo geográfico de las fincas: CRS, validación, superficies y cruce.

Reglas que sigue este módulo (ver docs/PLAN_FASE1.md):
- Sin CRS no se acepta la finca: nunca se supone uno.
- Una geometría no válida se rechaza explicando el motivo. Nunca se repara
  (nada de buffer(0) ni make_valid), porque repararla cambia la superficie.
- Los mensajes de error van dirigidos a personas que no son informáticas.
"""

from __future__ import annotations

import math
import re
import warnings
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pyproj
import shapely
from pyproj import CRS, Transformer
from pyproj.aoi import AreaOfInterest
from pyproj.exceptions import CRSError
from pyproj.transformer import TransformerGroup
from shapely.errors import GEOSException
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

# Rejilla oficial ED50 → ETRS89 del IGN, versionada en el repositorio (ver
# app/proj_data/README.md). Se añade a las rutas de datos de PROJ al importar.
DIR_REJILLAS = Path(__file__).resolve().parent / "proj_data"
REJILLA_IGN = "es_ign_SPED2ETV2.tif"
pyproj.datadir.append_data_dir(str(DIR_REJILLAS))

ETRS89 = CRS.from_epsg(4258)

# Margen del área de interés: 0,005° (~550 m) cubre el error de la
# transformación aproximada con la que se calcula (Ballpark, ~170 m).
MARGEN_AOI_GRADOS = 0.005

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


class RejillaNoDisponible(RuntimeError):
    """Falta la rejilla del IGN: es un fallo de instalación, no de la finca."""


@dataclass(frozen=True)
class GeometriaEtrs89:
    """Geometría en ETRS89 geográficas (EPSG:4258), con orden (lon, lat)."""

    geometria: BaseGeometry
    operacion: str
    precision_m: float | None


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


def area_de_interes(geometria: BaseGeometry, crs: CRS) -> AreaOfInterest:
    """Rectángulo en lon/lat que ocupa la finca, para que PROJ elija la operación.

    Pasos: (1) rectángulo de la finca en su CRS de origen (p. ej. ED50 UTM, en
    metros); (2) se pasa a lon/lat con la transformación por defecto de pyproj,
    densificando los bordes (transform_bounds), que puede ser aproximada, con
    hasta ~170 m de error si cae en la «Ballpark»; (3) se amplía con un margen
    de MARGEN_AOI_GRADOS (~550 m) para absorber ese error. Solo sirve para
    elegir la operación; nunca se usa para el resultado. Ampliar la zona hace
    el criterio de cobertura más estricto, nunca más permisivo.
    """
    aproximada = Transformer.from_crs(crs, ETRS89, always_xy=True)
    oeste, sur, este, norte = aproximada.transform_bounds(*geometria.bounds)
    oeste, sur = oeste - MARGEN_AOI_GRADOS, sur - MARGEN_AOI_GRADOS
    este, norte = este + MARGEN_AOI_GRADOS, norte + MARGEN_AOI_GRADOS
    if not (
        all(math.isfinite(v) for v in (oeste, sur, este, norte))
        and -180 <= oeste <= este <= 180
        and -90 <= sur <= norte <= 90
    ):
        raise FincaInvalida(_mensaje_coordenadas_sin_sentido(crs))
    return AreaOfInterest(oeste, sur, este, norte)


def transformador_a_etrs89(crs: CRS, aoi: AreaOfInterest) -> Transformer:
    """Elige la operación más precisa hacia ETRS89 (EPSG:4258), con orden (lon, lat).

    - Nunca usa la «Ballpark» (desplazamiento aproximado, >100 m de error).
    - Si alguna operación necesita la rejilla del IGN y no está, lanza
      RejillaNoDisponible en vez de usar otra peor sin avisar.
    - La operación se elige con un criterio explícito (ver _elegir_operacion),
      no por ser la primera de la lista de PROJ.
    - Se usa una operación concreta (no la múltiple de Transformer.from_crs),
      para saber exactamente cuál se ha aplicado.
    """
    if aoi is None:
        raise ValueError("Hace falta el área de interés de la finca para elegir la operación.")
    # Se redondea la zona hacia fuera para aprovechar la caché.
    return _transformador(
        crs.to_wkt(),
        math.floor(aoi.west_lon_degree * 100) / 100,
        math.floor(aoi.south_lat_degree * 100) / 100,
        math.ceil(aoi.east_lon_degree * 100) / 100,
        math.ceil(aoi.north_lat_degree * 100) / 100,
    )


@lru_cache(maxsize=256)
def _transformador(crs_wkt: str, oeste: float, sur: float, este: float, norte: float) -> Transformer:
    crs = CRS.from_wkt(crs_wkt)
    with warnings.catch_warnings():
        # pyproj avisa si falta una rejilla mejor; lo tratamos nosotros debajo.
        warnings.simplefilter("ignore", UserWarning)
        grupo = TransformerGroup(
            crs,
            ETRS89,
            always_xy=True,
            area_of_interest=AreaOfInterest(oeste, sur, este, norte),
            allow_ballpark=False,
        )
    falta_rejilla_ign = any(
        rejilla.short_name == REJILLA_IGN and not rejilla.available
        for operacion in grupo.unavailable_operations
        for rejilla in operacion.grids
    )
    if falta_rejilla_ign:
        raise RejillaNoDisponible(
            f"No se encuentra la rejilla oficial del IGN ({REJILLA_IGN}) en {DIR_REJILLAS}. "
            "Sin ella la transformación desde ED50 sería menos precisa."
        )
    elegida = _elegir_operacion(
        grupo.transformers,
        (oeste, sur, este, norte),
        cambia_datum=crs.geodetic_crs.datum != ETRS89.datum,
    )
    if elegida is None:
        raise FincaInvalida(
            f"No hay una transformación precisa desde «{crs.name}» a ETRS89 para la zona "
            "de la finca. Compruebe que el sistema de coordenadas es el correcto."
        )
    return elegida


def _elegir_operacion(
    transformadores: list[Transformer],
    zona: tuple[float, float, float, float],
    *,
    cambia_datum: bool,
) -> Transformer | None:
    """Elige la operación con un criterio explícito, sin depender del orden de PROJ.

    Con cambio de datum (p. ej. ED50 → ETRS89):
      1. Se descartan la «Ballpark» y las de precisión desconocida.
      2. Solo valen las operaciones cuyo ámbito (rectángulo lon/lat de EPSG)
         cubre por completo la zona de la finca.
      3. Gana la de mejor precisión; si empatan, la que usa la rejilla del IGN;
         si siguen empatadas, la de ámbito más pequeño (la más específica).
    Sin cambio de datum (p. ej. ETRS89 / UTM 30 → ETRS89) es una conversión
    matemática exacta en cualquier zona: el «ámbito» es solo el del huso
    recomendado y no se exige que cubra la finca.
    """
    candidatas = [t for t in transformadores if "Ballpark" not in t.description]
    if not cambia_datum:
        return min(candidatas, key=lambda t: max(t.accuracy, 0.0), default=None)

    oeste, sur, este, norte = zona
    cubren = [
        t
        for t in candidatas
        if t.accuracy >= 0
        and t.area_of_use is not None
        and t.area_of_use.west <= oeste
        and t.area_of_use.south <= sur
        and t.area_of_use.east >= este
        and t.area_of_use.north >= norte
    ]

    def criterio(t: Transformer) -> tuple[float, bool, float]:
        a = t.area_of_use
        return (t.accuracy, REJILLA_IGN not in t.definition, (a.east - a.west) * (a.north - a.south))

    return min(cubren, key=criterio, default=None)


def a_etrs89(geometria: BaseGeometry, crs: CRS) -> GeometriaEtrs89:
    """Pasa la geometría a ETRS89 geográficas (lon, lat) y dice qué operación ha usado."""
    transformador = transformador_a_etrs89(crs, area_de_interes(geometria, crs))
    resultado = shapely.transform(
        geometria, lambda x, y: transformador.transform(x, y), interleaved=False
    )
    if not np.isfinite(shapely.get_coordinates(resultado)).all():
        if REJILLA_IGN in transformador.definition:
            # La rejilla está (si no, se habría lanzado RejillaNoDisponible), pero
            # no tiene datos en este punto aunque el ámbito EPSG diga que sí
            # (p. ej. Melilla). Es un problema de cobertura, no de la finca.
            raise FincaInvalida(
                "La finca está fuera de la zona que cubre la transformación oficial "
                "ED50→ETRS89 del IGN, así que no se puede pasar a ETRS89 con precisión. "
                "Envíe las coordenadas en ETRS89 (por ejemplo, EPSG:25830)."
            )
        raise FincaInvalida(_mensaje_coordenadas_sin_sentido(crs))
    # Se vuelve a validar tras transformar (Q-03): no debería cambiar, pero se comprueba.
    validar_geometria(resultado)
    precision = transformador.accuracy
    return GeometriaEtrs89(
        geometria=resultado,
        operacion=transformador.description,
        precision_m=precision if precision >= 0 else None,
    )


def _mensaje_coordenadas_sin_sentido(crs: CRS) -> str:
    return (
        f"Las coordenadas no tienen sentido en el sistema «{crs.name}». "
        "Compruebe que el sistema de coordenadas indicado es el correcto."
    )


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
