"""Tests del comando de la Parte A (scripts/parte_a.py) en modo --offline. Sin red."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import parte_a  # noqa: E402

from app.catastro import VACIO, ResultadoCapa  # noqa: E402


@pytest.fixture
def resultados(tmp_path):
    salida = tmp_path / "resultados.json"
    assert parte_a.main(["--offline", "--salida", str(salida)]) == 0
    return json.loads(salida.read_text(encoding="utf-8"))


def test_formato_exacto_del_enunciado(resultados):
    assert list(resultados) == ["superficie_ha", "parcelas", "otras_parcelas", "finca_dudosa"]
    assert all(
        list(p) == ["refcat", "ha_dentro", "pct_finca", "pct_parcela"] for p in resultados["parcelas"]
    )
    assert list(resultados["otras_parcelas"]) == ["27023A14100219", "38043A01700438"]
    assert all(
        list(v) == ["superficie_calculada_m2", "superficie_catastro_m2"]
        for v in resultados["otras_parcelas"].values()
    )
    assert list(resultados["finca_dudosa"]) == ["aceptada", "superficie_ha", "motivo"]


def test_las_sumas_cuadran_con_la_superficie(resultados):
    """Con los valores ya redondeados: tolerancia de medio redondeo por parcela."""
    n = len(resultados["parcelas"])
    assert sum(p["pct_finca"] for p in resultados["parcelas"]) == pytest.approx(100, abs=0.005 * n)
    assert sum(p["ha_dentro"] for p in resultados["parcelas"]) == pytest.approx(
        resultados["superficie_ha"], abs=0.00005 * n
    )


def test_areavalue_es_el_del_xml(resultados):
    otras = resultados["otras_parcelas"]
    assert otras["27023A14100219"]["superficie_catastro_m2"] == 18409
    assert otras["38043A01700438"]["superficie_catastro_m2"] == 1944084


def test_finca_dudosa_rechazada_por_los_dos_motivos(resultados):
    dudosa = resultados["finca_dudosa"]
    assert dudosa["aceptada"] is False and dudosa["superficie_ha"] is None
    assert "sistema de coordenadas" in dudosa["motivo"]
    assert "se cruza consigo mismo" in dudosa["motivo"]


def test_si_el_catastro_no_da_ok_no_escribe_nada(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        parte_a, "interpretar_respuesta", lambda *a: ResultadoCapa(VACIO, "Sin parcelas.")
    )
    salida = tmp_path / "resultados.json"
    assert parte_a.main(["--offline", "--salida", str(salida)]) == 1
    assert not salida.exists()
    assert "vacio" in capsys.readouterr().err


def test_no_falla_con_una_consola_que_no_es_utf8(tmp_path):
    """En Windows, con la salida redirigida, la consola usa cp1252 y no tiene «→»."""
    import os
    import subprocess

    entorno = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    salida = tmp_path / "resultados.json"
    proceso = subprocess.run(
        [sys.executable, str(Path(parte_a.__file__)), "--offline", "--salida", str(salida)],
        capture_output=True,
        env=entorno,
        check=False,
    )
    assert proceso.returncode == 0, proceso.stderr.decode("utf-8", "replace")
    assert "→" in proceso.stdout.decode("utf-8")
    assert salida.exists()
