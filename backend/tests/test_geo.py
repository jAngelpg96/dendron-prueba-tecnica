"""Tests de backend/app/geo.py. Los identificadores T-xx son los de docs/PLAN_FASE1.md."""

import math
import subprocess
import sys
from pathlib import Path

import pytest
import shapely
import shapely.validation
from pyproj import CRS, Transformer
from pyproj.transformer import TransformerGroup
from shapely.geometry.base import BaseGeometry

from app.geo import (
    FincaInvalida,
    a_etrs89,
    parse_crs,
    parse_wkt,
    validar_entrada,
    validar_geometria,
)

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


# --- T-13 a T-18: transformación a ETRS89 ----------------------------------

VERTICE_PINAREJOS = (577778.48, 4455865.50)  # primer vértice, en ED50 / UTM 30
ETRS89_A_UTM30 = Transformer.from_crs("EPSG:4258", "EPSG:25830", always_xy=True)


def _pinarejos_etrs89():
    entrada = validar_entrada(PINAREJOS_WKT, "EPSG:23030")
    return a_etrs89(entrada.geometria, entrada.crs)


def _primer_vertice(geometria):
    return tuple(shapely.get_coordinates(geometria)[0])


def test_t13_pinarejos_se_desplaza_unos_235_m_al_pasar_a_etrs89():
    lon, lat = _primer_vertice(_pinarejos_etrs89().geometria)
    x, y = ETRS89_A_UTM30.transform(lon, lat)
    desplazamiento = math.hypot(x - VERTICE_PINAREJOS[0], y - VERTICE_PINAREJOS[1])
    assert 230 < desplazamiento < 240


def test_t14_se_usa_la_rejilla_del_ign_y_nunca_la_ballpark():
    resultado = _pinarejos_etrs89()
    assert "ED50 to ETRS89 (12)" in resultado.operacion
    assert "Ballpark" not in resultado.operacion
    assert resultado.precision_m == 0.2


def test_t15_rejilla_y_helmert_7_difieren_menos_de_2_m():
    lon, lat = _primer_vertice(_pinarejos_etrs89().geometria)
    helmert_7 = next(
        t
        for t in TransformerGroup("EPSG:23030", "EPSG:4258", always_xy=True).transformers
        if "ED50 to ETRS89 (7)" in t.description
    )
    lon_h, lat_h = helmert_7.transform(*VERTICE_PINAREJOS)
    x, y = ETRS89_A_UTM30.transform(lon, lat)
    x_h, y_h = ETRS89_A_UTM30.transform(lon_h, lat_h)
    assert 0 < math.hypot(x - x_h, y - y_h) < 2


def test_t16_sin_la_rejilla_falla_en_vez_de_usar_otra_peor():
    # En otro proceso, para que PROJ no tenga ya cargada la rejilla: se anula
    # append_data_dir antes de importar app.geo y se transforma Pinarejos.
    codigo = (
        "import pyproj.datadir\n"
        "pyproj.datadir.append_data_dir = lambda *a, **k: None\n"
        "from app.geo import RejillaNoDisponible, a_etrs89, validar_entrada\n"
        f"e = validar_entrada({PINAREJOS_WKT!r}, 'EPSG:23030')\n"
        "try:\n"
        "    a_etrs89(e.geometria, e.crs)\n"
        "except RejillaNoDisponible:\n"
        "    print('REJILLA_NO_DISPONIBLE')\n"
        "else:\n"
        "    print('TRANSFORMADO_SIN_REJILLA')\n"
    )
    backend = Path(__file__).resolve().parents[1]
    salida = subprocess.run(
        [sys.executable, "-c", codigo], cwd=backend, capture_output=True, text=True, check=True
    )
    assert salida.stdout.strip() == "REJILLA_NO_DISPONIBLE"


def test_t17_ed50_en_canarias_se_rechaza_porque_no_hay_transformacion_precisa():
    # Cuadrado de 100 m en Tenerife, en ED50 / UTM 28 (EPSG:23028).
    wkt = "POLYGON ((370000 3140000, 370100 3140000, 370100 3140100, 370000 3140100, 370000 3140000))"
    entrada = validar_entrada(wkt, "EPSG:23028")
    with pytest.raises(FincaInvalida) as error:
        a_etrs89(entrada.geometria, entrada.crs)
    assert "No hay una transformación precisa" in str(error.value)


def _cuadrado_en_tenerife(crs: str) -> str:
    # Cuadrado en Tenerife (lon -16,40, lat 28,44) escrito en `crs`.
    x, y = Transformer.from_crs("EPSG:4258", crs, always_xy=True).transform(-16.40, 28.44)
    lado = 0.001 if CRS.from_user_input(crs).is_geographic else 100
    return f"POLYGON (({x} {y}, {x + lado} {y}, {x + lado} {y + lado}, {x} {y + lado}, {x} {y}))"


@pytest.mark.parametrize(
    ("crs", "nombre"),
    [
        ("EPSG:4326", "WGS 84 (EPSG:4326)"),
        ("EPSG:32628", "WGS 84 (EPSG:4326)"),
        ("EPSG:4081", "REGCAN95 (EPSG:4081)"),
        ("EPSG:4083", "REGCAN95 (EPSG:4081)"),
    ],
)
def test_t17b_en_canarias_wgs84_y_regcan95_se_toman_como_etrs89(crs, nombre):
    entrada = validar_entrada(_cuadrado_en_tenerife(crs), crs)
    resultado = a_etrs89(entrada.geometria, entrada.crs)
    assert f"transformación nula: {nombre} se toma como ETRS89 en Canarias" in resultado.operacion
    assert resultado.precision_m == 1.0
    # Transformación nula: el vértice queda donde estaba (salvo la proyección inversa).
    lon, lat = _primer_vertice(resultado.geometria)
    assert lon == pytest.approx(-16.40, abs=1e-9) and lat == pytest.approx(28.44, abs=1e-9)


@pytest.mark.parametrize("crs", ["EPSG:4258", "EPSG:25828"])
def test_t17c_etrs89_en_canarias_se_acepta_sin_cambio_de_sistema(crs):
    entrada = validar_entrada(_cuadrado_en_tenerife(crs), crs)
    resultado = a_etrs89(entrada.geometria, entrada.crs)
    assert "sin cambio de sistema geodésico" in resultado.operacion
    assert resultado.precision_m == 0.0


def test_t18_el_resultado_es_lon_lat_y_no_lat_lon():
    # Si se intercambiaran los ejes, x valdría ~40,2 e y ~-2,1.
    lon, lat = _primer_vertice(_pinarejos_etrs89().geometria)
    assert lon == pytest.approx(-2.0868, abs=1e-3)
    assert lat == pytest.approx(40.2478, abs=1e-3)


def test_t36_finca_en_etrs89_utm_30_no_pasa_por_la_rejilla():
    entrada = validar_entrada(PINAREJOS_WKT, "EPSG:25830")
    resultado = a_etrs89(entrada.geometria, entrada.crs)
    assert "ED50" not in resultado.operacion
    assert "SPED2ETV2" not in resultado.operacion
    assert resultado.operacion.startswith("Inverse of UTM zone 30N")
    # Ida y vuelta: sin cambio de datum, el vértice vuelve al mismo sitio.
    x, y = ETRS89_A_UTM30.transform(*_primer_vertice(resultado.geometria))
    assert math.hypot(x - VERTICE_PINAREJOS[0], y - VERTICE_PINAREJOS[1]) < 1e-6


def test_t37_finca_en_wgs84_no_pasa_por_la_rejilla():
    wkt = "POLYGON ((-2.087 40.247, -2.082 40.247, -2.082 40.250, -2.087 40.250, -2.087 40.247))"
    entrada = validar_entrada(wkt, "EPSG:4326")
    resultado = a_etrs89(entrada.geometria, entrada.crs)
    assert "ETRS89 to WGS 84 (1)" in resultado.operacion
    assert "ED50" not in resultado.operacion
    # Esa operación es nula: las coordenadas no cambian.
    assert resultado.geometria.equals_exact(entrada.geometria, tolerance=1e-12)


def test_t38_coordenadas_sin_sentido_para_el_crs_se_rechazan():
    # Coordenadas UTM declaradas como grados: latitud imposible.
    entrada = validar_entrada(PINAREJOS_WKT, "EPSG:4258")
    with pytest.raises(FincaInvalida) as error:
        a_etrs89(entrada.geometria, entrada.crs)
    assert "no tienen sentido" in str(error.value)



# --- T-39 a T-41: elección explícita de la operación ------------------------


def test_t39_la_operacion_se_elige_con_el_area_de_interes_de_la_finca(monkeypatch):
    # Espía sobre TransformerGroup: falla si se llama sin área de interés o con
    # una que no cubre la finca (p. ej. si alguien quita area_of_interest).
    import app.geo as geo

    llamadas = []
    original = geo.TransformerGroup

    def espia(*args, **kwargs):
        llamadas.append(kwargs.get("area_of_interest"))
        return original(*args, **kwargs)

    monkeypatch.setattr(geo, "TransformerGroup", espia)
    geo._transformador.cache_clear()  # que no use una operación ya elegida antes

    resultado = _pinarejos_etrs89()

    assert llamadas, "No se ha consultado TransformerGroup"
    for aoi in llamadas:
        assert aoi is not None, "Se ha elegido la operación sin área de interés"
        oeste, sur, este, norte = resultado.geometria.bounds
        assert aoi.west_lon_degree <= oeste and aoi.south_lat_degree <= sur
        assert aoi.east_lon_degree >= este and aoi.north_lat_degree >= norte
    with pytest.raises(ValueError):
        geo.transformador_a_etrs89(validar_entrada(PINAREJOS_WKT, "EPSG:23030").crs, None)


def test_t40_la_eleccion_no_depende_del_orden_de_la_lista():
    from app.geo import _elegir_operacion

    # Sin área de interés, PROJ pone primero la (10) de Francia (8 m de desvío).
    sin_aoi = TransformerGroup(
        "EPSG:23030", "EPSG:4258", always_xy=True, allow_ballpark=False
    ).transformers
    assert "ED50 to ETRS89 (10)" in sin_aoi[0].description
    zona_pinarejos = (-2.095, 40.24, -2.075, 40.26)
    for orden in (sin_aoi, list(reversed(sin_aoi))):
        elegida = _elegir_operacion(orden, zona_pinarejos, cambia_datum=True)
        assert "ED50 to ETRS89 (12)" in elegida.description
    # Si ninguna operación cubre la zona (Canarias), no se elige ninguna.
    assert _elegir_operacion(sin_aoi, (-16.6, 28.2, -16.4, 28.4), cambia_datum=True) is None


@pytest.mark.parametrize(
    ("crs", "operacion_esperada"),
    [
        ("EPSG:23030", "ED50 to ETRS89 (12)"),  # fuera de su huso, con cambio de datum
        ("EPSG:25830", "Inverse of UTM zone 30N"),  # fuera de su huso, conversión exacta
    ],
)
def test_t41_finca_de_lugo_escrita_en_huso_30(crs, operacion_esperada):
    # Cuadrado de ~100 m en Lugo (lon ≈ -7,55, huso 29) expresado en huso 30.
    x, y = Transformer.from_crs("EPSG:4258", crs, always_xy=True).transform(-7.55, 43.0)
    wkt = f"POLYGON (({x} {y}, {x + 100} {y}, {x + 100} {y + 100}, {x} {y + 100}, {x} {y}))"
    entrada = validar_entrada(wkt, crs)
    resultado = a_etrs89(entrada.geometria, entrada.crs)
    assert operacion_esperada in resultado.operacion
    lon, lat = _primer_vertice(resultado.geometria)
    assert lon == pytest.approx(-7.55, abs=0.01) and lat == pytest.approx(43.0, abs=0.01)


def test_t42_ed50_en_melilla_se_rechaza_por_falta_de_cobertura_de_la_rejilla():
    # El ámbito EPSG de la (12) incluye Melilla, pero la rejilla del IGN no tiene
    # datos allí (devuelve inf). No es que falte la rejilla: es falta de cobertura.
    x, y = Transformer.from_crs("EPSG:4230", "EPSG:23030", always_xy=True).transform(-2.94, 35.29)
    wkt = f"POLYGON (({x} {y}, {x + 100} {y}, {x + 100} {y + 100}, {x} {y + 100}, {x} {y}))"
    entrada = validar_entrada(wkt, "EPSG:23030")
    with pytest.raises(FincaInvalida) as error:
        a_etrs89(entrada.geometria, entrada.crs)
    mensaje = str(error.value)
    assert "fuera de la zona que cubre la transformación oficial ED50→ETRS89" in mensaje
    assert "rejilla" not in mensaje.lower()
    assert "no tienen sentido" not in mensaje
