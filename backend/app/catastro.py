"""Cliente del WFS de parcelas del Catastro (ver docs/PLAN_FASE2.md).

Construye las peticiones, lee el GML de parcelas y traduce cada respuesta a
un estado de la capa: ok / vacio / fallida (tabla del enunciado, E:61-65).
Las consultas por red nunca lanzan excepciones por fallos del servicio:
devuelven el estado con su motivo (R2-09).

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

import httpx
import shapely
from lxml import etree
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from app.geo import bbox_catastro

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
    base = url_base()
    partes = urlsplit(base)
    if partes.scheme.lower() not in ("http", "https") or not partes.hostname:
        raise ValueError(
            f"{VARIABLE_URL}={base!r} no es una dirección http(s):// con servidor."
        )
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


# --- Estados de la capa y consultas (F2-05, F2-06, F2-09, F2-10, F2-13) -----

OK, VACIO, FALLIDA = "ok", "vacio", "fallida"

VARIABLE_TIMEOUT = "CATASTRO_TIMEOUT_S"
TIMEOUT_POR_DEFECTO_S = 30.0
"""D2-02: decidido por José Ángel. Ver docs/PLAN_FASE2.md (mediciones de V-09)."""

# ExceptionReport y ExceptionText se reconocen por su nombre local, con o sin
# namespace: el enunciado define el caso por el nombre y el texto, y un servidor
# simulado puede no usar el de OWS 1.1 que manda el Catastro (V-02).

MAX_REDIRECCIONES = 3
"""Una redirección (p. ej. http → https) no es un fallo del servicio; más de 3, sí."""

# D2-10: el Catastro escribe «No records founded» (V-06). Se acepta también la
# forma correcta «found», sin distinguir mayúsculas: «founded» la contiene.
_TEXTO_VACIO = "no records found"

# D2-06: GetParcel de una referencia que no existe (V-08).
_TEXTO_PARCELA_NO_ENCONTRADA = "no se ha encontrado la parcela"

# F2-13: rectángulos lon/lat aproximados (oeste, sur, este, norte) de las
# comunidades con catastro foral, que no están en este servicio (A2-3). Son una
# pista para el motivo, no una afirmación: incluyen también trozos de La
# Rioja, Burgos, Cantabria, Huesca y Zaragoza.
ZONAS_FORALES = {
    "País Vasco": (-3.46, 42.47, -1.72, 43.46),
    "Navarra": (-2.50, 41.90, -0.72, 43.32),
}

MOTIVO_HTTP = "El Catastro no ha respondido correctamente. Puede ser un problema pasajero: inténtelo más tarde."
MOTIVO_NO_LEGIBLE = "El Catastro ha devuelto una respuesta que no se puede leer. Inténtelo más tarde."
MOTIVO_EXCEPCION = "El Catastro no ha podido atender la consulta. Inténtelo más tarde."
MOTIVO_PARCELAS_ILEGIBLES = (
    "El Catastro ha devuelto datos de parcelas que no se pueden interpretar, "
    "así que no se ha podido hacer el análisis."
)
MOTIVO_SIN_CONEXION = "No se ha podido conectar con el Catastro. Inténtelo más tarde."
MOTIVO_CONFIGURACION = (
    "La conexión con el Catastro no está bien configurada. Avise al administrador."
)
MOTIVO_VACIO = "El Catastro no tiene parcelas en esta zona."
MOTIVO_VACIO_FORAL = (
    " Si el terreno está en el País Vasco o en Navarra, es lo esperado: allí el "
    "catastro lo llevan las diputaciones forales y este servicio no lo incluye."
)


@dataclass(frozen=True)
class ResultadoCapa:
    """Resultado de consultar la capa del Catastro (F2-05).

    - ``estado``: ok / vacio / fallida.
    - ``motivo``: para el usuario, en lenguaje llano; None si el estado es ok.
    - ``detalle``: técnico (código HTTP, texto del ExceptionReport, error de
      lectura), para el log y como campo extra de la API (D2-05).
    - ``origen``: solo si es fallida, de dónde viene el fallo. ORIGEN_SERVICIO si
      el Catastro no ha respondido bien; ORIGEN_ANALISIS si ha respondido, pero
      el cruce con la finca no se ha podido completar (analisis.py).
    """

    estado: str
    motivo: str | None = None
    parcelas: tuple[ParcelaCatastro, ...] = ()
    detalle: str | None = None
    origen: str | None = None


ORIGEN_SERVICIO = "servicio"
ORIGEN_ANALISIS = "analisis"


def _fallida(motivo: str, detalle: str | None) -> ResultadoCapa:
    return ResultadoCapa(FALLIDA, motivo, (), detalle, ORIGEN_SERVICIO)


def _nombre_local(elemento: etree._Element) -> str:
    return etree.QName(elemento).localname


def _textos_excepcion(raiz: etree._Element) -> list[str]:
    """Textos de todos los ExceptionText, sea cual sea su namespace."""
    return [
        " ".join((e.text or "").split())
        for e in raiz.iter(etree.Element)  # solo elementos: sin comentarios ni PI
        if _nombre_local(e) == "ExceptionText"
    ]


def interpretar_respuesta(status_http: int, cuerpo: bytes) -> ResultadoCapa:
    """Aplica la tabla del enunciado a una respuesta (F2-06). Función pura, sin red.

    Orden: (1) HTTP ≠ 200 → fallida, aunque el cuerpo sea correcto, porque el
    enunciado lo pone en la fila de fallida; (2) no es XML → fallida;
    (3) ExceptionReport: «No records found(ed)» → vacio, cualquier otro →
    fallida; (4) FeatureCollection → ok con parcelas, vacio sin ellas (D2-03),
    fallida si alguna no se puede leer (D2-04); (5) otra raíz → fallida.
    """
    if status_http != 200:
        return _fallida(MOTIVO_HTTP, f"HTTP {status_http}")
    try:
        raiz = leer_xml(cuerpo)
    except GMLIlegible as error:
        return _fallida(MOTIVO_NO_LEGIBLE, str(error))

    if _nombre_local(raiz) == "ExceptionReport":
        textos = _textos_excepcion(raiz)
        detalle = " | ".join(textos) or "ExceptionReport sin texto"
        if any(_TEXTO_VACIO in t.lower() for t in textos):
            return ResultadoCapa(VACIO, MOTIVO_VACIO, (), detalle)
        return _fallida(MOTIVO_EXCEPCION, f"ExceptionReport: {detalle}")

    if raiz.tag == f"{{{NS['wfs']}}}FeatureCollection":
        try:
            parcelas = parsear_parcelas(raiz)
        except GMLIlegible as error:
            return _fallida(MOTIVO_PARCELAS_ILEGIBLES, str(error))
        if not parcelas:
            return ResultadoCapa(VACIO, MOTIVO_VACIO, (), "FeatureCollection sin parcelas")
        return ResultadoCapa(OK, None, tuple(parcelas), f"{len(parcelas)} parcelas")

    return _fallida(MOTIVO_NO_LEGIBLE, f"Raíz XML inesperada: {raiz.tag}")


def timeout_s() -> float:
    """Segundos de CATASTRO_TIMEOUT_S, leída en cada llamada; 30 si no está (D2-02).

    Lanza ValueError si el valor no es un número positivo: es un error de
    configuración y no se sustituye en silencio por el valor por defecto.
    """
    valor = os.environ.get(VARIABLE_TIMEOUT, "").strip()
    if not valor:
        return TIMEOUT_POR_DEFECTO_S
    try:
        segundos = float(valor)
    except ValueError:
        raise ValueError(f"{VARIABLE_TIMEOUT}={valor!r} no es un número.") from None
    if not math.isfinite(segundos) or segundos <= 0:
        raise ValueError(f"{VARIABLE_TIMEOUT}={valor!r} debe ser mayor que 0.")
    return segundos


def _pedir(parametros: dict[str, str]) -> ResultadoCapa:
    """GET al WFS → ResultadoCapa. Nunca lanza por fallos del servicio (R2-09).

    El timeout de httpx es por fase (conectar, y como máximo ese tiempo entre
    dos bloques de datos), no un límite del total. No hay reintentos (D2-11). Se
    siguen hasta MAX_REDIRECCIONES redirecciones; con más, o si la última
    respuesta no es 200, fallida.
    """
    try:
        segundos = timeout_s()
        url = url_peticion(parametros)
    except ValueError as error:
        return _fallida(MOTIVO_CONFIGURACION, str(error))
    try:
        with httpx.Client(
            timeout=segundos, follow_redirects=True, max_redirects=MAX_REDIRECCIONES
        ) as cliente:
            respuesta = cliente.get(url)
    except httpx.TimeoutException as error:
        return _fallida(
            f"El Catastro ha tardado demasiado en responder (más de {segundos:g} s). "
            "Inténtelo más tarde.",
            f"{type(error).__name__}: {error}",
        )
    except (httpx.ConnectError, httpx.NetworkError) as error:
        return _fallida(MOTIVO_SIN_CONEXION, f"{type(error).__name__}: {error}")
    except (httpx.UnsupportedProtocol, httpx.InvalidURL) as error:
        return _fallida(MOTIVO_CONFIGURACION, f"{type(error).__name__}: {error}")
    except httpx.HTTPError as error:
        return _fallida(MOTIVO_HTTP, f"{type(error).__name__}: {error}")
    return interpretar_respuesta(respuesta.status_code, respuesta.content)


def posible_zona_foral(bbox: tuple[float, float, float, float]) -> bool:
    """¿El rectángulo (lat_min, lon_min, lat_max, lon_max) toca País Vasco o Navarra? (F2-13)

    Aproximado: es una pista para el motivo, no una afirmación.
    """
    lat_min, lon_min, lat_max, lon_max = bbox
    return any(
        lon_min <= este and lon_max >= oeste and lat_min <= norte and lat_max >= sur
        for oeste, sur, este, norte in ZONAS_FORALES.values()
    )


def consultar_bbox(geometria: BaseGeometry) -> ResultadoCapa:
    """Parcelas del Catastro que tocan el rectángulo de la geometría (F2-09).

    ``geometria`` en EPSG:4258 (lon, lat). Si sale vacio y el rectángulo cae en
    País Vasco o Navarra, el motivo lo sugiere (A2-3).
    """
    bbox = bbox_catastro(geometria)
    resultado = _pedir(parametros_bbox(bbox))
    if resultado.estado == VACIO and posible_zona_foral(bbox):
        return ResultadoCapa(
            VACIO, MOTIVO_VACIO + MOTIVO_VACIO_FORAL, (), resultado.detalle
        )
    return resultado


def consultar_parcela(refcat: str) -> ResultadoCapa:
    """Una parcela por su referencia catastral, con GetParcel (F2-10).

    Lanza ReferenciaNoValida si la referencia no tiene el formato (es un error
    de la entrada, no del servicio). Si el Catastro dice que no existe, el
    estado es fallida (D2-06: no es «No records founded») con un motivo claro.
    """
    referencia = normalizar_refcat(refcat)
    resultado = _pedir(parametros_parcela(referencia))
    if resultado.estado == FALLIDA and _TEXTO_PARCELA_NO_ENCONTRADA in (resultado.detalle or "").lower():
        return _fallida(
            f"No existe ninguna parcela con la referencia catastral {referencia}.",
            resultado.detalle,
        )
    return resultado
