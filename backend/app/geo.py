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
from pyproj import CRS, Geod, Transformer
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

    Antes del margen se comprueba que la zona está en España: si no, el
    usuario recibe «fuera de España» en vez de un error de transformación
    engañoso (p. ej. lat y lon intercambiadas en EPSG:4258).
    """
    aproximada = Transformer.from_crs(crs, ETRS89, always_xy=True)
    oeste, sur, este, norte = aproximada.transform_bounds(*geometria.bounds)
    if not (
        all(math.isfinite(v) for v in (oeste, sur, este, norte))
        and -180 <= oeste <= este <= 180
        and -90 <= sur <= norte <= 90
    ):
        raise FincaInvalida(_mensaje_coordenadas_sin_sentido(crs))
    comprobar_en_espana(shapely.box(oeste, sur, este, norte))
    return AreaOfInterest(
        oeste - MARGEN_AOI_GRADOS,
        sur - MARGEN_AOI_GRADOS,
        este + MARGEN_AOI_GRADOS,
        norte + MARGEN_AOI_GRADOS,
    )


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


# Sistemas geodésicos que en Canarias se toman como ETRS89 (transformación nula):
# WGS 84, REGCAN95 y el propio ETRS89. El ámbito EPSG de ETRS89 y de «ETRS89 to
# WGS 84 (1)» no llega a Canarias (latitud mínima 33,26), así que el criterio de
# cobertura no encuentra ninguna operación. Tomarlos como iguales es la práctica
# habitual y es lo que hace el Catastro, que sirve Canarias en EPSG:4258. La
# diferencia entre ellos es del orden de 1 m. ED50 no entra: se sigue rechazando.
GEODESICOS_EQUIVALENTES_CANARIAS = {4326: "WGS 84", 4081: "REGCAN95", 4258: "ETRS89"}
PRECISION_EQUIVALENCIA_CANARIAS_M = 1.0


def _en_canarias(aoi: AreaOfInterest) -> bool:
    o, s, e, n = ZONAS_ESPANA["Canarias"]
    lon = (aoi.west_lon_degree + aoi.east_lon_degree) / 2
    lat = (aoi.south_lat_degree + aoi.north_lat_degree) / 2
    return o <= lon <= e and s <= lat <= n


def _geodesico_equivalente_en_canarias(crs: CRS, aoi: AreaOfInterest) -> int | None:
    """Código EPSG del sistema geográfico de base si se toma como ETRS89 aquí; si no, None."""
    if not _en_canarias(aoi):
        return None
    codigo = crs.geodetic_crs.to_epsg() if crs.geodetic_crs is not None else None
    return codigo if codigo in GEODESICOS_EQUIVALENTES_CANARIAS else None


@lru_cache(maxsize=32)
def _conversion_a_geograficas(crs_wkt: str) -> Transformer:
    """Del CRS a sus propias geográficas (lon, lat), sin cambiar de datum: es exacta."""
    crs = CRS.from_wkt(crs_wkt)
    return Transformer.from_crs(crs, crs.geodetic_crs, always_xy=True)


def a_etrs89(geometria: BaseGeometry, crs: CRS) -> GeometriaEtrs89:
    """Pasa la geometría a ETRS89 geográficas (lon, lat) y dice qué operación ha usado."""
    aoi = area_de_interes(geometria, crs)
    codigo = _geodesico_equivalente_en_canarias(crs, aoi)
    if codigo is not None:
        return _a_etrs89_equivalente_canarias(geometria, crs, codigo)
    transformador = transformador_a_etrs89(crs, aoi)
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


def _a_etrs89_equivalente_canarias(
    geometria: BaseGeometry, crs: CRS, codigo: int
) -> GeometriaEtrs89:
    """Canarias: WGS 84, REGCAN95 o ETRS89 se toman como ETRS89 (transformación nula).

    Si el CRS es proyectado (p. ej. UTM 28), primero se pasa a sus geográficas con
    la inversa de la proyección, que es exacta; luego las coordenadas se toman tal
    cual como ETRS89.
    """
    conversion = _conversion_a_geograficas(crs.to_wkt())
    resultado = shapely.transform(
        geometria, lambda x, y: conversion.transform(x, y), interleaved=False
    )
    if not np.isfinite(shapely.get_coordinates(resultado)).all():
        raise FincaInvalida(_mensaje_coordenadas_sin_sentido(crs))
    validar_geometria(resultado)
    pasos = f"{conversion.description}; después, " if crs.is_projected else ""
    if codigo == 4258:
        # Ya es ETRS89: no hay equivalencia que suponer, la conversión es exacta.
        return GeometriaEtrs89(
            geometria=resultado,
            operacion=f"{pasos}sin cambio de sistema geodésico (ya está en ETRS89)",
            precision_m=0.0,
        )
    nombre = GEODESICOS_EQUIVALENTES_CANARIAS[codigo]
    return GeometriaEtrs89(
        geometria=resultado,
        operacion=(
            f"{pasos}transformación nula: {nombre} (EPSG:{codigo}) se toma como ETRS89 "
            f"en Canarias (equivalencia habitual, precisión ~{PRECISION_EQUIVALENCIA_CANARIAS_M:g} m)"
        ),
        precision_m=PRECISION_EQUIVALENCIA_CANARIAS_M,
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


# --- Huso UTM y superficies (commit 4) ----------------------------------------

# Rectángulos lon/lat aproximados de España (D-04). Son una salvaguarda contra
# CRS equivocados o ejes intercambiados, no un límite administrativo: incluyen
# también Portugal, Andorra, Gibraltar y algo de mar.
ZONAS_ESPANA = {
    "Península, Baleares, Ceuta y Melilla": (-9.40, 35.15, 4.40, 43.85),
    "Canarias": (-18.20, 27.60, -13.35, 29.50),
}
HUSO_MIN, HUSO_MAX = 28, 31

# Paso de densificación (en metros, en UTM) antes de cada medida geodésica de
# la finca, sus intersecciones y las parcelas (D-11). Con lados de 10 m, la
# separación entre la recta UTM y la geodésica es despreciable (ver H-15).
PASO_DENSIFICACION_M = 10.0
GEOD_GRS80 = Geod(ellps="GRS80")


@dataclass(frozen=True)
class FincaPreparada:
    """Finca validada, en ETRS89, con su huso y sus superficies."""

    geometria_etrs89: BaseGeometry  # EPSG:4258, orden (lon, lat)
    operacion: str
    precision_m: float | None
    huso: int
    area_geodesica_m2: float  # lados rectos en UTM, densificados (D-11)
    area_utm_m2: float

    @property
    def superficie_ha(self) -> float:
        # Método principal: geodésico (D-03). El UTM queda como comprobación.
        return self.area_geodesica_m2 / 10_000

    @property
    def diferencia_utm_geodesica(self) -> float:
        """Diferencia relativa entre los dos métodos (p. ej. 0.0006 = 0,06 %)."""
        return (self.area_utm_m2 - self.area_geodesica_m2) / self.area_geodesica_m2


def comprobar_en_espana(geometria: BaseGeometry) -> None:
    """Rechaza la finca si no cae entera dentro de alguna zona de España (lon, lat)."""
    oeste, sur, este, norte = geometria.bounds
    for o, s, e, n in ZONAS_ESPANA.values():
        if o <= oeste and s <= sur and este <= e and norte <= n:
            return
    raise FincaInvalida(
        "La finca queda fuera de España. Compruebe el sistema de coordenadas y que "
        "las coordenadas no estén cambiadas de orden (longitud y latitud)."
    )


def huso_utm(geometria: BaseGeometry) -> int:
    """Huso UTM de la finca a partir de la longitud de su centroide (lon, lat).

    huso = floor((lon + 180) / 6) + 1. Se limita a 28–31 (D-04): la parte de
    El Hierro al oeste de 18°W daría 27, pero en España toda Canarias usa el
    28 y EPSG:25827 no existe.
    """
    comprobar_en_espana(geometria)
    lon = geometria.centroid.x
    huso = math.floor((lon + 180) / 6) + 1
    return min(max(huso, HUSO_MIN), HUSO_MAX)


def crs_utm(huso: int) -> CRS:
    """ETRS89 / UTM del huso indicado (EPSG:25828 a EPSG:25831)."""
    if not HUSO_MIN <= huso <= HUSO_MAX:
        raise ValueError(f"Huso {huso} fuera de España ({HUSO_MIN}–{HUSO_MAX}).")
    return CRS.from_epsg(25800 + huso)


def a_utm(geometria: BaseGeometry, huso: int) -> BaseGeometry:
    """Proyecta una geometría ETRS89 (lon, lat) a ETRS89 / UTM del huso (metros)."""
    transformador = _transformador_utm(huso)
    return shapely.transform(geometria, lambda x, y: transformador.transform(x, y), interleaved=False)


@lru_cache(maxsize=8)
def _transformador_utm(huso: int) -> Transformer:
    return Transformer.from_crs(ETRS89, crs_utm(huso), always_xy=True)


def area_utm_m2(geometria: BaseGeometry, huso: int) -> float:
    """Área en m² proyectando la geometría (lon, lat) a UTM del huso indicado."""
    return a_utm(geometria, huso).area


def area_geodesica_m2(geometria: BaseGeometry) -> float:
    """Área en m² sobre el elipsoide GRS80 de una geometría (lon, lat).

    Cada anillo se mide por separado: |exterior| − Σ|huecos|. No se usa
    Geod.geometry_area_perimeter sobre el polígono entero porque depende de la
    orientación de los anillos: con un hueco orientado igual que el exterior
    (válido en WKT) lo suma en vez de restarlo.
    """
    total = 0.0
    for poligono in shapely.get_parts(geometria):
        if poligono.geom_type != "Polygon" or poligono.is_empty:
            continue
        total += _area_anillo(poligono.exterior)
        total -= sum(_area_anillo(hueco) for hueco in poligono.interiors)
    return total


def _area_anillo(anillo) -> float:
    lon, lat = anillo.xy
    area, _ = GEOD_GRS80.polygon_area_perimeter(lon, lat)
    return abs(area)


def area_geodesica_lados_utm_m2(geometria_utm: BaseGeometry, huso: int) -> float:
    """Área geodésica de un polígono cuyos lados son rectas en UTM del huso (D-11).

    Se densifica en UTM cada PASO_DENSIFICACION_M metros, se pasa a lon/lat y
    se mide anillo a anillo sobre GRS80. Así, un punto de corte calculado en
    UTM cae sobre el mismo lado que mide la geodésica, y la suma de las
    intersecciones cuadra con la superficie de la finca.
    """
    densificada = shapely.segmentize(geometria_utm, PASO_DENSIFICACION_M)
    return area_geodesica_m2(desde_utm(densificada, huso))


def preparar_finca(wkt: str | None, crs: str | None) -> FincaPreparada:
    """Valida la finca, la pasa a ETRS89 y calcula huso y superficies (F-12)."""
    entrada = validar_entrada(wkt, crs)
    etrs89 = a_etrs89(entrada.geometria, entrada.crs)
    huso = huso_utm(etrs89.geometria)
    return FincaPreparada(
        geometria_etrs89=etrs89.geometria,
        operacion=etrs89.operacion,
        precision_m=etrs89.precision_m,
        huso=huso,
        area_geodesica_m2=area_geodesica_lados_utm_m2(a_utm(etrs89.geometria, huso), huso),
        area_utm_m2=area_utm_m2(etrs89.geometria, huso),
    )


# --- Orden de ejes del Catastro y cruce finca-parcelas (commit 5) -------------

# Por debajo de este umbral, una intersección es ruido numérico y no una parte
# real de la parcela dentro de la finca (D-08).
UMBRAL_INTERSECCION_M2 = 0.01


class ParcelaInvalida(ValueError):
    """Una parcela recibida no es una geometría válida. No se repara."""


@dataclass(frozen=True)
class Cruce:
    """Parte de una parcela que queda dentro de la finca."""

    refcat: str
    geometria: BaseGeometry  # intersección, en EPSG:4258 (lon, lat)
    m2_dentro: float
    area_parcela_m2: float
    area_finca_m2: float

    @property
    def ha_dentro(self) -> float:
        return self.m2_dentro / 10_000

    @property
    def pct_finca(self) -> float:
        """Superficie común / superficie de la finca, en %. Suma ~100 entre parcelas."""
        return 100 * self.m2_dentro / self.area_finca_m2

    @property
    def pct_parcela(self) -> float:
        """Superficie común / superficie de la parcela entera, en %. No suma 100."""
        return 100 * self.m2_dentro / self.area_parcela_m2


@dataclass(frozen=True)
class ResultadoCruce:
    cruces: list[Cruce]
    superficie_finca_m2: float

    @property
    def suma_dentro_m2(self) -> float:
        return sum(c.m2_dentro for c in self.cruces)

    @property
    def sin_cubrir_m2(self) -> float:
        """Finca − suma de intersecciones. > 0: huecos sin parcela; < 0: parcelas solapadas."""
        return self.superficie_finca_m2 - self.suma_dentro_m2


def invertir_ejes(geometria: BaseGeometry) -> BaseGeometry:
    """Cambia (lat, lon) por (lon, lat). El Catastro da gml:posList con la latitud primero."""
    return shapely.transform(geometria, lambda x, y: (y, x), interleaved=False)


def bbox_catastro(geometria: BaseGeometry) -> tuple[float, float, float, float]:
    """Rectángulo para el WFS del Catastro con EPSG::4258: (lat_min, lon_min, lat_max, lon_max).

    La geometría está en (lon, lat), así que hay que darle la vuelta al orden.
    """
    lon_min, lat_min, lon_max, lat_max = geometria.bounds
    return (lat_min, lon_min, lat_max, lon_max)


def desde_utm(geometria: BaseGeometry, huso: int) -> BaseGeometry:
    """Inversa de a_utm: de ETRS89 / UTM del huso a ETRS89 (lon, lat)."""
    transformador = _transformador_utm(huso)
    return shapely.transform(
        geometria,
        lambda x, y: transformador.transform(x, y, direction="INVERSE"),
        interleaved=False,
    )


def cruzar_parcelas(
    finca: BaseGeometry, parcelas: list[tuple[str, BaseGeometry]]
) -> ResultadoCruce:
    """Recorta cada parcela con el polígono exacto de la finca (F-13).

    - finca y parcelas en EPSG:4258 (lon, lat).
    - El recorte se hace en metros, en UTM del huso **de la finca**.
    - El área de la finca, de cada intersección y de cada parcela entera se
      calcula igual (A-1, D-11): geodésica, anillo a anillo, densificando
      antes los lados en UTM cada PASO_DENSIFICACION_M metros.
    - Se descartan las intersecciones que no son polígonos (solo tocan un borde
      o un punto) y las menores que UMBRAL_INTERSECCION_M2.
    """
    huso = huso_utm(finca)
    finca_utm = a_utm(finca, huso)
    superficie_finca = area_geodesica_lados_utm_m2(finca_utm, huso)
    cruces: list[Cruce] = []
    for refcat, parcela in parcelas:
        if not parcela.is_valid:
            raise ParcelaInvalida(f"La parcela {refcat} no es válida: {explain_validity(parcela)}")
        parcela_utm = a_utm(parcela, huso)
        interseccion_utm = _solo_poligonos(finca_utm.intersection(parcela_utm))
        if interseccion_utm is None:
            continue
        interseccion = desde_utm(interseccion_utm, huso)
        m2_dentro = area_geodesica_lados_utm_m2(interseccion_utm, huso)
        if m2_dentro < UMBRAL_INTERSECCION_M2:
            continue
        cruces.append(
            Cruce(
                refcat=refcat,
                geometria=interseccion,
                m2_dentro=m2_dentro,
                area_parcela_m2=area_geodesica_lados_utm_m2(parcela_utm, huso),
                area_finca_m2=superficie_finca,
            )
        )
    return ResultadoCruce(cruces=cruces, superficie_finca_m2=superficie_finca)


def _solo_poligonos(geometria: BaseGeometry) -> BaseGeometry | None:
    """Se queda con las partes poligonales de una intersección (descarta líneas y puntos)."""
    partes = [p for p in shapely.get_parts(geometria) if p.geom_type == "Polygon" and not p.is_empty]
    if not partes:
        return None
    return partes[0] if len(partes) == 1 else shapely.MultiPolygon(partes)
