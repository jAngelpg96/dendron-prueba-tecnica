"""Tests del orden de ejes del Catastro y del cruce finca-parcelas (commit 5).

Los T-xx son los de docs/PLAN_FASE1.md. Las parcelas son sintéticas: se
definen en metros (ETRS89 / UTM 30) cerca de Pinarejos y se pasan a lon/lat
(EPSG:4258), que es como llegarán del Catastro una vez invertidos los ejes.
"""

import time

import pytest
import shapely

from app.geo import (
    ParcelaInvalida,
    a_utm,
    area_geodesica_lados_utm_m2,
    bbox_catastro,
    cruzar_parcelas,
    desde_utm,
    preparar_finca,
)

HUSO = 30
X0, Y0 = 577_669.0, 4_455_657.0  # cerca de Pinarejos, en ETRS89 / UTM 30

PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)


def _lonlat(geometria_local):
    """Geometría en metros relativa a (X0, Y0) → EPSG:4258 (lon, lat)."""
    utm = shapely.transform(geometria_local, lambda xy: xy + (X0, Y0))
    return desde_utm(utm, HUSO)


def _caja(xmin, ymin, xmax, ymax):
    return _lonlat(shapely.box(xmin, ymin, xmax, ymax))


def _area(geometria_lonlat):
    """Misma medida que usa cruzar_parcelas (geodésica con lados UTM densificados)."""
    return area_geodesica_lados_utm_m2(a_utm(geometria_lonlat, HUSO), HUSO)


def _comprobar_que_cuadra(resultado):
    """Suma de intersecciones frente a superficie, sin redondear.

    Relativa (< 1e-6, D-11) y absoluta (< 1e-6 ha = 0,01 m², A-1). La
    relativa sola no basta en fincas grandes: sin densificar, la finca de
    4,5 × 4 km se desviaba 0,44 m², que es solo 2,4e-8 relativo.
    """
    suma_ha = sum(c.ha_dentro for c in resultado.cruces)
    superficie_ha = resultado.superficie_finca_m2 / 10_000
    assert abs(suma_ha - superficie_ha) / superficie_ha < 1e-6
    assert abs(suma_ha - superficie_ha) < 1e-6


# Finca en L, como Pinarejos: 450 × 200 abajo y 230 × 200 arriba a la izquierda.
FINCA_L = _lonlat(
    shapely.Polygon([(0, 0), (450, 0), (450, 200), (230, 200), (230, 400), (0, 400)])
)
# A: entera dentro de la finca. B: la mitad izquierda, con A como hueco, y se
# sale de la finca. C: la mitad derecha (incluido el hueco de la L), se sale.
PARCELA_A = _caja(50, 50, 150, 150)
PARCELA_B = _lonlat(
    shapely.Polygon(
        [(-100, -100), (230, -100), (230, 500), (-100, 500)],
        [[(50, 50), (150, 50), (150, 150), (50, 150)]],
    )
)
PARCELA_C = _caja(230, -100, 600, 500)


# --- T-19: bbox para el Catastro, latitud primero ----------------------------


def test_t19_bbox_catastro_pone_la_latitud_primero():
    lat_min, lon_min, lat_max, lon_max = bbox_catastro(FINCA_L)
    assert 40.0 < lat_min < lat_max < 40.5
    assert -2.2 < lon_min < lon_max < -2.0


# --- T-28, T-29: lo que no entra en la finca se descarta ----------------------


def test_t28_parcela_en_el_bbox_que_no_toca_la_l_se_descarta():
    # En el hueco de la L: dentro del rectángulo de la finca, fuera del polígono.
    en_el_hueco = _caja(300, 250, 400, 350)
    assert en_el_hueco.intersects(shapely.box(*FINCA_L.bounds))
    resultado = cruzar_parcelas(FINCA_L, [("HUECO", en_el_hueco)])
    assert resultado.cruces == []


def test_t29_parcela_que_solo_comparte_un_borde_se_descarta():
    pegada = _caja(450, 0, 550, 200)
    resultado = cruzar_parcelas(FINCA_L, [("BORDE", pegada)])
    assert resultado.cruces == []


# --- T-30, T-31: finca cubierta por tres parcelas -------------------------------


def _cruce_abc():
    return cruzar_parcelas(FINCA_L, [("A", PARCELA_A), ("B", PARCELA_B), ("C", PARCELA_C)])


def test_t30_parcelas_que_cubren_la_finca_suman_su_superficie():
    resultado = _cruce_abc()
    assert [c.refcat for c in resultado.cruces] == ["A", "B", "C"]
    # Sin redondear, relativa (A-1, D-11).
    _comprobar_que_cuadra(resultado)
    assert abs(sum(c.pct_finca for c in resultado.cruces) - 100) < 1e-4


def test_t31_pct_parcela_es_sobre_la_parcela_entera():
    cruces = {c.refcat: c for c in _cruce_abc().cruces}
    assert cruces["A"].pct_parcela == pytest.approx(100, abs=1e-9)  # entera dentro
    assert cruces["C"].pct_parcela < 100
    assert cruces["C"].pct_parcela == pytest.approx(
        100 * cruces["C"].m2_dentro / _area(PARCELA_C), rel=1e-12
    )
    # pct_parcela no suma 100, pct_finca sí.
    assert sum(c.pct_parcela for c in cruces.values()) != pytest.approx(100)


# --- T-32: hueco entre parcelas ----------------------------------------------------


def test_t32_hueco_sin_parcela_se_detecta():
    resultado = cruzar_parcelas(FINCA_L, [("B", PARCELA_B), ("C", PARCELA_C)])
    assert sum(c.pct_finca for c in resultado.cruces) < 100
    # Lo que falta es exactamente la parcela A.
    assert resultado.sin_cubrir_m2 == pytest.approx(_area(PARCELA_A), rel=1e-6)


# --- T-34: Pinarejos real cubierta por parcelas sintéticas ---------------------------


def test_t34_pinarejos_cubierta_por_parcelas_sinteticas_cuadra_sin_redondear():
    finca = preparar_finca(PINAREJOS_WKT, "EPSG:23030")
    # Rejilla de parcelas de 200 m que cubre toda la finca y se sale de ella.
    # Empieza 200 m antes: el primer vértice de Pinarejos en ETRS89 queda ~1 cm
    # por debajo de Y0, y una rejilla que empezara en Y0 dejaría una franja sin
    # cubrir (~5 m²), que el cruce detecta como hueco.
    parcelas = [
        (f"P{i}{j}", _caja(i * 200, j * 200, (i + 1) * 200, (j + 1) * 200))
        for i in range(-1, 4)
        for j in range(-1, 4)
    ]
    assert shapely.union_all([p for _, p in parcelas]).contains(finca.geometria_etrs89), (
        "Las parcelas sintéticas no cubren toda la finca: el test estaría mal planteado"
    )
    resultado = cruzar_parcelas(finca.geometria_etrs89, parcelas)
    assert len(resultado.cruces) > 1
    assert resultado.superficie_finca_m2 == finca.area_geodesica_m2
    _comprobar_que_cuadra(resultado)


def test_t43_finca_grande_cubierta_por_parcelas_cuadra_sin_redondear():
    # Finca de 4,5 × 4 km (H-14: sin densificar, la suma se desviaba 0,44 m²),
    # cortada por una rejilla de parcelas de 2 km que la cubre entera.
    finca = _caja(0, 0, 4_500, 4_000)
    parcelas = [
        (f"G{i}{j}", _caja(i * 2_000, j * 2_000, (i + 1) * 2_000, (j + 1) * 2_000))
        for i in range(-1, 4)
        for j in range(-1, 3)
    ]
    assert shapely.union_all([p for _, p in parcelas]).contains(finca)
    inicio = time.perf_counter()
    resultado = cruzar_parcelas(finca, parcelas)
    duracion = time.perf_counter() - inicio
    _comprobar_que_cuadra(resultado)
    assert duracion < 5, f"El cruce de la finca grande ha tardado {duracion:.2f} s"


# --- Parcela no válida: no se repara --------------------------------------------------


def test_parcela_invalida_se_rechaza_sin_repararla():
    pajarita = _lonlat(shapely.Polygon([(0, 0), (100, 100), (100, 0), (0, 100)]))
    with pytest.raises(ParcelaInvalida) as error:
        cruzar_parcelas(FINCA_L, [("MALA", pajarita)])
    assert "MALA" in str(error.value)
