"""Cliente del WFS de parcelas del Catastro (ver docs/PLAN_FASE2.md).

Hasta ahora: construcción de las peticiones y lectura del GML de parcelas. Los
estados ok / vacio / fallida y la consulta por red llegan en el commit 6.

- La URL base sale de la variable de entorno CATASTRO_WFS_URL, leída en cada
  llamada (F2-01, D2-01), para que los tests y los revisores puedan cambiarla.
- Con EPSG::4258 el Catastro espera la latitud primero, también en el bbox
  (F2-02).
- La URL completa se construye aquí, como texto, y no con ``params=`` de httpx:
  httpx sustituiría la query que traiga CATASTRO_WFS_URL en vez de combinarla,
  y codificaría ``:`` y ``,`` (``%3A``, ``%2C``). Así la petición es idéntica,
  carácter a carácter, a las verificadas con P-01 a P-08.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import shapely
from lxml import etree
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

URL_CATASTRO_POR_DEFECTO = "http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"
"""Endpoint del enunciado (E:48). Se usa si CATASTRO_WFS_URL no está o está vacía."""

VARIABLE_URL = "CATASTRO_WFS_URL"

DECIMALES_BBOX = 8
"""8 decimales de grado ≈ 1 mm: más que suficiente y sin notación científica."""

# Referencia catastral: 14 caracteres (parcela) o 20 (inmueble), solo letras y
# dígitos (D2-07). Evita mandar texto arbitrario en la URL.
_PATRON_REFCAT = re.compile(r"^[0-9A-Z]{14}(?:[0-9A-Z]{6})?$")

# Caracteres que no se codifican en la query: los que llevan las URLs del
# enunciado y de las peticiones verificadas (EPSG::4258, cp:CadastralParcel,
# bbox con comas).
_SEGUROS_EN_QUERY = ":,"


class ReferenciaNoValida(ValueError):
    """La referencia catastral no tiene el formato esperado. El mensaje es para el usuario."""


def url_base() -> str:
    """URL del WFS: CATASTRO_WFS_URL si tiene valor; si no, la del enunciado (F2-01).

    Se lee en cada llamada, no al importar el módulo.
    """
    valor = os.environ.get(VARIABLE_URL, "").strip()
    return valor or URL_CATASTRO_POR_DEFECTO


def parametros_bbox(bbox: tuple[float, float, float, float]) -> dict[str, str]:
    """Parámetros de la consulta por rectángulo (F2-02, E:48).

    ``bbox`` es la tupla de ``geo.bbox_catastro``: (lat_min, lon_min, lat_max,
    lon_max), con la **latitud primero**, que es lo que espera el Catastro con
    EPSG::4258.
    """
    if len(bbox) != 4:
        raise ValueError(f"El rectángulo debe tener 4 valores y tiene {len(bbox)}.")
    lat_min, lon_min, lat_max, lon_max = (float(v) for v in bbox)
    if not all(math.isfinite(v) for v in (lat_min, lon_min, lat_max, lon_max)):
        raise ValueError(f"El rectángulo tiene valores no numéricos: {bbox}.")
    if not (-90 <= lat_min <= lat_max <= 90):
        raise ValueError(
            f"Latitudes fuera de rango o desordenadas: {lat_min}, {lat_max}."
        )
    if not (-180 <= lon_min <= lon_max <= 180):
        raise ValueError(f"Longitudes fuera de rango o desordenadas: {lon_min}, {lon_max}.")
    texto = ",".join(f"{v:.{DECIMALES_BBOX}f}" for v in (lat_min, lon_min, lat_max, lon_max))
    return {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "typenames": "cp:CadastralParcel",
        "srsname": "EPSG::4258",
        "bbox": texto,
    }


def normalizar_refcat(refcat: str) -> str:
    """Quita espacios de los extremos y pasa a mayúsculas; rechaza otros formatos (D2-07)."""
    if not isinstance(refcat, str):
        raise ReferenciaNoValida("Falta la referencia catastral.")
    normalizada = refcat.strip().upper()
    if not _PATRON_REFCAT.fullmatch(normalizada):
        raise ReferenciaNoValida(
            f"«{refcat}» no parece una referencia catastral: debe tener 14 o 20 "
            "letras y números, sin espacios ni otros signos."
        )
    return normalizada


def parametros_parcela(refcat: str) -> dict[str, str]:
    """Parámetros de la consulta de una parcela por referencia (F2-03, E:54).

    ``STOREDQUERIE_ID`` se escribe así, como en el enunciado.
    """
    return {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "STOREDQUERIE_ID": "GetParcel",
        "srsname": "EPSG::4258",
        "refcat": normalizar_refcat(refcat),
    }


def url_peticion(parametros: dict[str, str]) -> str:
    """URL completa: ``url_base()`` + ``parametros`` (D2-01).

    Si CATASTRO_WFS_URL ya trae una query, se conserva lo que no choca con
    nuestros parámetros; lo que coincide (sin distinguir mayúsculas, porque el
    WFS no las distingue en los nombres) lo sustituyen los nuestros, para que no
    haya parámetros duplicados.
    """
    partes = urlsplit(url_base())
    nuestros = {clave.lower() for clave in parametros}
    conservados = [
        (clave, valor)
        for clave, valor in parse_qsl(partes.query, keep_blank_values=True)
        if clave.lower() not in nuestros
    ]
    query = urlencode(conservados + list(parametros.items()), safe=_SEGUROS_EN_QUERY)
    return urlunsplit((partes.scheme, partes.netloc, partes.path, query, ""))


# --- Lectura del GML (F2-04, F2-07, F2-08, F2-11) ---------------------------
#
# El parser es estricto: si algo no cuadra con el formato verificado (§3 del
# plan: V-01 a V-05), lanza GMLIlegible en vez de suponer. El commit 6 lo
# convertirá en la capa «fallida» (D2-04). Una geometría que se lee bien pero
# no es válida NO es un error de lectura: la parcela se devuelve igual, sin
# reparar, con motivo_no_valida (A2-1), y decide analisis.py.

NS = {
    "wfs": "http://www.opengis.net/wfs/2.0",
    "gml": "http://www.opengis.net/gml/3.2",
    "cp": "http://inspire.ec.europa.eu/schemas/cp/4.0",
}
_GML_ID = f"{{{NS['gml']}}}id"
_ETIQUETAS_POLIGONO = (f"{{{NS['gml']}}}PolygonPatch", f"{{{NS['gml']}}}Polygon")

# srsName de EPSG:4258 en sus formas habituales: la URI http(s) del OGC (la que
# usa el Catastro, V-04), la URN del OGC, y las abreviadas EPSG:4258 y
# EPSG::4258. Todas declaran el orden oficial (lat, lon). No se acepta la forma
# antigua http://www.opengis.net/gml/srs/epsg.xml#4258, que muchos programas
# interpretan como (lon, lat): con ella dar la vuelta a los pares podría ser un
# error. Con cualquier otro CRS, también.
_PATRON_SRS_4258 = re.compile(
    r"^(?:https?://www\.opengis\.net/def/crs/EPSG/0/4258"
    r"|urn:ogc:def:crs:EPSG::4258"
    r"|EPSG::?4258)$",
    re.IGNORECASE,
)


class GMLIlegible(ValueError):
    """La respuesta no se puede leer como el GML de parcelas esperado.

    El mensaje es técnico (va al ``detalle`` de la capa, D2-05) y nombra la
    parcela cuando se sabe cuál es.
    """


@dataclass(frozen=True)
class ParcelaCatastro:
    """Una parcela del Catastro (F2-04).

    ``geometria`` está en EPSG:4258 con orden (lon, lat), la convención de
    geo.py. Es un Polygon, o un MultiPolygon si la parcela tiene varias partes.
    Si no es válida, ``motivo_no_valida`` lleva el texto de explain_validity y
    la geometría se deja tal cual: no se repara.
    """

    refcat: str
    area_catastro_m2: float
    geometria: BaseGeometry
    motivo_no_valida: str | None = None

    @property
    def valida(self) -> bool:
        return self.motivo_no_valida is None


def _parser_xml_seguro() -> etree.XMLParser:
    """Parser de lxml que no resuelve entidades ni carga DTD ni sale a la red (F2-11).

    El XML viene de fuera (y en las pruebas de los revisores, de un servidor que
    no controlamos): así se evitan XXE y la expansión de entidades.
    """
    return etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False
    )


def leer_xml(cuerpo: bytes) -> etree._Element:
    """Bytes de la respuesta → elemento raíz. Lanza GMLIlegible si no es XML.

    Se parsean los bytes, no texto ya decodificado, para que lxml siga la
    declaración del XML (V-10). Un XML con DOCTYPE se rechaza: el Catastro no lo
    manda nunca y es la puerta de entrada de las entidades externas.
    """
    if not cuerpo or not cuerpo.strip():
        raise GMLIlegible("La respuesta está vacía.")
    try:
        arbol = etree.fromstring(cuerpo, parser=_parser_xml_seguro()).getroottree()
    except etree.XMLSyntaxError as error:
        raise GMLIlegible(f"La respuesta no es XML: {error}") from None
    if arbol.docinfo.doctype:
        raise GMLIlegible("La respuesta trae una declaración DOCTYPE, que el Catastro no usa.")
    return arbol.getroot()


def poslist_a_coordenadas(
    texto: str | None, dimension: int, count: int | None = None
) -> list[tuple[float, float]]:
    """Texto de un gml:posList en pares (lat, lon) → lista de (lon, lat) (F2-08).

    Con EPSG::4258 el Catastro da la latitud primero (V-04): aquí se da la
    vuelta a cada par. Comprueba que el número de valores es múltiplo de la
    dimensión, que coincide con ``count`` si viene, y que todos son números.
    """
    if dimension != 2:
        raise GMLIlegible(f"srsDimension={dimension}: solo se admiten coordenadas 2D.")
    valores = (texto or "").split()
    if not valores:
        raise GMLIlegible("gml:posList vacío.")
    if len(valores) % dimension:
        raise GMLIlegible(
            f"gml:posList con {len(valores)} valores, que no es múltiplo de {dimension}."
        )
    try:
        numeros = [float(v) for v in valores]
    except ValueError:
        raise GMLIlegible("gml:posList con valores que no son números.") from None
    if not all(math.isfinite(n) for n in numeros):
        raise GMLIlegible("gml:posList con valores infinitos o NaN.")
    puntos = len(numeros) // dimension
    if count is not None and count != puntos:
        raise GMLIlegible(f"gml:posList dice count={count} pero tiene {puntos} vértices.")
    # (lat, lon) → (lon, lat)
    return [(numeros[i + 1], numeros[i]) for i in range(0, len(numeros), dimension)]


def _hijo_unico(padre: etree._Element, ruta: str, que: str) -> etree._Element:
    encontrados = padre.findall(ruta, NS)
    if len(encontrados) != 1:
        raise GMLIlegible(f"se esperaba un {que} y hay {len(encontrados)}.")
    return encontrados[0]


def _entero_atributo(elemento: etree._Element, nombre: str) -> int | None:
    valor = elemento.get(nombre)
    if valor is None:
        return None
    try:
        return int(valor)
    except ValueError:
        raise GMLIlegible(f"atributo {nombre}={valor!r} no es un entero.") from None


def _anillo(elemento: etree._Element) -> list[tuple[float, float]]:
    """gml:exterior o gml:interior → coordenadas (lon, lat) de su anillo cerrado."""
    poslist = _hijo_unico(elemento, "gml:LinearRing/gml:posList", "gml:LinearRing/gml:posList")
    # srsDimension y count son opcionales en GML. Sin srsDimension (ni en el
    # posList ni heredado de la geometría) se toma 2, lo propio de EPSG:4258; lo
    # que protege el resultado sigue siendo estricto: número par de valores,
    # números finitos y anillo cerrado. Un srsDimension explícito distinto de 2
    # sí es error. Sin count, simplemente no se comprueba.
    dimension = _dimension_de(poslist)
    coords = poslist_a_coordenadas(poslist.text, dimension, _entero_atributo(poslist, "count"))
    if len(coords) < 4:
        raise GMLIlegible(f"anillo con {len(coords)} vértices; hacen falta al menos 4.")
    if coords[0] != coords[-1]:
        # shapely lo cerraría solo, añadiendo un lado que el Catastro no ha dado.
        raise GMLIlegible("anillo sin cerrar: el primer vértice no coincide con el último.")
    return coords


def _poligono(elemento: etree._Element) -> Polygon:
    """gml:PolygonPatch o gml:Polygon → Polygon (lon, lat), con sus huecos."""
    exterior = _anillo(_hijo_unico(elemento, "gml:exterior", "gml:exterior"))
    interiores = [_anillo(i) for i in elemento.findall("gml:interior", NS)]
    return Polygon(exterior, interiores)


def _dimension_de(poslist: etree._Element) -> int:
    """srsDimension del posList o del ancestro más cercano que lo tenga; 2 si no hay."""
    elemento = poslist
    while elemento is not None:
        dimension = _entero_atributo(elemento, "srsDimension")
        if dimension is not None:
            return dimension
        elemento = elemento.getparent()
    return 2


def _srs_de(elemento: etree._Element) -> str | None:
    """srsName del propio elemento o del ancestro más cercano que lo tenga."""
    while elemento is not None:
        srs = elemento.get("srsName")
        if srs is not None:
            return srs
        elemento = elemento.getparent()
    return None


def _texto_unico(parcela: etree._Element, ruta: str) -> etree._Element:
    return _hijo_unico(parcela, ruta, ruta)


def _parsear_parcela(parcela: etree._Element) -> ParcelaCatastro:
    refcat = (_texto_unico(parcela, "cp:nationalCadastralReference").text or "").strip()
    if not refcat:
        raise GMLIlegible("cp:nationalCadastralReference vacío.")

    area = _texto_unico(parcela, "cp:areaValue")
    if area.get("uom") != "m2":
        raise GMLIlegible(f"cp:areaValue con uom={area.get('uom')!r}; se esperaba 'm2'.")
    try:
        area_m2 = float((area.text or "").strip())
    except ValueError:
        raise GMLIlegible(f"cp:areaValue={area.text!r} no es un número.") from None
    if not math.isfinite(area_m2) or area_m2 < 0:
        raise GMLIlegible(f"cp:areaValue={area.text!r} no es una superficie válida.")

    geometria_gml = _texto_unico(parcela, "cp:geometry")
    poligonos_gml = [e for e in geometria_gml.iter(*_ETIQUETAS_POLIGONO)]
    if not poligonos_gml:
        raise GMLIlegible("cp:geometry sin gml:PolygonPatch ni gml:Polygon.")
    for poligono_gml in poligonos_gml:
        srs = _srs_de(poligono_gml)
        if srs is None or not _PATRON_SRS_4258.fullmatch(srs.strip()):
            raise GMLIlegible(f"geometría en srsName={srs!r}; se esperaba EPSG:4258.")

    poligonos = [_poligono(p) for p in poligonos_gml]
    geometria = poligonos[0] if len(poligonos) == 1 else MultiPolygon(poligonos)
    motivo = None if shapely.is_valid(geometria) else explain_validity(geometria)
    return ParcelaCatastro(refcat, area_m2, geometria, motivo)


def parsear_parcelas(raiz: etree._Element) -> list[ParcelaCatastro]:
    """wfs:FeatureCollection → parcelas, en el orden del XML (F2-07).

    Se cuentan los wfs:member, no se usa numberReturned (V-12). Lanza
    GMLIlegible si alguna parcela no se puede leer, con su referencia en el
    mensaje. Un FeatureCollection sin miembros da una lista vacía (D2-03).
    """
    if raiz.tag != f"{{{NS['wfs']}}}FeatureCollection":
        raise GMLIlegible(f"se esperaba wfs:FeatureCollection y la raíz es {raiz.tag}.")
    parcelas = []
    for n, miembro in enumerate(raiz.findall("wfs:member", NS), start=1):
        elementos = miembro.findall("cp:CadastralParcel", NS)
        if len(elementos) != 1:
            raise GMLIlegible(f"el miembro {n} no contiene exactamente una cp:CadastralParcel.")
        elemento = elementos[0]
        try:
            parcelas.append(_parsear_parcela(elemento))
        except GMLIlegible as error:
            nombre = _nombre_parcela(elemento) or f"nº {n}"
            raise GMLIlegible(f"Parcela {nombre}: {error}") from None
    return parcelas


def _nombre_parcela(elemento: etree._Element) -> str | None:
    """Referencia de la parcela para los mensajes, aunque falte o esté mal su refcat."""
    ref = elemento.find("cp:nationalCadastralReference", NS)
    if ref is not None and (ref.text or "").strip():
        return ref.text.strip()
    return elemento.get(_GML_ID)
