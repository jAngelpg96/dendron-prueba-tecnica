"""Tests de backend/app/geo.py. Los identificadores T-xx son los de docs/PLAN_FASE1.md."""

import pytest
import shapely
import shapely.validation
from shapely.geometry.base import BaseGeometry

from app.geo import FincaInvalida, parse_crs, parse_wkt, validar_entrada, validar_geometria

PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)
FINCA_DUDOSA_WKT = (
    "POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, 578000 4456300, 578000 4456000))"
)


# --- Caso válido de referencia ---------------------------------------------


def test_pinarejos_en_ed50_es_una_entrada_valida():
    entrada = validar_entrada(PINAREJOS_WKT, "EPSG:23030")
    assert entrada.geometria.geom_type == "Polygon"
    assert entrada.crs.to_epsg() == 23030


# --- T-01: sin CRS ----------------------------------------------------------


@pytest.mark.parametrize("crs", [None, "", "   "])
def test_t01_sin_crs_se_rechaza(crs):
    with pytest.raises(FincaInvalida) as error:
        parse_crs(crs)
    assert "Falta el sistema de coordenadas" in str(error.value)


# --- T-02: CRS desconocido --------------------------------------------------


@pytest.mark.parametrize("crs", ["EPSG:999999", "patata"])
def test_t02_crs_desconocido_se_rechaza(crs):
    with pytest.raises(FincaInvalida) as error:
        parse_crs(crs)
    mensaje = str(error.value)
    assert "desconocido" in mensaje
    assert "Internal Proj Error" not in mensaje


# --- T-04: WKT mal formado, no poligonal, vacío o con anillos incorrectos ---


@pytest.mark.parametrize(
    "wkt",
    [
        pytest.param("POLYGON ((1 2, 3", id="cortado"),
        pytest.param("hola", id="texto"),
        pytest.param("", id="vacio"),
        pytest.param("POINT (1 2)", id="punto"),
        pytest.param("LINESTRING (0 0, 1 1)", id="linea"),
        pytest.param("POLYGON EMPTY", id="poligono-vacio"),
        pytest.param("POLYGON ((0 0, 1 0, 1 1, 0 0.5))", id="anillo-sin-cerrar"),
        pytest.param("POLYGON ((0 0, 1 0, 0 0))", id="menos-de-4-puntos"),
    ],
)
def test_t04_geometria_de_entrada_incorrecta_se_rechaza(wkt):
    with pytest.raises(FincaInvalida) as error:
        validar_entrada(wkt, "EPSG:25830")
    mensaje = str(error.value)
    # Mensaje para personas: sin el texto en crudo de GEOS.
    for tecnicismo in ("ParseException", "IllegalArgumentException", "GEOS", "Traceback",
                       "detalle técnico"):
        assert tecnicismo not in mensaje


def test_t04_mensaje_del_tipo_recibido():
    with pytest.raises(FincaInvalida) as error:
        parse_wkt("POINT (1 2)")
    assert "tiene que ser un polígono" in str(error.value)
    assert "un punto" in str(error.value)


# --- T-07 / T-08 / T-09: la finca dudosa del enunciado -----------------------


def test_t07_finca_dudosa_se_rechaza_explicando_la_autointerseccion():
    with pytest.raises(FincaInvalida) as error:
        validar_entrada(FINCA_DUDOSA_WKT, "EPSG:23030")
    assert error.value.motivos == [
        "La geometría no es válida: el límite se cruza consigo mismo en el punto "
        "(578150, 4456150). Corrija el límite de la finca; no se repara automáticamente."
    ]


def test_t08_la_finca_dudosa_no_se_repara(monkeypatch):
    def prohibido(*args, **kwargs):
        raise AssertionError("No se puede reparar la geometría (buffer/make_valid)")

    monkeypatch.setattr(shapely, "make_valid", prohibido)
    monkeypatch.setattr(shapely.validation, "make_valid", prohibido)
    monkeypatch.setattr(shapely, "buffer", prohibido)
    monkeypatch.setattr(BaseGeometry, "buffer", prohibido)

    geometria = shapely.from_wkt(FINCA_DUDOSA_WKT)
    copia = shapely.from_wkt(FINCA_DUDOSA_WKT)
    with pytest.raises(FincaInvalida):
        validar_geometria(geometria)
    with pytest.raises(FincaInvalida):
        validar_entrada(FINCA_DUDOSA_WKT, "EPSG:23030")
    # La geometría sigue exactamente igual (y su área en el plano sigue siendo 0).
    assert geometria.equals_exact(copia, tolerance=0)
    assert geometria.area == 0.0


def test_t09_finca_dudosa_sin_crs_da_los_dos_motivos():
    with pytest.raises(FincaInvalida) as error:
        validar_entrada(FINCA_DUDOSA_WKT, None)
    motivos = error.value.motivos
    assert len(motivos) == 2
    assert motivos[0].startswith("Falta el sistema de coordenadas")
    assert "se cruza consigo mismo" in motivos[1]
