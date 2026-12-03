"""Tests del contrato de la API. Sin red (respx) y sin base de datos (repositorio en memoria)."""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import app.api as api
from app.api import crear_app
from app.catastro import URL_CATASTRO_POR_DEFECTO
from app.repositorio import RepositorioMemoria

FIXTURES = Path(__file__).parent / "fixtures"
RAIZ = Path(__file__).resolve().parents[2]

PINAREJOS = {
    "nombre": "Los Pinarejos",
    "geometria": (
        "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
        "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
    ),
    "crs": "EPSG:23030",
}

CLAVES_FINCA = {"id", "nombre", "superficie_ha", "parcelas", "capas"}
CLAVES_PARCELA = {"refcat", "ha_dentro", "pct_finca", "pct_parcela"}
CLAVES_CAPA = {"capa", "estado", "motivo"}


@pytest.fixture(autouse=True)
def _sin_variables(monkeypatch):
    monkeypatch.delenv("CATASTRO_WFS_URL", raising=False)
    monkeypatch.delenv("CATASTRO_TIMEOUT_S", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)


@pytest.fixture
def cliente():
    return TestClient(crear_app(RepositorioMemoria()), raise_server_exceptions=False)


def _catastro(respx_mock, fichero=None, **kwargs):
    if fichero:
        kwargs["return_value"] = httpx.Response(200, content=(FIXTURES / fichero).read_bytes())
    return respx_mock.get(url__startswith=URL_CATASTRO_POR_DEFECTO).mock(**kwargs)


def _comprobar_detail_legible(respuesta):
    assert 400 <= respuesta.status_code < 500
    cuerpo = respuesta.json()
    assert set(cuerpo) == {"detail"}
    assert isinstance(cuerpo["detail"], str) and cuerpo["detail"]
    for tecnico in ("Traceback", "Field required", "Unprocessable", "Not Found", "loc", "{"):
        assert tecnico not in cuerpo["detail"], cuerpo["detail"]


# --- POST /fincas: caso correcto ---------------------------------------------


def test_post_pinarejos_cumple_el_contrato(cliente, respx_mock):
    _catastro(respx_mock, "bbox_pinarejos.xml")
    r = cliente.post("/fincas", json=PINAREJOS)
    assert r.status_code == 201
    finca = r.json()
    assert CLAVES_FINCA <= set(finca)
    assert isinstance(finca["id"], int)
    assert finca["nombre"] == "Los Pinarejos"
    assert all(CLAVES_PARCELA <= set(p) for p in finca["parcelas"])
    assert finca["capas"] == [
        {"capa": "catastro", "estado": "ok", "motivo": None, "detalle": "19 parcelas", "origen": None}
    ]


def test_post_pinarejos_da_lo_mismo_que_la_parte_a(cliente, respx_mock):
    _catastro(respx_mock, "bbox_pinarejos.xml")
    finca = cliente.post("/fincas", json=PINAREJOS).json()
    parte_a = json.loads((RAIZ / "resultados.json").read_text(encoding="utf-8"))
    assert finca["superficie_ha"] == parte_a["superficie_ha"]
    assert [{k: p[k] for k in CLAVES_PARCELA} for p in finca["parcelas"]] == parte_a["parcelas"]


def test_post_guarda_la_geometria_en_lon_lat_para_el_mapa(cliente, respx_mock):
    _catastro(respx_mock, "bbox_pinarejos.xml")
    finca = cliente.post("/fincas", json=PINAREJOS).json()
    assert finca["geojson"]["type"] == "Polygon"
    lon, lat = finca["geojson"]["coordinates"][0][0]
    assert -2.2 < lon < -2.0 and 40.2 < lat < 40.3
    for parcela in finca["parcelas"]:
        assert parcela["geojson"]["type"] in ("Polygon", "MultiPolygon")


# --- GET ---------------------------------------------------------------------


def test_get_lista_y_detalle(cliente, respx_mock):
    _catastro(respx_mock, "bbox_pinarejos.xml")
    creada = cliente.post("/fincas", json=PINAREJOS).json()
    otra = cliente.post("/fincas", json={**PINAREJOS, "nombre": "Otra"}).json()

    lista = cliente.get("/fincas")
    assert lista.status_code == 200
    assert lista.json() == [
        {"id": creada["id"], "nombre": "Los Pinarejos", "superficie_ha": creada["superficie_ha"]},
        {"id": otra["id"], "nombre": "Otra", "superficie_ha": otra["superficie_ha"]},
    ]

    detalle = cliente.get(f"/fincas/{creada['id']}")
    assert detalle.status_code == 200
    assert detalle.json() == creada


def test_get_lista_vacia(cliente):
    r = cliente.get("/fincas")
    assert r.status_code == 200 and r.json() == []


@pytest.mark.parametrize("id_finca", ["999", "abc", "0", "-1", "1.5"])
def test_get_finca_que_no_existe_da_404(cliente, id_finca):
    r = cliente.get(f"/fincas/{id_finca}")
    assert r.status_code == 404
    _comprobar_detail_legible(r)


# --- POST /fincas: entrada no válida → 4xx con {"detail": "texto"} -----------

GEOMETRIA = PINAREJOS["geometria"]
ENTRADAS_NO_VALIDAS = {
    "sin_crs": ({**PINAREJOS, "crs": None}, "sistema de coordenadas"),
    "sin_clave_crs": ({"nombre": "X", "geometria": GEOMETRIA}, "sistema de coordenadas"),
    "crs_desconocido": ({**PINAREJOS, "crs": "EPSG:999999"}, None),
    "wkt_mal_formado": ({**PINAREJOS, "geometria": "POLYGON ((1 2, 3"}, None),
    "no_poligono": ({**PINAREJOS, "geometria": "POINT (578000 4456000)"}, None),
    "se_corta_a_si_misma": (
        {
            **PINAREJOS,
            "geometria": "POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, "
            "578000 4456300, 578000 4456000))",
        },
        "se cruza consigo mismo",
    ),
    "fuera_de_espana": (
        {**PINAREJOS, "crs": "EPSG:4326", "geometria": "POLYGON ((2 48, 2.1 48, 2.1 48.1, 2 48))"},
        None,
    ),
    "sin_nombre": ({**PINAREJOS, "nombre": None}, "nombre"),
    "nombre_en_blanco": ({**PINAREJOS, "nombre": "   "}, "nombre"),
    "nombre_largo": ({**PINAREJOS, "nombre": "x" * 201}, "nombre"),
    "geometria_numero": ({**PINAREJOS, "geometria": 123}, "geometria"),
    "sin_geometria": ({"nombre": "X", "crs": "EPSG:23030"}, None),
}


@pytest.mark.parametrize("caso", ENTRADAS_NO_VALIDAS)
def test_post_entrada_no_valida_da_4xx_con_texto(cliente, respx_mock, caso):
    cuerpo, en_mensaje = ENTRADAS_NO_VALIDAS[caso]
    ruta = _catastro(respx_mock, "bbox_pinarejos.xml")
    respx_mock.assert_all_called = False
    r = cliente.post("/fincas", json=cuerpo)
    _comprobar_detail_legible(r)
    if en_mensaje:
        assert en_mensaje in r.json()["detail"]
    assert not ruta.called  # no se consulta al Catastro
    assert cliente.get("/fincas").json() == []  # no se guarda


def test_post_sin_crs_y_geometria_rota_da_todos_los_motivos(cliente):
    r = cliente.post(
        "/fincas", json={**ENTRADAS_NO_VALIDAS["se_corta_a_si_misma"][0], "crs": None, "nombre": ""}
    )
    detalle = r.json()["detail"]
    assert "nombre" in detalle and "sistema de coordenadas" in detalle and "se cruza" in detalle


@pytest.mark.parametrize(
    "contenido, cabeceras",
    [
        (b"esto no es json", {"Content-Type": "application/json"}),
        (b"", {"Content-Type": "application/json"}),
        (b'["una", "lista"]', {"Content-Type": "application/json"}),
        (b'"texto"', {"Content-Type": "application/json"}),
        (b"nombre=X", {"Content-Type": "application/x-www-form-urlencoded"}),
    ],
)
def test_post_cuerpo_que_no_es_un_objeto_json_da_4xx_con_texto(cliente, contenido, cabeceras):
    r = cliente.post("/fincas", content=contenido, headers=cabeceras)
    _comprobar_detail_legible(r)


def test_metodo_no_permitido_y_ruta_inexistente_dan_texto(cliente):
    _comprobar_detail_legible(cliente.delete("/fincas"))
    _comprobar_detail_legible(cliente.get("/no-existe"))


# --- Fallos del Catastro: la finca se guarda igual (201) ---------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {"side_effect": httpx.ReadTimeout("tiempo agotado")},
        {"side_effect": httpx.ConnectError("conexión rechazada")},
        {"return_value": httpx.Response(500, content=b"<html>Error</html>")},
        {"return_value": httpx.Response(200, content=b"no es xml")},
        {"return_value": httpx.Response(200, content=(FIXTURES / "bbox_mal_formado.xml").read_bytes())},
    ],
    ids=["timeout", "sin_conexion", "http_500", "no_xml", "exception_report"],
)
def test_fallo_del_catastro_guarda_la_finca_con_capa_fallida(cliente, respx_mock, kwargs):
    _catastro(respx_mock, **kwargs)
    r = cliente.post("/fincas", json=PINAREJOS)
    assert r.status_code == 201
    finca = r.json()
    assert finca["superficie_ha"] == 13.6089  # la superficie no depende del Catastro
    assert finca["parcelas"] == []
    (capa,) = finca["capas"]
    assert capa["capa"] == "catastro" and capa["estado"] == "fallida"
    assert isinstance(capa["motivo"], str) and capa["motivo"]
    assert capa["origen"] == "servicio"
    assert cliente.get(f"/fincas/{finca['id']}").json() == finca


def test_catastro_simulado_con_catastro_wfs_url(cliente, respx_mock, monkeypatch):
    """Como lo harán los revisores: CATASTRO_WFS_URL apuntando a un servidor que falla."""
    monkeypatch.setenv("CATASTRO_WFS_URL", "http://catastro-roto.test/wfs")
    respx_mock.get(host="catastro-roto.test").mock(return_value=httpx.Response(503))
    r = cliente.post("/fincas", json=PINAREJOS)
    assert r.status_code == 201
    assert r.json()["capas"][0]["estado"] == "fallida"


def test_catastro_vacio_guarda_la_finca_con_capa_vacio(cliente, respx_mock):
    _catastro(respx_mock, "bbox_mar.xml")
    r = cliente.post("/fincas", json=PINAREJOS)
    assert r.status_code == 201
    assert r.json()["capas"][0]["estado"] == "vacio"
    assert r.json()["parcelas"] == []


# --- Errores internos --------------------------------------------------------


def test_error_inesperado_da_500_sin_trazas(cliente, respx_mock, monkeypatch):
    def falla(*_):
        raise RuntimeError("detalle interno que no debe salir")

    monkeypatch.setattr(api, "analizar_catastro", falla)
    r = cliente.post("/fincas", json=PINAREJOS)
    assert r.status_code == 500
    assert r.json() == {"detail": api.MENSAJE_ERROR_INTERNO}


# --- CORS (el frontend llama a la API desde otro origen) ----------------------


def _preflight(cliente, origen):
    return cliente.options(
        "/fincas",
        headers={
            "Origin": origen,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )


def test_cors_permite_el_frontend_por_defecto(cliente):
    for origen in ("http://localhost:5173", "http://localhost:8080"):
        respuesta = _preflight(cliente, origen)
        assert respuesta.status_code == 200
        assert respuesta.headers["access-control-allow-origin"] == origen
    assert cliente.get("/fincas", headers={"Origin": "http://localhost:8080"}).headers[
        "access-control-allow-origin"
    ] == "http://localhost:8080"


def test_cors_rechaza_otros_origenes(cliente):
    respuesta = _preflight(cliente, "http://otro-sitio.example")
    assert "access-control-allow-origin" not in respuesta.headers


def test_cors_origins_configurable(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://fincas.example/ , http://localhost:3000")
    cliente = TestClient(crear_app(RepositorioMemoria()))
    assert _preflight(cliente, "https://fincas.example").headers[
        "access-control-allow-origin"
    ] == "https://fincas.example"
    assert "access-control-allow-origin" not in _preflight(cliente, "http://localhost:5173").headers


# --- Canarias: WGS 84 y REGCAN95 se toman como ETRS89 -------------------------


def _wkt_tenerife(crs: str) -> str:
    """La parcela 38043A01700438 de P-03 (ETRS89, lon/lat) escrita en `crs`.

    En EPSG:4326 son las mismas coordenadas (tomando WGS 84 = ETRS89); en
    EPSG:32628 se proyecta con la UTM 28 de WGS 84, que es exacta.
    """
    from pyproj import Transformer
    import shapely

    from app.catastro import leer_xml, parsear_parcelas

    xml = (FIXTURES / "parcela_38043A01700438.xml").read_bytes()
    (parcela,) = parsear_parcelas(leer_xml(xml))
    if crs == "EPSG:4326":
        return parcela.geometria.wkt
    utm = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    return shapely.transform(
        parcela.geometria, lambda x, y: utm.transform(x, y), interleaved=False
    ).wkt


@pytest.mark.parametrize("crs", ["EPSG:4326", "EPSG:32628"])
def test_finca_en_tenerife_en_wgs84_se_acepta_y_da_su_parcela(cliente, respx_mock, crs):
    _catastro(respx_mock, "parcela_38043A01700438.xml")
    respuesta = cliente.post(
        "/fincas", json={"nombre": "Tenerife", "geometria": _wkt_tenerife(crs), "crs": crs}
    )
    assert respuesta.status_code == 201, respuesta.text
    finca = respuesta.json()
    assert finca["capas"][0]["estado"] == "ok"
    assert finca["huso"] == 28
    assert "transformación nula: WGS 84 (EPSG:4326) se toma como ETRS89" in finca["transformacion"]
    (parcela,) = finca["parcelas"]
    assert parcela["refcat"] == "38043A01700438"
    assert parcela["pct_finca"] == pytest.approx(100, abs=0.01)
    assert parcela["pct_parcela"] == pytest.approx(100, abs=0.01)


def test_finca_en_canarias_en_ed50_se_rechaza(cliente, respx_mock):
    ruta = _catastro(respx_mock, "parcela_38043A01700438.xml")
    wkt = "POLYGON ((370000 3140000, 370100 3140000, 370100 3140100, 370000 3140100, 370000 3140000))"
    respuesta = cliente.post("/fincas", json={"nombre": "X", "geometria": wkt, "crs": "EPSG:23028"})
    assert respuesta.status_code == 422
    _comprobar_detail_legible(respuesta)
    assert "No hay una transformación precisa" in respuesta.json()["detail"]
    assert not ruta.called
