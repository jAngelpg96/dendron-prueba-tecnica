# Rejilla oficial ED50 → ETRS89 del IGN

| | |
|---|---|
| Fichero | `es_ign_SPED2ETV2.tif` |
| Qué es | Rejilla de cambio de datum ED50 (`EPSG:4230`) → ETRS89 (`EPSG:4258`) para la España peninsular y Baleares. Es la que usa la operación EPSG «ED50 to ETRS89 (12)», con una precisión de 0,2 m. |
| Autor | © 2009 Instituto Geográfico Nacional (IGN), España — https://www.ign.es/ |
| Licencia | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). «Derivated from Original IGN Data www.ign.es CC-BY 4.0» ([política de datos del IGN](https://www.ign.es/web/ign/portal/politica-datos)) |
| Formato | GeoTIFF convertido por el proyecto PROJ a partir del NTv2 `SPED2ETV2.gsb` del IGN. Sin cambios por nuestra parte. |
| Origen | https://cdn.proj.org/es_ign_SPED2ETV2.tif (descargado el 2026-12-03) |
| Tamaño | 180 404 bytes |
| SHA-256 | `61896f5d74bdc7c1d5850839ae743b08e19f9a627e8febb4ac93353ded835961` |

## Por qué está en el repositorio

Sin esta rejilla, PROJ usa una transformación de 7 parámetros (precisión ~1,5 m) o, fuera de su ámbito, un desplazamiento aproximado («Ballpark») con errores de más de 100 m. Versionarla permite que los cálculos y los tests sean reproducibles y no dependan de la red. Ver `docs/PLAN_FASE1.md` §3 y §11.

El test `tests/test_rejilla.py` falla si el fichero falta o si su SHA-256 no coincide.

## Nota sobre la procedencia

Según el README de PROJ-data (`es_ign/es_ign_README.txt`), el `.gsb` de origen se obtuvo de una copia publicada en GitHub (proyecto geocalc) y no directamente de la web del IGN. El SHA-256 garantiza que es el mismo fichero que distribuye PROJ, pero no que coincida bit a bit con el del IGN.
