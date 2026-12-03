"""Parte A: calcula las respuestas y escribe resultados.json.

Uso, desde la raíz del repositorio:

    python backend/scripts/parte_a.py              # consulta el Catastro real
    python backend/scripts/parte_a.py --offline    # usa las respuestas guardadas

Con --offline se leen las respuestas reales guardadas el 2026-12-03 en
backend/tests/fixtures (ver su README), para reproducir el resultado sin red.

resultados.json lleva exactamente el formato del enunciado. Las comprobaciones
(suma de porcentajes, UTM frente a geodésica, etc.) se escriben por pantalla.
Si alguna consulta al Catastro no sale «ok», el comando termina con error y no
escribe resultados.json: no se generan respuestas a medias.

Redondeo (D-09 de docs/PLAN_FASE1.md): se calcula con precisión completa y se
redondea al escribir: 4 decimales en hectáreas, 2 en porcentajes y 2 en m².
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
RAIZ = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from pyproj import Proj  # noqa: E402

from app.analisis import analizar_capa  # noqa: E402
from app.catastro import (  # noqa: E402
    OK,
    ResultadoCapa,
    consultar_bbox,
    consultar_parcela,
    interpretar_respuesta,
    parametros_bbox,
)
from app.geo import (  # noqa: E402
    FincaInvalida,
    a_utm,
    area_geodesica_lados_utm_m2,
    area_utm_m2,
    bbox_catastro,
    crs_utm,
    huso_utm,
    preparar_finca,
)

FIXTURES = BACKEND / "tests" / "fixtures"

# Enunciado, apartado 5 (E:82): «Los Pinarejos», en EPSG:23030.
PINAREJOS_WKT = (
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, "
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))"
)
PINAREJOS_CRS = "EPSG:23030"

# Pregunta 3 (E:93).
OTRAS_PARCELAS = ("27023A14100219", "38043A01700438")

# Pregunta 4 (E:98): llega «por correo, sin más información», es decir, sin CRS.
DUDOSA_WKT = "POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, 578000 4456300, 578000 4456000))"
DUDOSA_CRS = None

# bbox con el que se descargó bbox_pinarejos.xml (P-01). En modo --offline se
# comprueba que el código calcula el mismo; si no, el fixture no vale.
BBOX_FIXTURE_PINAREJOS = "40.24772096,-2.08679277,40.25136616,-2.08147808"


class ErrorParteA(RuntimeError):
    """No se pueden calcular las respuestas (p. ej., el Catastro no responde)."""


def _capa_pinarejos(finca_etrs89, offline: bool) -> ResultadoCapa:
    if not offline:
        return consultar_bbox(finca_etrs89)
    bbox = parametros_bbox(bbox_catastro(finca_etrs89))["bbox"]
    if bbox != BBOX_FIXTURE_PINAREJOS:
        raise ErrorParteA(
            f"El bbox calculado ({bbox}) no es el del fixture ({BBOX_FIXTURE_PINAREJOS})."
        )
    return interpretar_respuesta(200, (FIXTURES / "bbox_pinarejos.xml").read_bytes())


def _capa_parcela(refcat: str, offline: bool) -> ResultadoCapa:
    if not offline:
        return consultar_parcela(refcat)
    return interpretar_respuesta(200, (FIXTURES / f"parcela_{refcat}.xml").read_bytes())


def _exigir_ok(capa: ResultadoCapa, que: str) -> None:
    if capa.estado != OK:
        raise ErrorParteA(f"{que}: capa «{capa.estado}». {capa.motivo} [{capa.detalle}]")


def pregunta_1_y_2(offline: bool, notas: list[str]) -> tuple[float, list[dict]]:
    finca = preparar_finca(PINAREJOS_WKT, PINAREJOS_CRS)
    notas.append("== Preguntas 1 y 2: «Los Pinarejos»")
    notas.append(f"Transformación ED50 → ETRS89: {finca.operacion} (precisión {finca.precision_m} m)")
    notas.append(
        f"Superficie geodésica {finca.area_geodesica_m2:.4f} m² | UTM {finca.huso} "
        f"{finca.area_utm_m2:.4f} m² | UTM/geodésica − 1 = {finca.diferencia_utm_geodesica * 100:+.4f} %"
    )

    capa, cruce = analizar_capa(finca.geometria_etrs89, _capa_pinarejos(finca.geometria_etrs89, offline))
    _exigir_ok(capa, "Pinarejos")
    if not cruce.cruces:
        raise ErrorParteA(f"Pinarejos: ninguna parcela se cruza con la finca. {capa.motivo}")

    cruces = sorted(cruce.cruces, key=lambda c: c.m2_dentro, reverse=True)
    suma_pct = sum(c.pct_finca for c in cruces)
    suma_ha = sum(c.ha_dentro for c in cruces)
    notas.append(
        f"Parcelas en el bbox: {len(capa.parcelas)}; se cruzan con la finca: {len(cruces)}"
    )
    if capa.detalle:
        notas.append(f"Detalle de la capa: {capa.detalle}")
    notas.append(f"Suma pct_finca (sin redondear): {suma_pct:.6f} %")
    notas.append(
        f"Suma pct_finca (redondeados a 2 decimales): {sum(round(c.pct_finca, 2) for c in cruces):.2f} %"
    )
    notas.append(
        f"Suma ha_dentro {suma_ha:.6f} ha frente a superficie {finca.superficie_ha:.6f} ha; "
        f"sin cubrir {cruce.sin_cubrir_m2:+.6f} m² (> 0 huecos, < 0 solapes)"
    )
    notas.append(
        f"Suma ha_dentro redondeados: {sum(round(c.ha_dentro, 4) for c in cruces):.4f} ha"
    )

    parcelas = [
        {
            "refcat": c.refcat,
            "ha_dentro": round(c.ha_dentro, 4),
            "pct_finca": round(c.pct_finca, 2),
            "pct_parcela": round(c.pct_parcela, 2),
        }
        for c in cruces
    ]
    return round(finca.superficie_ha, 4), parcelas


def pregunta_3(offline: bool, notas: list[str]) -> dict:
    notas.append("== Pregunta 3: superficie calculada frente a cp:areaValue")
    salida = {}
    for refcat in OTRAS_PARCELAS:
        capa = _capa_parcela(refcat, offline)
        _exigir_ok(capa, refcat)
        if len(capa.parcelas) != 1 or capa.parcelas[0].refcat != refcat:
            raise ErrorParteA(f"{refcat}: se esperaba esa parcela y ha llegado otra cosa.")
        parcela = capa.parcelas[0]
        if not parcela.valida:
            raise ErrorParteA(f"{refcat}: geometría no válida ({parcela.motivo_no_valida}).")

        huso = huso_utm(parcela.geometria)
        geodesica = area_geodesica_lados_utm_m2(a_utm(parcela.geometria, huso), huso)
        utm = area_utm_m2(parcela.geometria, huso)
        utm30 = area_utm_m2(parcela.geometria, 30)
        catastro = parcela.area_catastro_m2
        centro = parcela.geometria.centroid
        k2 = Proj(crs_utm(huso)).get_factors(centro.x, centro.y).areal_scale
        notas.append(
            f"{refcat}: huso {huso} (centroide lon {centro.x:.4f}, lat {centro.y:.4f})\n"
            f"    geodésica {geodesica:.2f} m² | UTM {huso} {utm:.2f} m² | areaValue {catastro:.0f} m²\n"
            f"    geodésica − areaValue {geodesica - catastro:+.2f} m² ({(geodesica / catastro - 1) * 100:+.4f} %)\n"
            f"    UTM − areaValue {utm - catastro:+.2f} m² ({(utm / catastro - 1) * 100:+.4f} %)\n"
            f"    UTM/geodésica − 1 = {(utm / geodesica - 1) * 100:+.4f} %; factor de escala de "
            f"área UTM en el centroide (pyproj) − 1 = {(k2 - 1) * 100:+.4f} %\n"
            f"    Con el huso 30 por error (en vez del {huso}): {utm30:.2f} m² "
            f"({(utm30 / geodesica - 1) * 100:+.2f} % frente a la geodésica)"
        )
        salida[refcat] = {
            "superficie_calculada_m2": round(geodesica, 2),
            "superficie_catastro_m2": catastro,
        }
    return salida


def pregunta_4(notas: list[str]) -> dict:
    notas.append("== Pregunta 4: finca dudosa (sin sistema de coordenadas)")
    try:
        finca = preparar_finca(DUDOSA_WKT, DUDOSA_CRS)
    except FincaInvalida as error:
        motivo = " ".join(error.motivos)
        notas.append(f"Rechazada: {motivo}")
        # Comprobación: el rechazo no depende solo de que falte el CRS.
        try:
            preparar_finca(DUDOSA_WKT, PINAREJOS_CRS)
            notas.append("Aun suponiendo EPSG:23030 se aceptaría (¡revisar!).")
        except FincaInvalida as otro:
            notas.append(f"Aun suponiendo EPSG:23030 se rechaza: {' '.join(otro.motivos)}")
        return {"aceptada": False, "superficie_ha": None, "motivo": motivo}
    notas.append("Aceptada (no era lo esperado: revisar).")
    return {"aceptada": True, "superficie_ha": round(finca.superficie_ha, 4), "motivo": ""}


def calcular(offline: bool) -> tuple[dict, list[str]]:
    notas = [f"Fuente: {'respuestas guardadas en backend/tests/fixtures' if offline else 'Catastro real'}"]
    superficie_ha, parcelas = pregunta_1_y_2(offline, notas)
    otras = pregunta_3(offline, notas)
    dudosa = pregunta_4(notas)
    resultados = {
        "superficie_ha": superficie_ha,
        "parcelas": parcelas,
        "otras_parcelas": otras,
        "finca_dudosa": dudosa,
    }
    return resultados, notas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calcula la Parte A y escribe resultados.json.")
    parser.add_argument(
        "--offline", action="store_true", help="usar las respuestas guardadas en vez del Catastro real"
    )
    parser.add_argument(
        "--salida", type=Path, default=RAIZ / "resultados.json", help="fichero de salida"
    )
    args = parser.parse_args(argv)

    try:
        resultados, notas = calcular(args.offline)
    except ErrorParteA as error:
        print(f"No se ha escrito {args.salida}: {error}", file=sys.stderr)
        return 1

    texto = json.dumps(resultados, ensure_ascii=False, indent=2) + "\n"
    args.salida.write_text(texto, encoding="utf-8")
    print("\n".join(notas))
    print(f"== Escrito {args.salida}")
    return 0


def salida_en_utf8() -> None:
    """Escribe la salida en UTF-8 aunque la consola use otra codificación.

    En Windows, con la salida redirigida, Python usa cp1252 y falla al imprimir
    caracteres como «→» o «²» (UnicodeEncodeError).
    """
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")


if __name__ == "__main__":
    salida_en_utf8()
    sys.exit(main())
