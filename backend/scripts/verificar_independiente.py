"""Verificación independiente de la Parte A, sin usar nada de backend/app.

Repite los cálculos por otro camino y los compara con resultados.json:

- Lee el GML guardado (backend/tests/fixtures) con xml.etree de la biblioteca
  estándar, no con el parser de app/catastro.py.
- Transforma ED50 / UTM 30 → ETRS89 con un pipeline PROJ escrito a mano sobre
  la misma rejilla oficial del IGN (es_ign_SPED2ETV2.tif), no con la selección
  de operaciones de app/geo.py.
- Recorta y mide en ETRS89 / LAEA Europe (EPSG:3035), una proyección de igual
  área, en vez de UTM + área geodésica. Las áreas en LAEA son áreas reales
  (salvo que los lados son rectas en LAEA y no en UTM: diferencias de décimas
  de m² en parcelas grandes).

Uso, desde la raíz del repositorio:

    python backend/scripts/verificar_independiente.py
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pyproj
import shapely
from shapely.geometry import MultiPolygon, Polygon

BACKEND = Path(__file__).resolve().parents[1]
RAIZ = BACKEND.parent
FIXTURES = BACKEND / "tests" / "fixtures"

NS = {
    "wfs": "http://www.opengis.net/wfs/2.0",
    "gml": "http://www.opengis.net/gml/3.2",
    "cp": "http://inspire.ec.europa.eu/schemas/cp/4.0",
}

PINAREJOS_UTM_ED50 = [
    (577778.48, 4455865.50), (578228.48, 4455865.50), (578228.48, 4456065.50),
    (578008.48, 4456065.50), (578008.48, 4456265.50), (577778.48, 4456265.50),
    (577778.48, 4455865.50),
]  # fmt: skip

LAEA = (
    "+proj=laea +lat_0=52 +lon_0=10 +x_0=4321000 +y_0=3210000 +ellps=GRS80 +units=m"
)


def leer_parcelas(fichero: Path) -> dict[str, tuple[float, Polygon | MultiPolygon]]:
    """refcat → (areaValue, geometría en lon/lat). posList viene en (lat, lon)."""
    raiz = ET.parse(fichero).getroot()
    parcelas = {}
    for cp in raiz.iter(f"{{{NS['cp']}}}CadastralParcel"):
        refcat = cp.find("cp:nationalCadastralReference", NS).text.strip()
        area = float(cp.find("cp:areaValue", NS).text)
        poligonos = []
        for parche in cp.iter(f"{{{NS['gml']}}}PolygonPatch"):
            anillos = []
            for tipo in ("exterior", "interior"):
                for anillo in parche.findall(f"gml:{tipo}/gml:LinearRing/gml:posList", NS):
                    v = [float(x) for x in anillo.text.split()]
                    anillos.append(list(zip(v[1::2], v[0::2])))  # (lon, lat)
            poligonos.append(Polygon(anillos[0], anillos[1:]))
        geom = poligonos[0] if len(poligonos) == 1 else MultiPolygon(poligonos)
        parcelas[refcat] = (area, geom)
    return parcelas


def main() -> int:
    pyproj.datadir.append_data_dir(str(BACKEND / "app" / "proj_data"))
    ed50_a_laea = pyproj.Transformer.from_pipeline(
        "+proj=pipeline "
        "+step +inv +proj=utm +zone=30 +ellps=intl "
        "+step +proj=hgridshift +grids=es_ign_SPED2ETV2.tif "
        f"+step {LAEA}"
    )
    lonlat_a_laea = pyproj.Transformer.from_crs("EPSG:4258", "EPSG:3035", always_xy=True)
    a_laea = lambda g: shapely.transform(g, lambda c: list(zip(*lonlat_a_laea.transform(*c.T))))  # noqa: E731

    resultados = json.loads((RAIZ / "resultados.json").read_text(encoding="utf-8"))
    print(f"PROJ {pyproj.proj_version_str}; ED50 → ETRS89 con hgridshift sobre es_ign_SPED2ETV2.tif")

    # Preguntas 1 y 2
    finca = Polygon([ed50_a_laea.transform(x, y) for x, y in PINAREJOS_UTM_ED50])
    superficie = finca.area
    cruces = {}
    for refcat, (_, geom) in leer_parcelas(FIXTURES / "bbox_pinarejos.xml").items():
        parcela = a_laea(geom)
        comun = finca.intersection(parcela)
        area = sum(p.area for p in shapely.get_parts(comun) if p.geom_type == "Polygon")
        if area >= 0.01:
            cruces[refcat] = (area, parcela.area)
    print(f"\nSuperficie: {superficie / 10_000:.4f} ha (resultados.json: {resultados['superficie_ha']})")
    print(f"Parcelas que cruzan: {len(cruces)} (resultados.json: {len(resultados['parcelas'])})")
    print(f"Mismas refcat: {set(cruces) == {p['refcat'] for p in resultados['parcelas']}}")
    peor = 0.0
    for p in resultados["parcelas"]:
        dentro, total = cruces[p["refcat"]]
        dif = max(
            abs(round(dentro / 10_000, 4) - p["ha_dentro"]),
            abs(round(100 * dentro / superficie, 2) - p["pct_finca"]),
            abs(round(100 * dentro / total, 2) - p["pct_parcela"]),
        )
        peor = max(peor, dif)
    print(f"Mayor diferencia en ha_dentro / pct_finca / pct_parcela (ya redondeados): {peor:g}")
    print(f"Suma pct_finca: {sum(100 * d / superficie for d, _ in cruces.values()):.6f} %")

    # Pregunta 3
    print()
    for refcat in ("27023A14100219", "38043A01700438"):
        area_catastro, geom = leer_parcelas(FIXTURES / f"parcela_{refcat}.xml")[refcat]
        laea = a_laea(geom).area
        ref = resultados["otras_parcelas"][refcat]
        print(
            f"{refcat}: LAEA {laea:.2f} m² | resultados.json {ref['superficie_calculada_m2']} m² "
            f"(dif {laea - ref['superficie_calculada_m2']:+.2f}) | areaValue {area_catastro:.0f}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
