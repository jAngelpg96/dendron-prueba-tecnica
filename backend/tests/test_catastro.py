"""Tests de app/catastro.py. Los T2-xx son los de docs/PLAN_FASE2.md.

Ninguno usa la red: las respuestas reales están guardadas en tests/fixtures y
respx intercepta httpx (con assert_all_mocked: una petición sin simular falla).
"""

import re
from pathlib import Path

import httpx
import pytest
import respx
import shapely
from lxml import etree

from app.catastro import (
    FALLIDA,
    OK,
    URL_CATASTRO_POR_DEFECTO,
    VACIO,
    GMLIlegible,
    ReferenciaNoValida,
    _parser_xml_seguro,
    consultar_bbox,
    consultar_parcela,
    interpretar_respuesta,
    leer_xml,
    parametros_bbox,
    parametros_parcela,
    parsear_parcelas,
    poslist_a_coordenadas,
    posible_zona_foral,
    timeout_s,
    url_base,
    url_peticion,
)
from app.geo import bbox_catastro, cruzar_parcelas, huso_utm, preparar_finca

FIXTURES = Path(__file__).parent / "fixtures"

PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)

# URLs exactas de las peticiones reales P-01 y P-02 (docs/PLAN_FASE2.md §4),
# con las que se descargaron los fixtures.
URL_P01 = (
    "http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature"
    "&typenames=cp:CadastralParcel&srsname=EPSG::4258"
    "&bbox=40.24772096,-2.08679277,40.25136616,-2.08147808"
)
URL_P02 = (
    "http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature"
    "&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=27023A14100219"
)


@pytest.fixture(autouse=True)
def _sin_url_configurada(monkeypatch):
    """Cada test parte sin CATASTRO_WFS_URL, salvo que la ponga él."""
    monkeypatch.delenv("CATASTRO_WFS_URL", raising=False)


# --- T2-01: CATASTRO_WFS_URL -------------------------------------------------


def test_t2_01_sin_variable_usa_la_url_del_enunciado():
    assert url_base() == URL_CATASTRO_POR_DEFECTO == "http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"


def test_t2_01_variable_vacia_usa_la_url_del_enunciado(monkeypatch):
    monkeypatch.setenv("CATASTRO_WFS_URL", "   ")
    assert url_base() == URL_CATASTRO_POR_DEFECTO


def test_t2_01_la_peticion_va_al_host_de_la_variable(monkeypatch):
    monkeypatch.setenv("CATASTRO_WFS_URL", "http://catastro-falso.test:8080/wfs")
    url = url_peticion(parametros_parcela("27023A14100219"))
    assert url.startswith("http://catastro-falso.test:8080/wfs?")
    assert "ovc.catastro.meh.es" not in url


def test_t2_01_la_variable_se_lee_en_cada_llamada(monkeypatch):
    """No se lee al importar: cambiarla después tiene efecto."""
    monkeypatch.setenv("CATASTRO_WFS_URL", "http://uno.test/wfs")
    assert url_base() == "http://uno.test/wfs"
    monkeypatch.setenv("CATASTRO_WFS_URL", "http://dos.test/wfs")
    assert url_base() == "http://dos.test/wfs"


def test_t2_01_query_de_la_variable_se_combina_sin_duplicar(monkeypatch):
    """D2-01: lo que no choca se conserva; lo que coincide (sin mayúsculas) lo ponemos nosotros."""
    monkeypatch.setenv(
        "CATASTRO_WFS_URL", "http://simulador.test/wfs?modo=timeout&SERVICE=WFS&Version=1.1"
    )
    url = url_peticion(parametros_parcela("27023A14100219"))
    assert url == (
        "http://simulador.test/wfs?modo=timeout&service=wfs&version=2&request=getfeature"
        "&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=27023A14100219"
    )


# --- T2-02: consulta por rectángulo ------------------------------------------


def test_t2_02_bbox_de_pinarejos_da_la_url_de_p01():
    """Cadena completa: finca en ED50 → geo.bbox_catastro → URL idéntica a la verificada (P-01).

    Si bbox_catastro o parametros_bbox pusieran la longitud primero, el bbox
    empezaría por -2.08… y el test fallaría.
    """
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    url = url_peticion(parametros_bbox(bbox_catastro(finca.geometria_etrs89)))
    assert url == URL_P01


def test_t2_02_bbox_latitud_primero_y_8_decimales():
    params = parametros_bbox((40.2477209612, -2.0867927749, 40.25136616, -2.08147808))
    assert params["bbox"] == "40.24772096,-2.08679277,40.25136616,-2.08147808"
    assert params == {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "typenames": "cp:CadastralParcel",
        "srsname": "EPSG::4258",
        "bbox": "40.24772096,-2.08679277,40.25136616,-2.08147808",
    }


def test_t2_02_bbox_sin_notacion_cientifica():
    params = parametros_bbox((0.0, -0.00000001, 0.00000001, 0.0))
    assert params["bbox"] == "0.00000000,-0.00000001,0.00000001,0.00000000"


@pytest.mark.parametrize(
    "bbox",
    [
        (40.25, -2.08, 40.24, -2.07),  # lat_min > lat_max
        (40.24, -2.07, 40.25, -2.08),  # lon_min > lon_max
        (95.0, -2.0, 96.0, -1.9),  # latitud imposible
        (40.0, float("nan"), 40.1, -1.9),
        (40.0, -2.0, 40.1),
    ],
)
def test_t2_02_bbox_incoherente_se_rechaza(bbox):
    """Solo detecta rectángulos imposibles. Un (lon, lat) de España intercambiado
    sigue siendo un rectángulo posible (lat -2, lon 40), así que eso lo cubren
    test_t2_02_bbox_de_pinarejos_da_la_url_de_p01 y T-19 de la fase 1."""
    with pytest.raises(ValueError):
        parametros_bbox(bbox)


# --- T2-03: consulta por referencia ------------------------------------------


def test_t2_03_getparcel_da_la_url_de_p02():
    assert url_peticion(parametros_parcela("27023A14100219")) == URL_P02


def test_t2_03_storedquerie_id_escrito_como_en_el_enunciado():
    params = parametros_parcela("38043A01700438")
    assert params == {
        "service": "wfs",
        "version": "2",
        "request": "getfeature",
        "STOREDQUERIE_ID": "GetParcel",
        "srsname": "EPSG::4258",
        "refcat": "38043A01700438",
    }


@pytest.mark.parametrize(
    "entrada, esperada",
    [
        ("27023a14100219", "27023A14100219"),
        ("  27023A14100219 ", "27023A14100219"),
        ("9872023VH5797S0001WX", "9872023VH5797S0001WX"),  # 20 caracteres (inmueble)
    ],
)
def test_t2_03_refcat_valida_se_normaliza(entrada, esperada):
    assert parametros_parcela(entrada)["refcat"] == esperada


@pytest.mark.parametrize(
    "refcat",
    [
        "",
        "27023A1410021",  # 13
        "27023A141002190",  # 15
        "27023A14 100219",
        "27023A14100219&bbox=1",  # intento de colar parámetros en la URL
        "27023Á14100219",  # letra no ASCII
        None,
    ],
)
def test_t2_03_refcat_con_formato_raro_se_rechaza_con_mensaje_claro(refcat):
    with pytest.raises(ReferenciaNoValida) as error:
        parametros_parcela(refcat)
    assert "referencia catastral" in str(error.value)


# --- Lectura del GML: utilidades de los tests --------------------------------


def _bytes(nombre: str) -> bytes:
    return (FIXTURES / nombre).read_bytes()


def _parcelas(nombre: str):
    return parsear_parcelas(leer_xml(_bytes(nombre)))


def _contar_con_regex(cuerpo: bytes) -> list[tuple[str, float]]:
    """Refcat y areaValue leídos con una expresión regular, sin el parser,
    para que el test no compruebe el parser consigo mismo."""
    texto = cuerpo.decode("ascii", errors="replace")
    refs = re.findall(r"<cp:nationalCadastralReference>(\w+)</cp:nationalCadastralReference>", texto)
    areas = re.findall(r'<cp:areaValue uom="m2">([\d.]+)</cp:areaValue>', texto)
    assert len(refs) == len(areas)
    return list(zip(refs, (float(a) for a in areas)))


def _todas_las_coordenadas(geometria):
    return shapely.get_coordinates(geometria)


# --- T2-04: Pinarejos (P-01) -------------------------------------------------


def test_t2_04_pinarejos_refcats_y_areas_como_en_el_xml():
    cuerpo = _bytes("bbox_pinarejos.xml")
    esperado = _contar_con_regex(cuerpo)
    assert len(esperado) == 19  # V-13 / §4: P-01 trajo 19 parcelas
    parcelas = parsear_parcelas(leer_xml(cuerpo))
    assert [(p.refcat, p.area_catastro_m2) for p in parcelas] == esperado
    assert all(p.valida for p in parcelas)  # V-13: en P-01 todas son válidas


# --- T2-05: orden lat/lon ----------------------------------------------------


def test_t2_05_pinarejos_coordenadas_en_lon_lat():
    """Falla si no se da la vuelta a los pares: x sería ~40 e y ~-2."""
    for parcela in _parcelas("bbox_pinarejos.xml"):
        coords = _todas_las_coordenadas(parcela.geometria)
        assert ((coords[:, 0] > -2.2) & (coords[:, 0] < -2.0)).all(), parcela.refcat  # lon
        assert ((coords[:, 1] > 40.2) & (coords[:, 1] < 40.3)).all(), parcela.refcat  # lat


def test_t2_05_parcelas_de_pinarejos_se_cruzan_con_la_finca():
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    parcelas = _parcelas("bbox_pinarejos.xml")
    resultado = cruzar_parcelas(finca.geometria_etrs89, [(p.refcat, p.geometria) for p in parcelas])
    assert resultado.cruces, "Ninguna parcela del Catastro toca la finca: ¿lat/lon al revés?"


def test_t2_05_poslist_invierte_cada_par():
    assert poslist_a_coordenadas("40.1 -2.5 40.2 -2.6", 2) == [(-2.5, 40.1), (-2.6, 40.2)]


# --- T2-06: Lugo y Tenerife (P-02, P-03) -------------------------------------


@pytest.mark.parametrize(
    "fichero, refcat, area_m2, lon, lat, huso",
    [
        ("parcela_27023A14100219.xml", "27023A14100219", 18409, -7.62, 42.93, 29),
        ("parcela_38043A01700438.xml", "38043A01700438", 1944084, -16.40, 28.44, 28),
    ],
)
def test_t2_06_getparcel_lugo_y_tenerife(fichero, refcat, area_m2, lon, lat, huso):
    cuerpo = _bytes(fichero)
    assert _contar_con_regex(cuerpo) == [(refcat, area_m2)]
    (parcela,) = parsear_parcelas(leer_xml(cuerpo))
    assert parcela.refcat == refcat
    assert parcela.area_catastro_m2 == area_m2
    assert parcela.valida
    assert parcela.geometria.geom_type == "Polygon"
    centro = parcela.geometria.centroid
    assert centro.x == pytest.approx(lon, abs=0.02)
    assert centro.y == pytest.approx(lat, abs=0.02)
    assert huso_utm(parcela.geometria) == huso


# --- T2-12: multipolígonos, huecos y geometrías no válidas (datos reales) ----


def test_t2_12_casos_especiales():
    cuerpo = _bytes("extracto_casos_especiales.xml")
    parcelas = {p.refcat: p for p in parsear_parcelas(leer_xml(cuerpo))}
    assert list(parcelas) == [r for r, _ in _contar_con_regex(cuerpo)]

    multi = parcelas["16172A00909004"]
    assert multi.geometria.geom_type == "MultiPolygon"
    assert len(multi.geometria.geoms) == 2
    assert multi.valida

    hueco = parcelas["16172A01000179"]
    assert hueco.geometria.geom_type == "Polygon"
    assert len(hueco.geometria.interiors) == 1
    assert hueco.valida


@pytest.mark.parametrize(
    "refcat, motivo",
    [("7341002WK7574S", "Ring Self-intersection"), ("7445401WK7574N", "Self-intersection")],
)
def test_t2_12_no_validas_se_devuelven_sin_reparar(refcat, motivo):
    cuerpo = _bytes("extracto_casos_especiales.xml")
    parcela = {p.refcat: p for p in parsear_parcelas(leer_xml(cuerpo))}[refcat]
    assert not parcela.valida
    assert parcela.motivo_no_valida.startswith(motivo)
    # Sin reparar: sigue siendo no válida y tiene los mismos vértices que el XML.
    assert not parcela.geometria.is_valid
    miembro = re.search(
        rf'gml:id="ES\.SDGC\.CP\.{refcat}".*?</cp:CadastralParcel>', cuerpo.decode("ascii"), re.S
    ).group(0)
    counts = [int(c) for c in re.findall(r'count="(\d+)"', miembro)]
    assert len(_todas_las_coordenadas(parcela.geometria)) == sum(counts)


# --- T2-13: errores de lectura (fixtures sintéticos a partir de P-02) --------

P02 = "parcela_27023A14100219.xml"


def _p02_cambiando(viejo: bytes | str, nuevo: bytes | str, *, regex: bool = False) -> bytes:
    """P-02 con un solo cambio. Falla si el cambio no se aplica exactamente donde se espera."""
    cuerpo = _bytes(P02)
    if regex:
        resultado, n = re.subn(viejo, nuevo, cuerpo)
        assert n >= 1
        return resultado
    assert cuerpo.count(viejo) == 1, viejo
    return cuerpo.replace(viejo, nuevo)


CASOS_ILEGIBLES = {
    "poslist_impar": (b" -7.620378</gml:posList>", b"</gml:posList>", "no es múltiplo"),
    "sin_poslist": (rb"gml:posList", b"gml:coordinates", "posList"),
    "sin_areavalue": (b'<cp:areaValue uom="m2">18409</cp:areaValue>', b"", "cp:areaValue"),
    "uom_ha": (b'uom="m2"', b'uom="ha"', "uom"),
    "count_distinto": (b'count="86"', b'count="85"', "count=85"),
    "srsdimension_3": (b'srsDimension="2"', b'srsDimension="3"', "2D"),
    "otro_crs": (rb"EPSG/0/4258", b"EPSG/0/25829", "EPSG:4258"),
    "anillo_sin_cerrar": (
        b"42.930679 -7.620355 42.930699 -7.620378</gml:posList>",
        b"42.930679 -7.620355 42.930698 -7.620378</gml:posList>",
        "sin cerrar",
    ),
    "coordenada_no_numerica": (b"42.930745 -7.62044 ", b"42.930745 abc ", "no son números"),
    "areavalue_no_numerico": (b">18409<", b">mucho<", "no es un número"),
}


@pytest.mark.parametrize("caso", CASOS_ILEGIBLES)
def test_t2_13_parcela_ilegible_nombra_la_parcela(caso):
    viejo, nuevo, en_mensaje = CASOS_ILEGIBLES[caso]
    cuerpo = _p02_cambiando(viejo, nuevo, regex=caso in ("sin_poslist", "otro_crs"))
    with pytest.raises(GMLIlegible) as error:
        parsear_parcelas(leer_xml(cuerpo))
    mensaje = str(error.value)
    assert mensaje.startswith("Parcela 27023A14100219:"), mensaje
    assert en_mensaje in mensaje


def test_t2_13_sin_refcat_se_nombra_por_gml_id():
    cuerpo = _p02_cambiando(
        b"<cp:nationalCadastralReference>27023A14100219</cp:nationalCadastralReference>", b""
    )
    with pytest.raises(GMLIlegible, match=r"^Parcela ES\.SDGC\.CP\.27023A14100219: "):
        parsear_parcelas(leer_xml(cuerpo))


def test_t2_13_feature_collection_sin_parcelas_da_lista_vacia():
    """D2-03: el commit 6 lo convertirá en «vacio»."""
    cuerpo = (
        b'<?xml version="1.0"?><FeatureCollection xmlns="http://www.opengis.net/wfs/2.0" '
        b'numberMatched="0" numberReturned="0"/>'
    )
    assert parsear_parcelas(leer_xml(cuerpo)) == []


def test_t2_13_exception_report_no_es_feature_collection():
    with pytest.raises(GMLIlegible, match="FeatureCollection"):
        parsear_parcelas(leer_xml(_bytes("bbox_mar.xml")))


@pytest.mark.parametrize(
    "cuerpo",
    [b"", b"   \n", b"<html><body>Error 500</body>", b"Servicio no disponible"],
)
def test_t2_13_respuesta_que_no_es_xml(cuerpo):
    with pytest.raises(GMLIlegible):
        leer_xml(cuerpo)


# --- T2-14: entidades externas (XXE) -----------------------------------------


def _xml_con_entidad_externa(fichero: Path) -> bytes:
    return (
        f'<?xml version="1.0"?>\n'
        f'<!DOCTYPE FeatureCollection [<!ENTITY secreto SYSTEM "{fichero.as_uri()}">]>\n'
        f'<FeatureCollection xmlns="http://www.opengis.net/wfs/2.0">&secreto;</FeatureCollection>'
    ).encode()


def test_t2_14_entidad_externa_no_se_resuelve(tmp_path):
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("CONTENIDO-SECRETO-123", encoding="ascii")
    cuerpo = _xml_con_entidad_externa(secreto)

    # El parser por sí solo no lee el fichero...
    raiz = etree.fromstring(cuerpo, parser=_parser_xml_seguro())
    assert b"CONTENIDO-SECRETO-123" not in etree.tostring(raiz)
    # ...y leer_xml rechaza la respuesta sin mostrar el contenido.
    with pytest.raises(GMLIlegible, match="DOCTYPE") as error:
        leer_xml(cuerpo)
    assert "CONTENIDO-SECRETO-123" not in str(error.value)


def test_t2_14_el_parser_por_defecto_si_lo_resolveria(tmp_path):
    """Control: con un parser que resuelve entidades el fichero sí se lee, así que
    el test anterior comprueba algo real y no pasa por casualidad."""
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("CONTENIDO-SECRETO-123", encoding="ascii")
    inseguro = etree.XMLParser(resolve_entities=True, load_dtd=True, no_network=True)
    raiz = etree.fromstring(_xml_con_entidad_externa(secreto), parser=inseguro)
    assert "CONTENIDO-SECRETO-123" in "".join(raiz.itertext())


# --- Tolerancias: formas de srsName, count y srsDimension opcionales ---------
#
# Lo que protege el resultado sigue siendo estricto (pares, anillo cerrado, m²,
# números válidos); lo que no lo cambia se tolera.

SRS_FIXTURE = b"http://www.opengis.net/def/crs/EPSG/0/4258"


def _geometria_p02():
    (parcela,) = _parcelas(P02)
    return parcela.geometria


def _leer_una(cuerpo: bytes):
    (parcela,) = parsear_parcelas(leer_xml(cuerpo))
    return parcela


@pytest.mark.parametrize(
    "srs",
    [
        "urn:ogc:def:crs:EPSG::4258",
        "http://www.opengis.net/def/crs/EPSG/0/4258",
        "https://www.opengis.net/def/crs/EPSG/0/4258",
        "EPSG:4258",
        "EPSG::4258",
    ],
)
def test_tolerancia_srsname_formas_habituales_de_4258(srs):
    cuerpo = _p02_cambiando(SRS_FIXTURE, srs.encode(), regex=True)
    assert SRS_FIXTURE not in cuerpo or srs.encode() == SRS_FIXTURE
    parcela = _leer_una(cuerpo)
    assert parcela.geometria.equals_exact(_geometria_p02(), tolerance=0)


@pytest.mark.parametrize(
    "srs",
    [
        "http://www.opengis.net/gml/srs/epsg.xml#4258",  # forma antigua, orden ambiguo
        "urn:ogc:def:crs:EPSG::25829",
        "EPSG:42580",
        "EPSG:4326",
    ],
)
def test_tolerancia_srsname_otros_crs_se_rechazan(srs):
    cuerpo = _p02_cambiando(SRS_FIXTURE, srs.encode(), regex=True)
    with pytest.raises(GMLIlegible, match="EPSG:4258"):
        parsear_parcelas(leer_xml(cuerpo))


def test_tolerancia_sin_count():
    cuerpo = _p02_cambiando(b' count="86"', b"")
    assert _leer_una(cuerpo).geometria.equals_exact(_geometria_p02(), tolerance=0)


def test_tolerancia_sin_srsdimension():
    cuerpo = _p02_cambiando(b' srsDimension="2"', b"")
    assert _leer_una(cuerpo).geometria.equals_exact(_geometria_p02(), tolerance=0)


def test_tolerancia_sin_count_ni_srsdimension():
    cuerpo = _p02_cambiando(b' srsDimension="2" count="86"', b"")
    assert _leer_una(cuerpo).geometria.equals_exact(_geometria_p02(), tolerance=0)


def test_tolerancia_srsdimension_heredado_de_la_geometria_se_respeta():
    """Si el posList no lo dice pero la geometría sí, manda el de la geometría."""
    cuerpo = _p02_cambiando(b' srsDimension="2" count="86"', b"")
    cuerpo = cuerpo.replace(b'<gml:MultiSurface ', b'<gml:MultiSurface srsDimension="3" ', 1)
    with pytest.raises(GMLIlegible, match="2D"):
        parsear_parcelas(leer_xml(cuerpo))


def test_tolerancia_sin_srsdimension_sigue_exigiendo_pares():
    cuerpo = _p02_cambiando(b' srsDimension="2" count="86"', b"")
    cuerpo = cuerpo.replace(b" -7.620378</gml:posList>", b"</gml:posList>", 1)
    with pytest.raises(GMLIlegible, match="no es múltiplo"):
        parsear_parcelas(leer_xml(cuerpo))


def test_tolerancia_sin_count_sigue_exigiendo_anillo_cerrado():
    cuerpo = _p02_cambiando(b' count="86"', b"")
    cuerpo = cuerpo.replace(
        b"42.930679 -7.620355 42.930699 -7.620378</gml:posList>",
        b"42.930679 -7.620355 42.930698 -7.620378</gml:posList>",
        1,
    )
    with pytest.raises(GMLIlegible, match="sin cerrar"):
        parsear_parcelas(leer_xml(cuerpo))


# --- Estados de la capa: interpretar_respuesta (función pura) ----------------

PALABRAS_TECNICAS = ("HTTP", "Exception", "XML", "Traceback", "httpx", "GML", "timeout", "None")


def _motivo_llano(motivo: str) -> None:
    """R2-12: el motivo es para alguien que no es informático."""
    assert motivo and motivo[0].isupper() and motivo.endswith(".")
    for palabra in PALABRAS_TECNICAS:
        assert palabra not in motivo, (palabra, motivo)


def test_t2_04_pinarejos_ok_con_19_parcelas():
    resultado = interpretar_respuesta(200, _bytes("bbox_pinarejos.xml"))
    assert resultado.estado == OK
    assert resultado.motivo is None
    assert [p.refcat for p in resultado.parcelas] == [
        r for r, _ in _contar_con_regex(_bytes("bbox_pinarejos.xml"))
    ]


@pytest.mark.parametrize("fichero", ["bbox_mar.xml", "bbox_pamplona.xml"])
def test_t2_07_no_records_founded_es_vacio(fichero):
    resultado = interpretar_respuesta(200, _bytes(fichero))
    assert resultado.estado == VACIO
    assert resultado.parcelas == ()
    _motivo_llano(resultado.motivo)
    assert "No records founded" in resultado.detalle


@pytest.mark.parametrize(
    "texto", ["No records founded", "No records found", "NO RECORDS FOUNDED for BBOX"]
)
def test_t2_07_variantes_de_no_records_d2_10(texto):
    cuerpo = _bytes("bbox_mar.xml").replace(
        b"No records founded for BBOX and SRS provided", texto.encode()
    )
    assert interpretar_respuesta(200, cuerpo).estado == VACIO


@pytest.mark.parametrize(
    "cuerpo",
    [
        _bytes("bbox_mar.xml").replace(b"/ows/1.1", b"/ows/2.0"),
        _bytes("bbox_mar.xml").replace(b"http://www.opengis.net/ows/1.1", b"urn:otra:cosa"),
        # Sin namespace, como lo escribiría a mano un servidor simulado.
        b"<ExceptionReport><Exception><ExceptionText>No records founded</ExceptionText>"
        b"</Exception></ExceptionReport>",
        b"<ows:ExceptionReport xmlns:ows='urn:x'><ows:Exception><ows:ExceptionText>"
        b"No records founded</ows:ExceptionText></ows:Exception></ows:ExceptionReport>",
    ],
    ids=["ows_2_0", "otro_namespace", "sin_namespace", "prefijo_propio"],
)
def test_t2_07_exception_report_por_nombre_local_con_o_sin_namespace(cuerpo):
    assert interpretar_respuesta(200, cuerpo).estado == VACIO


def test_t2_08_exception_report_sin_namespace_con_otro_texto_es_fallida():
    cuerpo = b"<ExceptionReport><Exception><ExceptionText>Error interno</ExceptionText></Exception></ExceptionReport>"
    resultado = interpretar_respuesta(200, cuerpo)
    assert resultado.estado == FALLIDA
    assert "Error interno" in resultado.detalle


def test_t2_08_no_records_fuera_de_exception_text_no_cuenta():
    """El texto tiene que estar en un ExceptionText, no en cualquier parte del documento."""
    cuerpo = (
        b"<ExceptionReport><Exception><Nota>No records founded</Nota>"
        b"<ExceptionText>Error interno</ExceptionText></Exception></ExceptionReport>"
    )
    assert interpretar_respuesta(200, cuerpo).estado == FALLIDA


def test_t2_07_feature_collection_sin_parcelas_es_vacio_d2_03():
    cuerpo = b'<FeatureCollection xmlns="http://www.opengis.net/wfs/2.0" numberReturned="0"/>'
    assert interpretar_respuesta(200, cuerpo).estado == VACIO


def test_t2_08_otro_exception_report_es_fallida_con_el_texto_en_detalle():
    resultado = interpretar_respuesta(200, _bytes("bbox_mal_formado.xml"))
    assert resultado.estado == FALLIDA
    assert "One or more BBOX values are null" in resultado.detalle
    assert "BBOX" not in resultado.motivo
    _motivo_llano(resultado.motivo)


def test_t2_08_raiz_desconocida_es_fallida():
    resultado = interpretar_respuesta(200, b"<Informe><Texto>No records founded</Texto></Informe>")
    assert resultado.estado == FALLIDA
    assert resultado.detalle == "Raíz XML inesperada: Informe"


@pytest.mark.parametrize(
    "status, cuerpo",
    [
        (500, "bbox_mar.xml"),
        (503, "bbox_mal_formado.xml"),
        (404, "bbox_mar.xml"),
        (200, b"<html><body><h1>Error interno</h1></body></html>"),
        (200, b"<html><body>Error</body>"),  # HTML que ni siquiera es XML
        (200, b""),
        (200, b"Service Unavailable"),
        (200, b'<?xml version="1.0"?><respuesta>otra cosa</respuesta>'),
    ],
)
def test_t2_10_respuestas_de_fallo_son_fallida(status, cuerpo):
    if isinstance(cuerpo, str):
        cuerpo = _bytes(cuerpo)
    resultado = interpretar_respuesta(status, cuerpo)
    assert resultado.estado == FALLIDA
    assert resultado.parcelas == ()
    _motivo_llano(resultado.motivo)
    assert resultado.detalle


def test_t2_11_http_500_con_feature_collection_valida_es_fallida():
    """Manda el código HTTP: el enunciado pone HTTP ≠ 200 en la fila de fallida."""
    resultado = interpretar_respuesta(500, _bytes("bbox_pinarejos.xml"))
    assert resultado.estado == FALLIDA
    assert resultado.detalle == "HTTP 500"


def test_t2_13_parcela_ilegible_da_fallida_con_la_parcela_en_detalle():
    cuerpo = _p02_cambiando(b'uom="m2"', b'uom="ha"')
    resultado = interpretar_respuesta(200, cuerpo)
    assert resultado.estado == FALLIDA
    assert "27023A14100219" in resultado.detalle
    _motivo_llano(resultado.motivo)


def test_t2_14_xxe_da_fallida(tmp_path):
    secreto = tmp_path / "secreto.txt"
    secreto.write_text("CONTENIDO-SECRETO-123", encoding="ascii")
    resultado = interpretar_respuesta(200, _xml_con_entidad_externa(secreto))
    assert resultado.estado == FALLIDA
    assert "CONTENIDO-SECRETO-123" not in f"{resultado.motivo} {resultado.detalle}"


def test_parcela_no_valida_no_cambia_el_estado_ok():
    """A2-1: la geometría no válida la decide analisis.py (commit 7), no este módulo."""
    resultado = interpretar_respuesta(200, _bytes("extracto_casos_especiales.xml"))
    assert resultado.estado == OK
    assert sum(not p.valida for p in resultado.parcelas) == 2


# --- Consultas por red, simuladas con respx ---------------------------------

FINCA_PAMPLONA = shapely.box(-1.6470, 42.8120, -1.6460, 42.8130)  # lon, lat (P-08)


def _finca_pinarejos():
    return preparar_finca(PINAREJOS_WKT, "EPSG:23030").geometria_etrs89


def test_t2_01_la_consulta_sale_hacia_catastro_wfs_url(monkeypatch, respx_mock):
    monkeypatch.setenv("CATASTRO_WFS_URL", "http://catastro-falso.test:8080/wfs")
    ruta = respx_mock.get(host="catastro-falso.test").mock(
        return_value=httpx.Response(200, content=_bytes(P02))
    )
    resultado = consultar_parcela("27023A14100219")
    assert resultado.estado == OK
    assert str(ruta.calls.last.request.url) == (
        "http://catastro-falso.test:8080/wfs?service=wfs&version=2&request=getfeature"
        "&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=27023A14100219"
    )


def test_t2_04_consultar_bbox_pinarejos_pide_la_url_de_p01_y_da_ok(respx_mock):
    ruta = respx_mock.get(URL_P01).mock(
        return_value=httpx.Response(200, content=_bytes("bbox_pinarejos.xml"))
    )
    resultado = consultar_bbox(_finca_pinarejos())
    assert ruta.called
    assert resultado.estado == OK
    assert len(resultado.parcelas) == 19


@pytest.mark.parametrize(
    "refcat, fichero, area",
    [
        ("27023A14100219", "parcela_27023A14100219.xml", 18409),
        ("38043A01700438", "parcela_38043A01700438.xml", 1944084),
    ],
)
def test_t2_06_consultar_parcela_lugo_y_tenerife(refcat, fichero, area, respx_mock):
    respx_mock.get(url__startswith=URL_CATASTRO_POR_DEFECTO, params={"refcat": refcat}).mock(
        return_value=httpx.Response(200, content=_bytes(fichero))
    )
    resultado = consultar_parcela(refcat)
    assert resultado.estado == OK
    (parcela,) = resultado.parcelas
    assert (parcela.refcat, parcela.area_catastro_m2) == (refcat, area)


def test_t2_09_parcela_inexistente_es_fallida_con_motivo_claro_d2_06(respx_mock):
    respx_mock.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
        return_value=httpx.Response(200, content=_bytes("parcela_inexistente.xml"))
    )
    resultado = consultar_parcela("00000A00000000")
    assert resultado.estado == FALLIDA
    assert resultado.motivo == "No existe ninguna parcela con la referencia catastral 00000A00000000."
    assert "No se ha encontrado la parcela" in resultado.detalle


def test_t2_09_refcat_mal_escrita_no_llega_a_pedirse():
    with respx.mock(assert_all_called=False) as router:
        with pytest.raises(ReferenciaNoValida):
            consultar_parcela("27023A14100219&bbox=1")
        assert not router.calls


@pytest.mark.parametrize(
    "error",
    [
        httpx.ReadTimeout("tiempo agotado"),
        httpx.ConnectTimeout("tiempo agotado al conectar"),
        httpx.ConnectError("conexión rechazada"),
        httpx.ReadError("conexión cortada"),
        httpx.RemoteProtocolError("el servidor cerró la conexión"),
    ],
)
def test_t2_10_errores_de_red_son_fallida_sin_lanzar(error):
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(side_effect=error)
        resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.estado == FALLIDA
    _motivo_llano(resultado.motivo)
    assert type(error).__name__ in resultado.detalle


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("conexión rechazada"), httpx.ReadError("conexión cortada")]
)
def test_t2_10_sin_conexion_lo_dice_en_el_motivo(error):
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(side_effect=error)
        resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.motivo.startswith("No se ha podido conectar con el Catastro")


def test_t2_10_el_timeout_se_menciona_en_el_motivo():
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
            side_effect=httpx.ReadTimeout("tiempo agotado")
        )
        resultado = consultar_bbox(_finca_pinarejos())
    assert "tardado demasiado" in resultado.motivo and "30 s" in resultado.motivo


@pytest.mark.parametrize("status", [500, 503])
def test_t2_10_http_5xx_de_red_es_fallida(status):
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
            return_value=httpx.Response(status, content=_bytes("bbox_mar.xml"))
        )
        resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.estado == FALLIDA
    assert resultado.detalle == f"HTTP {status}"


@pytest.mark.parametrize("url", ["no-es-una-url", "ftp://catastro.test/wfs", "http://"])
def test_t2_10_url_mal_configurada_es_fallida_y_no_se_pide_nada(monkeypatch, url):
    monkeypatch.setenv("CATASTRO_WFS_URL", url)
    with respx.mock(assert_all_called=False) as router:
        resultado = consultar_bbox(_finca_pinarejos())
        assert not router.calls
    assert resultado.estado == FALLIDA
    assert "CATASTRO_WFS_URL" in resultado.detalle
    _motivo_llano(resultado.motivo)


def test_t2_10_content_type_html_no_importa_si_el_cuerpo_es_correcto(respx_mock):
    """R2-05: el estado se decide por el contenido, no por las cabeceras."""
    respx_mock.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
        return_value=httpx.Response(
            200, content=_bytes("bbox_pinarejos.xml"), headers={"Content-Type": "text/html"}
        )
    )
    assert consultar_bbox(_finca_pinarejos()).estado == OK


# --- Redirecciones -----------------------------------------------------------


def test_redireccion_http_a_https_acaba_en_ok():
    with respx.mock(assert_all_mocked=True, assert_all_called=True) as router:
        router.get(url__startswith="http://ovc.catastro.meh.es/").mock(
            return_value=httpx.Response(
                301, headers={"Location": URL_P01.replace("http://", "https://")}
            )
        )
        destino = router.get(url__startswith="https://ovc.catastro.meh.es/").mock(
            return_value=httpx.Response(200, content=_bytes("bbox_pinarejos.xml"))
        )
        resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.estado == OK
    assert len(resultado.parcelas) == 19
    assert str(destino.calls.last.request.url) == URL_P01.replace("http://", "https://")


@pytest.mark.parametrize("saltos, estado", [(3, OK), (4, FALLIDA)])
def test_hasta_3_redirecciones(saltos, estado):
    """Con 3 saltos se llega; con 4, fallida (y sin lanzar)."""
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        for n in range(saltos):
            router.get(url__startswith=f"http://salto{n}.test/").mock(
                return_value=httpx.Response(301, headers={"Location": f"http://salto{n + 1}.test/wfs"})
            )
        router.get(url__startswith=f"http://salto{saltos}.test/").mock(
            return_value=httpx.Response(200, content=_bytes("bbox_pinarejos.xml"))
        )
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("CATASTRO_WFS_URL", "http://salto0.test/wfs")
            resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.estado == estado
    if estado == FALLIDA:
        assert "TooManyRedirects" in resultado.detalle
        _motivo_llano(resultado.motivo)


def test_redireccion_que_acaba_en_error_es_fallida():
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith="http://ovc.catastro.meh.es/").mock(
            return_value=httpx.Response(302, headers={"Location": "https://otro.test/wfs"})
        )
        router.get(url__startswith="https://otro.test/").mock(return_value=httpx.Response(503))
        resultado = consultar_bbox(_finca_pinarejos())
    assert resultado.estado == FALLIDA
    assert resultado.detalle == "HTTP 503"


# --- T2-15: timeout ----------------------------------------------------------


def _timeout_de_la_peticion(monkeypatch, valor):
    if valor is not None:
        monkeypatch.setenv("CATASTRO_TIMEOUT_S", valor)
    else:
        monkeypatch.delenv("CATASTRO_TIMEOUT_S", raising=False)
    vistos = []

    def responder(request):
        vistos.append(request.extensions["timeout"])
        return httpx.Response(200, content=_bytes("bbox_pinarejos.xml"))

    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(side_effect=responder)
        consultar_bbox(_finca_pinarejos())
    (timeout,) = vistos
    return timeout


def test_t2_15_timeout_por_defecto_30_s_en_todas_las_fases(monkeypatch):
    assert _timeout_de_la_peticion(monkeypatch, None) == {
        "connect": 30.0, "read": 30.0, "write": 30.0, "pool": 30.0
    }


def test_t2_15_timeout_configurable(monkeypatch):
    assert _timeout_de_la_peticion(monkeypatch, "5")["read"] == 5.0


@pytest.mark.parametrize("valor", ["abc", "0", "-3", "nan", "inf"])
def test_t2_15_timeout_mal_configurado_es_fallida_y_no_se_pide_nada(monkeypatch, valor):
    monkeypatch.setenv("CATASTRO_TIMEOUT_S", valor)
    with pytest.raises(ValueError):
        timeout_s()
    with respx.mock(assert_all_called=False) as router:
        resultado = consultar_bbox(_finca_pinarejos())
        assert not router.calls
    assert resultado.estado == FALLIDA
    assert "CATASTRO_TIMEOUT_S" in resultado.detalle
    _motivo_llano(resultado.motivo)


# --- T2-16: País Vasco y Navarra --------------------------------------------


@pytest.mark.parametrize("fichero", ["bbox_mar.xml", "bbox_pamplona.xml"])
def test_t2_16_vacio_en_pamplona_menciona_la_zona_foral(fichero):
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
            return_value=httpx.Response(200, content=_bytes(fichero))
        )
        pamplona = consultar_bbox(FINCA_PAMPLONA)
        cuenca = consultar_bbox(_finca_pinarejos())
    assert pamplona.estado == cuenca.estado == VACIO
    assert "País Vasco" in pamplona.motivo and "Navarra" in pamplona.motivo
    assert "Navarra" not in cuenca.motivo
    _motivo_llano(pamplona.motivo)


def test_t2_16_ok_en_zona_foral_sigue_siendo_ok():
    """La pista solo se añade a un vacio: un ok en esa zona no se toca."""
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
            return_value=httpx.Response(200, content=_bytes("bbox_pinarejos.xml"))
        )
        resultado = consultar_bbox(FINCA_PAMPLONA)
    assert resultado.estado == OK
    assert resultado.motivo is None
    assert len(resultado.parcelas) == 19


def test_t2_16_la_pista_foral_no_se_da_si_hay_fallo():
    with respx.mock(assert_all_mocked=True) as router:
        router.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(
            return_value=httpx.Response(200, content=_bytes("bbox_mal_formado.xml"))
        )
        resultado = consultar_bbox(FINCA_PAMPLONA)
    assert resultado.estado == FALLIDA
    assert "Navarra" not in resultado.motivo


@pytest.mark.parametrize(
    "lugar, lat, lon, foral",
    [
        ("Pamplona", 42.81, -1.64, True),
        ("Bilbao", 43.26, -2.93, True),
        ("Vitoria", 42.85, -2.67, True),
        ("Tudela", 42.06, -1.60, True),
        ("Cuenca (Pinarejos)", 40.25, -2.08, False),
        ("Madrid", 40.42, -3.70, False),
        ("Santander", 43.46, -3.80, False),
        ("Huesca", 42.14, -0.41, False),
    ],
)
def test_t2_16_posible_zona_foral(lugar, lat, lon, foral):
    assert posible_zona_foral((lat, lon, lat + 0.001, lon + 0.001)) is foral, lugar
