"""Los mensajes al usuario tratan de usted, en geo, catastro, analisis y api."""

import re

import httpx
import pytest
from fastapi.testclient import TestClient

import app.analisis as analisis
import app.api as api
import app.catastro as catastro
from app.geo import FincaInvalida, preparar_finca

# Imperativos y posesivos de tú que podrían colarse en un mensaje.
TUTEO = re.compile(
    r"\b(prueba|inténtalo|intenta|envía|avisa|revisa|corrige|comprueba|indica|"
    r"escribe|usa|tienes|puedes|debes|tu|tus|ti)\b",
    re.IGNORECASE,
)


def _sin_tuteo(mensaje: str) -> None:
    assert not TUTEO.search(mensaje), mensaje


def _constantes(modulo) -> list[str]:
    return [
        valor
        for nombre, valor in vars(modulo).items()
        if nombre.startswith(("MOTIVO_", "MENSAJE_")) and isinstance(valor, str)
    ]


@pytest.mark.parametrize("modulo", [catastro, analisis, api], ids=lambda m: m.__name__)
def test_constantes_de_mensajes_en_usted(modulo):
    mensajes = _constantes(modulo)
    assert mensajes
    for mensaje in mensajes:
        _sin_tuteo(mensaje)


@pytest.mark.parametrize(
    "wkt, crs",
    [
        ("POLYGON ((0 0, 1 0, 1 1, 0 0))", None),
        ("POLYGON ((0 0, 1 0, 1 1, 0 0))", "EPSG:999999"),
        ("POLYGON ((1 2, 3", "EPSG:23030"),
        ("POINT (578000 4456000)", "EPSG:23030"),
        (
            "POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, 578000 4456300, 578000 4456000))",
            "EPSG:23030",
        ),
        ("POLYGON ((2 48, 2.1 48, 2.1 48.1, 2 48))", "EPSG:4326"),
        (None, "EPSG:23030"),
    ],
)
def test_motivos_de_geo_en_usted(wkt, crs):
    with pytest.raises(FincaInvalida) as error:
        preparar_finca(wkt, crs)
    for motivo in error.value.motivos:
        _sin_tuteo(motivo)


@pytest.mark.parametrize(
    "contenido",
    [b"no es json", b"", b"[1]", b'{"nombre": 1, "geometria": 2, "crs": 3}'],
)
def test_mensajes_de_validacion_de_la_api_en_usted(contenido):
    cliente = TestClient(api.crear_app())
    r = cliente.post("/fincas", content=contenido, headers={"Content-Type": "application/json"})
    _sin_tuteo(r.json()["detail"])
    _sin_tuteo(cliente.delete("/fincas").json()["detail"])
    _sin_tuteo(cliente.get("/fincas/999").json()["detail"])


def test_motivo_de_timeout_en_usted(respx_mock, monkeypatch):
    monkeypatch.delenv("CATASTRO_WFS_URL", raising=False)
    respx_mock.get(url__startswith=catastro.URL_CATASTRO_POR_DEFECTO).mock(
        side_effect=httpx.ReadTimeout("tiempo agotado")
    )
    resultado = catastro.consultar_parcela("27023A14100219")
    assert "tardado demasiado" in resultado.motivo
    _sin_tuteo(resultado.motivo)


def test_el_detector_encuentra_el_tuteo():
    """Control: el test no pasa por casualidad."""
    for mensaje in ("Prueba más tarde.", "Avisa al administrador.", "Revisa tu finca."):
        assert TUTEO.search(mensaje)
