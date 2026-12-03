"""Tests de app/analisis.py (T2-17 a T2-20 de docs/PLAN_FASE2.md). Sin red: respx."""

from pathlib import Path

import httpx
import pytest
import shapely
from shapely.errors import GEOSException

import app.analisis as analisis
from app.analisis import analizar_catastro
from app.catastro import (
    FALLIDA,
    OK,
    ORIGEN_ANALISIS,
    ORIGEN_SERVICIO,
    URL_CATASTRO_POR_DEFECTO,
    VACIO,
    interpretar_respuesta,
)
from app.geo import ParcelaInvalida, preparar_finca

FIXTURES = Path(__file__).parent / "fixtures"

PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)

# Fincas en lon/lat sobre las parcelas reales de extracto_casos_especiales.xml.
# Toca 7341002WK7574S (no válida: «Ring Self-intersection»):
FINCA_SOBRE_NO_VALIDA = shapely.box(-2.0932, 40.2315, -2.0918, 40.2326)
# Toca solo 7445401WK7574N (no válida, resto degenerado de ~2 m con areaValue 0):
FINCA_SOBRE_AREA_CERO = shapely.box(-2.0900, 40.2378, -2.0893, 40.2385)
# Toca las dos no válidas: 7341002WK7574S (areaValue 2567) y 7445401WK7574N (0):
FINCA_SOBRE_LAS_DOS = shapely.box(-2.0932, 40.2315, -2.0893, 40.2385)
# Dentro de 16172A01000179 (válida, con hueco), lejos de las dos no válidas:
FINCA_LEJOS = shapely.box(-2.0600, 40.2745, -2.0580, 40.2760)


@pytest.fixture(autouse=True)
def _sin_variables(monkeypatch):
    monkeypatch.delenv("CATASTRO_WFS_URL", raising=False)
    monkeypatch.delenv("CATASTRO_TIMEOUT_S", raising=False)


def _responder(respx_mock, fichero=None, **kwargs):
    if fichero:
        kwargs["return_value"] = httpx.Response(200, content=(FIXTURES / fichero).read_bytes())
    respx_mock.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(**kwargs)


# --- T2-17 / T2-18: parcelas no válidas -------------------------------------


def test_t2_17_parcela_no_valida_que_toca_la_finca_da_fallida(respx_mock):
    _responder(respx_mock, "extracto_casos_especiales.xml")
    capa, cruce = analizar_catastro(FINCA_SOBRE_NO_VALIDA)
    assert capa.estado == FALLIDA
    assert cruce is None
    assert "7341002WK7574S" in capa.motivo
    assert "7445401WK7574N" not in capa.motivo  # esa no toca esta finca
    assert "Self-intersection" in capa.detalle
    assert "Self-intersection" not in capa.motivo  # el motivo es para el usuario
    assert capa.origen == ORIGEN_ANALISIS  # el Catastro respondió; falla el análisis


def test_t2_17b_parcela_no_valida_con_area_cero_que_toca_se_ignora(respx_mock):
    _responder(respx_mock, "extracto_casos_especiales.xml")
    assert FINCA_SOBRE_AREA_CERO.intersects(_parcela("7445401WK7574N").geometria)
    capa, cruce = analizar_catastro(FINCA_SOBRE_AREA_CERO)
    assert capa.estado == OK
    assert capa.origen is None
    assert "con superficie 0 en el Catastro (tocan la finca): 7445401WK7574N" in capa.detalle
    assert "7445401WK7574N" not in (capa.motivo or "")
    assert cruce is not None
    assert all(c.refcat != "7445401WK7574N" for c in cruce.cruces)


def test_t2_17c_con_area_mayor_que_cero_sigue_fallida_aunque_haya_otra_con_cero(respx_mock):
    _responder(respx_mock, "extracto_casos_especiales.xml")
    capa, cruce = analizar_catastro(FINCA_SOBRE_LAS_DOS)
    assert capa.estado == FALLIDA
    assert cruce is None
    assert capa.origen == ORIGEN_ANALISIS
    assert "7341002WK7574S" in capa.motivo
    assert "7445401WK7574N" not in capa.motivo


def _parcela(refcat):
    from app.catastro import leer_xml, parsear_parcelas

    cuerpo = (FIXTURES / "extracto_casos_especiales.xml").read_bytes()
    (parcela,) = [p for p in parsear_parcelas(leer_xml(cuerpo)) if p.refcat == refcat]
    assert parcela.area_catastro_m2 == (0 if refcat == "7445401WK7574N" else 2567)
    assert not parcela.valida
    return parcela


def test_t2_18_parcela_no_valida_que_no_toca_se_ignora(respx_mock):
    _responder(respx_mock, "extracto_casos_especiales.xml")
    capa, cruce = analizar_catastro(FINCA_LEJOS)
    assert capa.estado == OK
    assert capa.motivo is None
    assert "Ignoradas" in capa.detalle
    assert "7341002WK7574S" in capa.detalle and "7445401WK7574N" in capa.detalle
    assert [c.refcat for c in cruce.cruces] == ["16172A01000179"]
    assert cruce.cruces[0].pct_finca == pytest.approx(100, abs=0.01)


def test_t2_17_si_no_se_puede_saber_si_toca_se_considera_que_si(respx_mock, monkeypatch):
    """Si GEOS no puede evaluar intersects con la geometría no válida: fallida (prudente)."""
    _responder(respx_mock, "extracto_casos_especiales.xml")
    original = shapely.intersects

    def intersects(a, b):
        if not shapely.is_valid(b):
            raise GEOSException("TopologyException")
        return original(a, b)

    monkeypatch.setattr(analisis.shapely, "intersects", intersects)
    capa, cruce = analizar_catastro(FINCA_LEJOS)
    assert capa.estado == FALLIDA
    assert cruce is None


# --- T2-19: errores del cruce ------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [ParcelaInvalida("La parcela X no es válida"), GEOSException("TopologyException: ...")],
)
def test_t2_19_error_en_el_cruce_da_fallida_sin_lanzar(respx_mock, monkeypatch, error):
    _responder(respx_mock, "bbox_pinarejos.xml")

    def falla(*args, **kwargs):
        raise error

    monkeypatch.setattr(analisis, "cruzar_parcelas", falla)
    capa, cruce = analizar_catastro(preparar_finca(PINAREJOS_WKT, "EPSG:23030").geometria_etrs89)
    assert capa.estado == FALLIDA
    assert cruce is None
    assert type(error).__name__ in capa.detalle
    assert "Exception" not in capa.motivo
    assert capa.origen == ORIGEN_ANALISIS


# --- T2-20: Pinarejos --------------------------------------------------------


def test_t2_20_pinarejos_ok_y_los_porcentajes_cuadran(respx_mock):
    _responder(respx_mock, "bbox_pinarejos.xml")
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    capa, cruce = analizar_catastro(finca.geometria_etrs89)
    assert capa.estado == OK
    assert len(capa.parcelas) == 19
    assert cruce.cruces
    suma_pct = sum(c.pct_finca for c in cruce.cruces)
    # Lo que falte o sobre hasta el 100 % lo explica sin_cubrir_m2 (huecos o solapes).
    assert suma_pct + 100 * cruce.sin_cubrir_m2 / cruce.superficie_finca_m2 == pytest.approx(100)
    assert abs(cruce.sin_cubrir_m2) < 0.01 * cruce.superficie_finca_m2
    assert cruce.superficie_finca_m2 == pytest.approx(finca.area_geodesica_m2, rel=1e-6)


# --- Estados que no son ok pasan tal cual ------------------------------------


@pytest.mark.parametrize(
    "fichero, kwargs, estado",
    [
        ("bbox_mar.xml", {}, VACIO),
        (None, {"side_effect": httpx.ReadTimeout("tiempo agotado")}, FALLIDA),
    ],
)
def test_capa_vacia_o_fallida_no_cruza(respx_mock, monkeypatch, fichero, kwargs, estado):
    _responder(respx_mock, fichero, **kwargs)
    monkeypatch.setattr(analisis, "cruzar_parcelas", lambda *a: pytest.fail("no debe cruzar"))
    capa, cruce = analizar_catastro(FINCA_LEJOS)
    assert capa.estado == estado
    assert cruce is None
    # Un fallo del servicio se distingue de uno del análisis.
    assert capa.origen == (ORIGEN_SERVICIO if estado == FALLIDA else None)


def test_ok_sin_ninguna_parcela_dentro_lo_explica_en_el_motivo(respx_mock):
    """Finca en un hueco entre parcelas: capa ok, cruce vacío y motivo en lenguaje llano."""
    _responder(respx_mock, "extracto_casos_especiales.xml")
    # 16172A01000179 tiene un hueco: una finca pequeña en su interior no toca ninguna parcela.
    (hueco,) = [
        p.geometria.interiors[0]
        for p in interpretar_respuesta(
            200, (FIXTURES / "extracto_casos_especiales.xml").read_bytes()
        ).parcelas
        if p.refcat == "16172A01000179"
    ]
    # Finca sintética del test: el hueco encogido ~0,5 m para que no toque su borde.
    finca = shapely.Polygon(hueco).buffer(-0.5e-5)
    capa, cruce = analizar_catastro(finca)
    assert capa.estado == OK
    assert cruce.cruces == []
    assert cruce.sin_cubrir_m2 == pytest.approx(cruce.superficie_finca_m2)
    assert capa.motivo.startswith("El Catastro tiene parcelas en los alrededores")


def test_ok_con_parcelas_dentro_no_lleva_motivo(respx_mock):
    _responder(respx_mock, "bbox_pinarejos.xml")
    capa, _ = analizar_catastro(preparar_finca(PINAREJOS_WKT, "EPSG:23030").geometria_etrs89)
    assert capa.motivo is None
