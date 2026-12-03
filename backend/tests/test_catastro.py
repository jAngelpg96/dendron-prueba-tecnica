"""Tests de app/catastro.py. Los T2-xx son los de docs/PLAN_FASE2.md.

Ninguno usa la red. Este fichero solo cubre, por ahora, la construcción de las
peticiones (commit 4): URL base, bbox y GetParcel.
"""

import pytest

from app.catastro import (
    URL_CATASTRO_POR_DEFECTO,
    ReferenciaNoValida,
    parametros_bbox,
    parametros_parcela,
    url_base,
    url_peticion,
)
from app.geo import bbox_catastro, preparar_finca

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
