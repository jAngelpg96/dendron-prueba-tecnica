"""Tests del huso UTM y las superficies (commit 4). Los T-xx son los de docs/PLAN_FASE1.md."""

import pytest
import shapely
from pyproj import Transformer

from app.geo import (
    FincaInvalida,
    a_etrs89,
    area_geodesica_m2,
    area_utm_m2,
    huso_utm,
    preparar_finca,
    validar_entrada,
)

PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)


def _cuadrado_lonlat(lon: float, lat: float, lado: float = 0.01):
    """Cuadrado en lon/lat con esquina suroeste en (lon, lat)."""
    return shapely.box(lon, lat, lon + lado, lat + lado)


# --- T-10, T-11: MultiPolygon y huecos ----------------------------------------


def test_t10_multipolygon_suma_las_partes():
    a = _cuadrado_lonlat(-2.10, 40.20)
    b = _cuadrado_lonlat(-2.05, 40.20)
    multi = shapely.MultiPolygon([a, b])
    assert area_geodesica_m2(multi) == pytest.approx(area_geodesica_m2(a) + area_geodesica_m2(b))


@pytest.mark.parametrize("hueco_mismo_sentido", [False, True])
def test_t11_el_hueco_se_resta_sea_cual_sea_su_orientacion(hueco_mismo_sentido):
    exterior = [(-2.0, 40.0), (-1.99, 40.0), (-1.99, 40.01), (-2.0, 40.01), (-2.0, 40.0)]
    hueco = [(-1.997, 40.003), (-1.993, 40.003), (-1.993, 40.007), (-1.997, 40.007), (-1.997, 40.003)]
    if not hueco_mismo_sentido:
        hueco = hueco[::-1]
    con_hueco = shapely.Polygon(exterior, [hueco])
    assert con_hueco.is_valid
    esperado = area_geodesica_m2(shapely.Polygon(exterior)) - area_geodesica_m2(shapely.Polygon(hueco))
    assert area_geodesica_m2(con_hueco) == pytest.approx(esperado, rel=1e-12)


# --- T-12, T-21: fuera de España ------------------------------------------------


def test_t12_finca_en_paris_se_rechaza():
    with pytest.raises(FincaInvalida) as error:
        preparar_finca("POLYGON ((2.35 48.85, 2.36 48.85, 2.36 48.86, 2.35 48.86, 2.35 48.85))", "EPSG:4326")
    assert "fuera de España" in str(error.value)


def test_t21_finca_con_lat_y_lon_intercambiadas_se_rechaza():
    # Un cuadrado de Cuenca escrito como (lat, lon) en vez de (lon, lat).
    wkt = "POLYGON ((40.24 -2.09, 40.25 -2.09, 40.25 -2.08, 40.24 -2.08, 40.24 -2.09))"
    with pytest.raises(FincaInvalida) as error:
        preparar_finca(wkt, "EPSG:4258")
    assert "fuera de España" in str(error.value)


# --- T-22, T-23: huso por geometría ---------------------------------------------


@pytest.mark.parametrize(
    ("lugar", "lon", "lat", "huso"),
    [
        ("Cuenca", -2.09, 40.24, 30),
        ("Lugo", -7.55, 43.00, 29),
        ("Tenerife", -16.50, 28.30, 28),
        ("Mallorca", 2.95, 39.55, 31),
    ],
)
def test_t22_huso_segun_la_finca(lugar, lon, lat, huso):
    assert huso_utm(_cuadrado_lonlat(lon, lat)) == huso


def test_t23_huso_en_el_limite_de_6_oeste():
    # Centroide exactamente en lon -6,0 (valores exactos en binario): huso 30.
    cuadrado = shapely.box(-6.25, 41.0, -5.75, 41.5)
    assert cuadrado.centroid.x == -6.0
    assert huso_utm(cuadrado) == 30


# --- T-25 a T-27: superficies -----------------------------------------------------


@pytest.mark.parametrize(
    ("lon", "lat"),
    [(-2.09, 40.24), (-7.55, 43.00), (-16.50, 28.30), (2.95, 39.55)],
    ids=["Cuenca", "Lugo", "Tenerife", "Mallorca"],
)
def test_t25_utm_y_geodesica_casi_coinciden(lon, lat):
    cuadrado = _cuadrado_lonlat(lon, lat)
    geodesica = area_geodesica_m2(cuadrado)
    utm = area_utm_m2(cuadrado, huso_utm(cuadrado))
    assert abs(utm - geodesica) / geodesica < 0.001


def test_t25_pinarejos_utm_y_geodesica_casi_coinciden():
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    assert abs(finca.diferencia_utm_geodesica) < 0.001


def test_t26_cuadrado_de_1_km2_mide_1_km2():
    # 1 km × 1 km en ETRS89 / UTM 30, sobre el meridiano central (x = 500 000).
    a_lonlat = Transformer.from_crs("EPSG:25830", "EPSG:4258", always_xy=True)
    utm = shapely.box(500_000, 4_455_000, 501_000, 4_456_000)
    lonlat = shapely.transform(utm, lambda x, y: a_lonlat.transform(x, y), interleaved=False)
    assert area_geodesica_m2(lonlat) == pytest.approx(1_000_000, rel=0.001)


def test_t27_pinarejos_cerca_de_la_cuenta_a_mano():
    # 450 × 200 + 230 × 200 = 136 000 m² en el plano ED50 / UTM 30 (enunciado, E:82).
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    assert finca.area_geodesica_m2 == pytest.approx(136_000, rel=0.001)


# --- preparar_finca --------------------------------------------------------------


def test_preparar_finca_pinarejos():
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    assert finca.huso == 30
    assert "ED50 to ETRS89 (12)" in finca.operacion
    assert finca.superficie_ha == finca.area_geodesica_m2 / 10_000
    # La geometría que sale es la transformada (lon, lat), no la de entrada.
    entrada = validar_entrada(PINAREJOS_WKT, "EPSG:23030")
    esperada = a_etrs89(entrada.geometria, entrada.crs).geometria
    assert finca.geometria_etrs89.equals_exact(esperada, tolerance=0)


def test_preparar_finca_dudosa_se_rechaza_sin_superficie():
    wkt = "POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, 578000 4456300, 578000 4456000))"
    with pytest.raises(FincaInvalida):
        preparar_finca(wkt, "EPSG:23030")
