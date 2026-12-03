"""Tests de app/catastro.py. Los T2-xx son los de docs/PLAN_FASE2.md.

Ninguno usa la red. Cubren, por ahora, la construcción de las peticiones
(commit 4) y la lectura del GML con las respuestas reales guardadas en
tests/fixtures (commit 5).
"""

import re
from pathlib import Path

import pytest
import shapely
from lxml import etree

from app.catastro import (
    URL_CATASTRO_POR_DEFECTO,
    GMLIlegible,
    ReferenciaNoValida,
    _parser_xml_seguro,
    leer_xml,
    parametros_bbox,
    parametros_parcela,
    parsear_parcelas,
    poslist_a_coordenadas,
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
