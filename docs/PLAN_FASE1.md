# Plan — Fase 1: `backend/app/geo.py` y sus tests

> **Estado:** APROBADO el 2026-12-03 con los cambios de §0. Las recomendaciones de §5 se dan por aprobadas salvo lo que diga §0.
> **Fecha:** 2026-12-03.
> **Fuentes:** `docs/ENUNCIADO.md` (citado como `E:línea`) y `CLAUDE.md` (citado como `C:§sección`).
>
> **Cómo revisar este documento (instrucciones para una IA revisora):**
> 1. Cada requisito `R-xx` cita la línea del enunciado o la sección de CLAUDE.md de donde sale. Comprueba que la cita existe y dice eso.
> 2. Cada requisito tiene al menos una función `F-xx` y un test `T-xx` en la matriz de trazabilidad (§4). Busca requisitos sin test o tests sin requisito.
> 3. Cada hecho medido `H-xx` tiene el comando que lo reproduce (§7) y el valor observado. Ejecútalo y compara.
> 4. Las decisiones abiertas `D-xx` (§5) no están aprobadas. Nada del plan debe darlas por resueltas salvo en la columna «Recomendación».
> 5. Señala cualquier afirmación sin cita, sin medición o sin test.

---

## 0. Cambios pedidos en la aprobación

| ID | Cambio | Dónde se refleja |
|---|---|---|
| A-1 | Superficie y cruce coherentes: se recorta en UTM del huso de la finca, cada intersección se pasa a `EPSG:4258` y su área se calcula de forma **geodésica**, igual que la superficie de la finca. Nuevo test con parcelas sintéticas que cubren toda la finca: `abs(sum(ha_dentro) - superficie_ha) < 1e-6`, sin redondear. | F-13, T-34 |
| A-2 | Antes de versionar la rejilla, comprobar su licencia y su tamaño e informar. | §11 |
| A-3 | Test que falle si la rejilla no está en el repo. | T-35 |
| A-4 | Quitar T-03, T-20, T-24 y T-33. Fusionar T-04 a T-06 en un único test parametrizado (T-04). | §4 |
| A-5 | Usar `shapely.transform` (shapely 2, vectorizado) en lugar de `shapely.ops.transform`. | F-06, F-07, F-10, F-13 |

## 1. Requisitos que cubre la fase 1

| ID | Requisito | Fuente |
|---|---|---|
| R-01 | Si no se indica el CRS → rechazar la finca, sin suponer uno. | E:75, C:§Sistemas de coordenadas |
| R-02 | Geometría no válida (p. ej. se corta a sí misma) → rechazar **y explicar el motivo**. | E:75, C:§Validación |
| R-03 | Prohibido reparar geometrías (`buffer(0)`, `make_valid`…). | E:75, C:§Validación |
| R-04 | Validar WKT mal formado, tipo no poligonal, CRS desconocido y finca fuera de España. | C:§Validación |
| R-05 | ED50 (`EPSG:23030`) ≠ ETRS89: hay que transformar antes de cruzar (si no, ~235 m de desplazamiento). | E:37, C:§Sistemas de coordenadas |
| R-06 | Saber qué transformación ED50→ETRS89 usa pyproj; preferir la rejilla oficial del IGN; no dar por buena la de por defecto. | C:§Sistemas de coordenadas |
| R-07 | Con `EPSG::4258`, el Catastro usa latitud primero, tanto en el `bbox` como en `gml:posList`. | E:45, E:48, E:57 |
| R-08 | Con pyproj, `always_xy=True` siempre. | C:§Sistemas de coordenadas |
| R-09 | Nunca calcular áreas en grados. | E:41, C:§Superficies |
| R-10 | Área por UTM del huso correcto (`EPSG:25828`–`25831`) **y** geodésica (GRS80), y comprobar que casi coinciden. | E:41, C:§Superficies |
| R-11 | El huso se calcula por geometría: `floor((lon + 180) / 6) + 1`. Nada de fijar el 30 (Lugo = 29, Tenerife = 28). | E:39, C:§Superficies |
| R-12 | Recortar cada parcela con el polígono exacto (no basta el bbox) y descartar intersecciones vacías o despreciables. | E:69, C:§Cruce |
| R-13 | `pct_finca` = común / finca (suma ≈ 100). `pct_parcela` = común / parcela entera (no suma 100). | E:71, C:§Cruce |
| R-14 | La suma de `ha_dentro` debe cuadrar con la superficie de la finca; si no cuadra, detectarlo. | E:91, C:§Cruce |
| R-15 | Funcionar con cualquier finca de España y cualquier sistema de coordenadas. | E:139 |
| R-16 | Tests sin red, incluido uno que falle si se intercambian lat y lon. | E:143, C:§Forma de trabajar 3 y 6 |

---

## 2. Funciones previstas en `backend/app/geo.py`

Convención interna: las geometrías normalizadas van en **ETRS89 geográficas (`EPSG:4258`) con orden (lon, lat)**. Los metros se obtienen solo proyectando a UTM o con `Geod`.

| ID | Firma (orientativa) | Qué hace | Requisitos |
|---|---|---|---|
| F-01 | `class FincaInvalida(ValueError)` con `motivos: list[str]` | Error de entrada con motivos en lenguaje llano (sin trazas). La API lo traducirá a `4xx {"detail": ...}`. | R-01, R-02, R-04 |
| F-02 | `parse_crs(crs: str \| None) -> CRS` | `None` o `""` → «falta el sistema de coordenadas». Si pyproj no lo conoce → «sistema de coordenadas desconocido». Solo admite CRS 2D proyectados o geográficos. | R-01, R-04, R-15 |
| F-03 | `parse_wkt(wkt: str) -> Polygon \| MultiPolygon` | Lee el WKT. Rechaza texto mal formado, geometría vacía y tipos no poligonales. | R-04 |
| F-04 | `validar_geometria(geom) -> None` | Si `is_valid` es falso, lanza el error con `explain_validity` traducido (p. ej. «el límite se cruza consigo mismo en (x, y)»). **No modifica la geometría.** | R-02, R-03 |
| F-05 | `transformador_a_etrs89(crs, aoi) -> Transformer` | Crea el `Transformer` hacia `EPSG:4258` con `always_xy=True` y `allow_ballpark=False` (detalles en §3). Usa caché. | R-05, R-06, R-08 |
| F-06 | `a_etrs89(geom, crs) -> tuple[geom, str]` | Transforma con `shapely.transform(geom, fn, interleaved=False)` y devuelve también la descripción de la operación usada. Comprueba que no salen coordenadas `inf` (ver H-07). | R-05, R-06 |
| F-07 | `invertir_ejes(geom) -> geom` | Pasa de (lat, lon) a (lon, lat). La usará `catastro.py` con `gml:posList`. | R-07 |
| F-08 | `bbox_catastro(geom) -> tuple[float, float, float, float]` | Devuelve `(lat_min, lon_min, lat_max, lon_max)`. | R-07 |
| F-09 | `huso_utm(geom) -> int` | `comprobar_en_espana` (la finca entera dentro de uno de los rectángulos lon/lat de `ZONAS_ESPANA`: península+Baleares+Ceuta+Melilla, o Canarias) y fórmula sobre la longitud del centroide, limitada a 28–31 (D-04). | R-11, R-04 |
| F-10 | `area_utm_m2(geom, huso) -> float` | Proyecta a `EPSG:258{huso}` y devuelve `area`. | R-09, R-10 |
| F-11 | `area_geodesica_m2(geom) -> float` | Área sobre GRS80 **anillo a anillo**: |exterior| − Σ|huecos| con `Geod.polygon_area_perimeter`. ~~`abs(geometry_area_perimeter(geom))`~~: descartado al implementar, porque depende de la orientación de los anillos y suma los huecos orientados como el exterior (H-13). | R-09, R-10 |
| F-12 | `preparar_finca(wkt, crs) -> FincaPreparada` | `validar_entrada` (reúne todos los motivos) → `a_etrs89` → `huso_utm` → superficies geodésica (principal, `superficie_ha`) y UTM (comprobación, `diferencia_utm_geodesica`). La comprobación «fuera de España» se hace también en `area_de_interes`, antes de elegir la operación, para no dar un mensaje de transformación engañoso (T-21). | R-01…R-11 |
| F-13 | `cruzar_parcelas(finca, parcelas) -> ResultadoCruce` | Proyecta finca y parcelas a UTM del huso **de la finca** y recorta allí. Se queda con la parte poligonal y descarta lo menor que `UMBRAL_INTERSECCION_M2` = 0,01 m² (D-08). Cada intersección vuelve a `EPSG:4258` (`desde_utm`) y su área se calcula con F-11 (geodésica, anillo a anillo), igual que la finca y la parcela entera (A-1). Una parcela no válida → `ParcelaInvalida`, sin repararla. `ResultadoCruce.sin_cubrir_m2` = finca − suma de intersecciones (> 0 huecos, < 0 solapes). **Ver D-11: el recorte en UTM y el área geodésica no son del todo coherentes (H-14).** | R-12, R-13, R-14 |

---

## 3. Transformación ED50 → ETRS89

### 3.1 Hechos medidos

Entorno: pyproj 3.8.0, PROJ 9.8.1, shapely 2.2.0, sin rejillas extra y sin red (`pyproj.network.is_network_enabled() == False`). Script de reproducción en §7.

| ID | Hecho | Valor observado |
|---|---|---|
| H-01 | Operaciones `EPSG:23030 → EPSG:4258` disponibles | (10) Francia, (7) España salvo el NO [1,5 m], (1) Noruega, (8) España NO [1,5 m], (5) Gibraltar y **Ballpark** [sin precisión] |
| H-02 | Operaciones no disponibles por falta de rejilla | **(12) `es_ign_SPED2ETV2.tif` [0,2 m]**, (16) `PENR2009.gsb` [0,2 m], (14) Cataluña ICGC, (17) Baleares |
| H-03 | `Transformer.from_crs(...).description` antes de transformar | `"unavailable until proj_trans is called"`: es una operación múltiple que se elige punto a punto según lo instalado |
| H-04 | Vértice `(577778.48, 4455865.50)` de Pinarejos con la transformación por defecto → 25830 | `(577669.0005, 4455657.0030)`, desplazamiento **235,49 m** (coincide con «~235 m» de E:37) |
| H-05 | En ese vértice, la transformación por defecto coincide con | la (7), con diferencia `+0.00, +0.00` m |
| H-06 | Diferencia de la **Ballpark** frente a la (7) en ese vértice | **+105,96 m, +131,79 m** (~169 m) |
| H-07 | `only_best=True` sin la rejilla instalada | **No lanza excepción: devuelve `(inf, inf)`** |
| H-08 | `EPSG:23028` (ED50 huso 28, Tenerife) → 4258 | Solo existe la Ballpark. Con `allow_ballpark=False`, `from_crs` lanza una excepción («Error creating Transformer from CRS.») |
| H-09 | Finca dudosa en shapely | `is_valid=False`, `explain_validity="Self-intersection[578150 4456150]"`, `area=0.0` |
| H-10 | `CRS("EPSG:25827")` | Error: `crs not found` |
| H-11 | Con la rejilla en `backend/app/proj_data`, primer vértice de Pinarejos con `a_etrs89` (commit 3) | Operación «Inverse of UTM zone 30N + ED50 to ETRS89 (12)», precisión 0,2 m. EPSG:4258 = (−2,086792769, 40,247762854); EPSG:25830 = (577669,183, 4455656,989); desplazamiento 235,420 m; diferencia frente a la Helmert (7) = 0,183 m. `only_best=True` sigue devolviendo una operación múltiple sin descripción. |
| H-12 | `TransformerGroup` ED50/UTM 31 en Barcelona con la rejilla IGN | `best_available=False` (falta `es_cat_icgc_100800401.tif`); la primera disponible es la (12) |
| H-13 | `Geod(ellps="GRS80").geometry_area_perimeter` sobre un cuadrado de 0,01° en (−2, 40) con un hueco de 0,004° | Hueco en sentido contrario: 796 403 m² (correcto). Hueco en el mismo sentido que el exterior: 1 099 795 m² (lo suma). Exterior − hueco por separado: 796 403 m² |
| H-14 | Pinarejos (`preparar_finca`) cortada por parcelas sintéticas en UTM; diferencia suma de intersecciones − superficie, con área geodésica | Rejilla de 200 m: +0,0077 m² (7,7e-7 ha). Solo con cortes en los lados N-S: +0,0077 m²; solo en los lados E-O: −1e-6 m². Finca de 4,5 × 4 km con rejilla de 2 km: **−0,44 m² (4,4e-5 ha)**. Densificando los lados en UTM cada 10 m antes de medir: +7e-6 m² en Pinarejos, y la superficie de Pinarejos pasa de 136 089,1435 a 136 089,1512 m². Causa: el punto de corte cae sobre la recta UTM y no sobre la geodésica entre vértices. |
| H-15 | Paso de densificación (`segmentize` en UTM) y su efecto. Finca grande = 4,5 × 4 km en UTM 30 cerca de Pinarejos, rejilla de parcelas de 2 km | Paso 100 m: Pinarejos 136 089,15106 m²; grande 18 011 574,42599 m²; 171 vértices; 2 ms. Paso 50 m: 136 089,15116; 18 011 574,42571; 341 vértices; 3 ms. **Paso 10 m: 136 089,15118; 18 011 574,42563; 1 701 vértices; 10 ms (mediana de 10 ejecuciones: 9,5 ms).** Paso 1 m: 136 089,15118; 18 011 574,42559; 17 001 vértices; 82 ms. Con 10 m, suma − superficie de la finca grande = −1,8e-5 m² (9,8e-13 relativo). Sin densificar: −0,44 m². |

> Nota: H-04 (235,49 m) se midió **sin** rejilla, es decir, con la Helmert (7). Con la rejilla (H-11) el desplazamiento es 235,42 m.

### 3.2 Propuesta

- Usar la **operación EPSG «ED50 to ETRS89 (12)»**: rejilla oficial del IGN `es_ign_SPED2ETV2.tif`, precisión 0,2 m, ámbito España peninsular, Baleares, Ceuta y Melilla.
- ~~`Transformer.from_crs(..., only_best=True)`~~ **Cambiado al implementar (commit 3):** incluso con la rejilla, `only_best=True` devuelve una operación múltiple cuya descripción sigue siendo «unavailable until proj_trans is called» (H-11), así que no se sabría qué operación se ha aplicado. Lo implementado es:
  - `TransformerGroup(src, "EPSG:4258", always_xy=True, allow_ballpark=False, area_of_interest=<zona de la finca>)`. ~~Se usaba la primera operación disponible.~~ **Corregido tras la revisión del commit 3:** la operación se elige con un **criterio explícito** (`_elegir_operacion`), no por su posición en la lista (sin área de interés, la primera es la (10) de Francia, con unos 8 m de desvío):
    - Con cambio de datum: se descartan la Ballpark y las de precisión desconocida; solo valen las operaciones cuyo ámbito EPSG (rectángulo lon/lat) **cubre por completo** la zona de la finca; gana la de mejor precisión; si empatan, la que usa la rejilla del IGN; después, la de ámbito más pequeño.
    - Sin cambio de datum (p. ej. `EPSG:25830` → 4258) es una conversión exacta: no se exige cobertura, porque su «ámbito» es solo el del huso (−6° a 0°) y si no se rechazaría una finca de Lugo escrita en 25830 (T-41).
    - **Zona de la finca** (`area_de_interes`): rectángulo de la finca en su CRS de origen → lon/lat con la transformación por defecto de pyproj (`transform_bounds`, densificada; puede ser aproximada, hasta ~170 m) → margen de 0,005° (~550 m) → redondeo hacia fuera a 0,01° (para la caché). Ampliarla solo hace más estricto el criterio de cobertura.
    - **Limitación:** el ámbito EPSG es un rectángulo, no el polígono real (p. ej. el de la (12) también cubre Portugal). Con la rejilla instalada no afecta al resultado en España, porque la (12) es la más precisa en toda la península.
  - Si alguna operación necesita `es_ign_SPED2ETV2.tif` y no está disponible, se lanza `RejillaNoDisponible`, en vez de bajar a Helmert sin avisar.
  - No se usa `best_available` como criterio: en Barcelona es `False` porque falta la rejilla del ICGC (14), de 0,05 m, aunque la (12) del IGN sí está (H-12).
  - Si no hay ninguna operación que no sea «Ballpark» → `FincaInvalida` (p. ej. ED50 en Canarias, H-08).
  - Además se comprueba que las coordenadas resultantes son finitas (H-07) y se vuelve a validar la geometría tras transformar (Q-03).
- Se guarda la descripción de la operación usada para la Parte A y la API.
- **Fallos de la rejilla y mensajes** (corregido tras la revisión del commit 3):
  - El fichero no está → `RejillaNoDisponible` («no se encuentra la rejilla oficial del IGN»): es un fallo de instalación.
  - El fichero está, pero la (12) devuelve `inf` → `FincaInvalida` «la finca está fuera de la zona que cubre la transformación oficial ED50→ETRS89…».
  - Cualquier otra operación que devuelva `inf` → `FincaInvalida` «las coordenadas no tienen sentido en el sistema…».
- **Limitación: ED50 en Melilla y en Canarias se rechaza.**
  - En Melilla, el ámbito EPSG de la (12) dice cubrirla, pero `es_ign_SPED2ETV2.tif` no tiene datos allí (devuelve `inf`, T-42). No se cambia el criterio de cobertura para usar otra operación menos precisa.
  - En Canarias no hay ninguna transformación ED50→ETRS89 que no sea Ballpark (H-08, T-17).
  - En los dos casos se pide al usuario que envíe la finca en ETRS89.
- **Corregido al probar la app (fase 5): WGS 84, REGCAN95 y ETRS89 en grados se rechazaban en Canarias.**
  - Causa: el ámbito EPSG de ETRS89 y de «ETRS89 to WGS 84 (1)» no incluye Canarias (latitud mínima 33,26), así que el criterio de cobertura no encontraba ninguna operación. Fallaban `EPSG:4326`, `32628`, `4081`, `4083` y también `4258`; `25828` ya funcionaba.
  - Solución (`GEODESICOS_EQUIVALENTES_CANARIAS` en `geo.py`): si la finca está en Canarias (rectángulo de `ZONAS_ESPANA`) y su sistema geográfico de base es WGS 84 (4326) o REGCAN95 (4081), se toma como ETRS89 con una **transformación nula** de ~1 m de precisión. Si el CRS es proyectado, antes se aplica la inversa de su proyección, que es exacta. Es la práctica habitual y coincide con que el Catastro sirva Canarias en `EPSG:4258`. Si la base ya es ETRS89 (4258), no hay equivalencia que suponer: la conversión es exacta y la precisión es 0.
  - La operación usada queda en `transformacion` (p. ej. «transformación nula: WGS 84 (EPSG:4326) se toma como ETRS89 en Canarias…»).
  - **Limitación:** WGS 84, REGCAN95 y ETRS89 son marcos de referencia distintos. Su diferencia en Canarias es del orden de 1 m y cambia con los años; aquí se toma como cero. Para lindes con precisión submétrica habría que aplicar una transformación entre marcos con su época, que este proyecto no hace. Fuera de Canarias no cambia nada: WGS 84 sigue usando «ETRS89 to WGS 84 (1)».
  - ED50 en Canarias se sigue rechazando (T-17).
  - Tests: T-17b y T-17c en `test_geo.py`. En `test_api.py`, la parcela 38043A01700438 de P-03 en `EPSG:4326` y en `EPSG:32628` se acepta y da esa parcela al 100 %, y ED50 en Canarias da 422.
- **Limitación:** en Cataluña existe una rejilla del ICGC más precisa (0,05 m) que no se incluye; allí se usa la del IGN (0,2 m).

### 3.3 Cómo se comprueba que es la buena y no la de por defecto

| Comprobación | Test |
|---|---|
| La descripción **tras transformar** contiene `ED50 to ETRS89 (12)` o `SPED2ETV2` | T-14 |
| Nunca contiene `Ballpark` | T-14 |
| Diferencia con la Helmert (7) por debajo de 2 m (cordura: rejilla y Helmert deben estar cerca) | T-15 |
| Desplazamiento frente a no transformar entre 230 y 240 m | T-13 |
| Si falta la rejilla → error explícito, nunca `inf` ni bajar a Helmert sin avisar | T-16 |
| (Manual, opcional) contrastar un vértice con la calculadora del IGN y anotarlo en `RESULTADOS.md` | — |

---

## 4. Tests (`backend/tests/test_geo.py`) y trazabilidad

Ningún test usa la red. Las geometrías de Lugo y Tenerife aquí son cuadrados sintéticos; las parcelas reales llegan en la fase 2 como fixtures.

| ID | Entrada | Resultado esperado | Req. |
|---|---|---|---|
| T-01 | `crs=None` y `crs=""` | `FincaInvalida`, motivo «falta el sistema de coordenadas» | R-01 |
| T-02 | `crs="EPSG:999999"` y `crs="patata"` | `FincaInvalida`, «sistema de coordenadas desconocido» | R-04 |
| T-04 | **Parametrizado:** `"POLYGON ((1 2, 3"`, `"hola"`, `""`, `POINT (1 2)`, `LINESTRING (...)`, `POLYGON EMPTY`, anillo sin cerrar, anillo con menos de 4 puntos | `FincaInvalida` con mensaje legible; sin traza ni texto de GEOS en crudo | R-04 |
| T-07 | **Finca dudosa** (E:98) con `crs="EPSG:23030"` | `FincaInvalida` cuyo motivo menciona la autointersección en (578150, 4456150) | R-02 |
| T-08 | Finca dudosa | La geometría de entrada no cambia, no se devuelve superficie y el código no llama a `buffer`/`make_valid` (en el test, con *monkeypatch* que falla si se llaman) | R-03 |
| T-09 | Finca dudosa con `crs=None` | `FincaInvalida` con **los dos** motivos (CRS y autointersección) | R-01, R-02 |
| T-10 | `MultiPolygon` válido | Aceptado; área = suma de las partes | R-15 |
| T-11 | Polígono con hueco, **parametrizado** con el hueco en sentido contrario y en el mismo sentido que el exterior | Área = exterior − hueco en los dos casos (H-13) | R-09 |
| T-12 | Polígono en París (`EPSG:4326`) | `FincaInvalida`, «fuera de España» | R-04 |
| T-13 | Pinarejos ED50 | Desplazamiento frente a tratarlo como 25830 en [230, 240] m (H-04) | R-05 |
| T-14 | Pinarejos ED50 | Descripción tras transformar contiene `(12)`/`SPED2ETV2` y no contiene `Ballpark` | R-06 |
| T-15 | Pinarejos ED50 | Rejilla frente a Helmert (7): menos de 2 m | R-06 |
| T-16 | Rejilla no disponible (simulada) | Error explícito; nunca `inf` (H-07) | R-06 |
| T-17 | ED50 huso 28 (`EPSG:23028`) en Tenerife | `FincaInvalida`: no hay transformación precisa (H-08). Ver D-05 | R-06 |
| T-18 | **Test lat/lon:** vértice de Pinarejos → 4258 | `x ≈ -2.087` (lon) y `y ≈ 40.248` (lat), tolerancia 1e-3. Falla si se intercambian | R-07, R-08, R-16 |
| T-19 | `bbox_catastro` de un polígono conocido | Primer valor = `lat_min` (~40), segundo = `lon_min` (~-2) | R-07, R-16 |
| T-21 | Polígono de Cuenca con ejes ya intercambiados (lon y lat al revés) | `FincaInvalida`, «fuera de España» (salvaguarda) | R-07, R-16 |
| T-22 | Cuadrados sintéticos: Cuenca, Lugo, Tenerife, Mallorca | Huso 30, 29, 28, 31 | R-11 |
| T-23 | Centroide en lon −6,0 (límite entre husos) | Huso 30 (comprobación de la fórmula en el borde) | R-11 |
| T-25 | Pinarejos y los cuadrados de T-22 | `abs(utm - geod) / geod < 0.001` (umbral según D-03) | R-10 |
| T-26 | Cuadrado de 1 km × 1 km en UTM | Área geodésica ≈ 1 000 000 m² (tolerancia 0,1 %) | R-09, R-10 |
| T-27 | Pinarejos | Área ETRS89 cerca de 136 000 m² (= 450×200 + 230×200, aritmética sobre las coordenadas ED50 de E:82; no es la respuesta de la Parte A) | R-05, R-10 |
| T-28 | Finca en L + parcela que está en el bbox pero no toca la L | Parcela descartada | R-12 |
| T-29 | Parcela que solo comparte un borde con la finca | Descartada (área 0) | R-12 |
| T-30 | Finca en L cubierta por 3 parcelas sintéticas: A entera dentro, B (con A como hueco) y C, que se salen | Sin redondear: suma − superficie < 1e-6 relativo **y** < 1e-6 ha absoluto; `abs(sum(pct_finca) − 100) < 1e-4` | R-13, R-14 |
| T-31 | Igual que T-30 | `pct_parcela` = común / parcela entera; la que está entera dentro da 100 | R-13 |
| T-32 | Solo B y C (falta A) | `sum(pct_finca) < 100` y `sin_cubrir_m2` = área de A | R-14 |
| T-34 | Pinarejos cubierta por una rejilla de parcelas sintéticas de 200 m (que empieza 200 m antes y se comprueba que la cubre) | Sin redondear: suma − superficie < 1e-6 relativo **y** < 1e-6 ha absoluto (A-1, D-11) | R-13, R-14 |
| T-35 | Fichero de rejilla en el repo | `backend/app/proj_data/es_ign_SPED2ETV2.tif` existe y su SHA-256 es `61896f5d…835961` (§11). Falla si falta o si es otro fichero (A-3) | R-06 |
| T-36 | Pinarejos declarado en `EPSG:25830` | No pasa por la rejilla: operación «Inverse of UTM zone 30N»; ida y vuelta < 1e-6 m (pedido en la revisión del commit 3) | R-15 |
| T-37 | Cuadrado en Cuenca en `EPSG:4326` | No pasa por la rejilla: operación «ETRS89 to WGS 84 (1)», nula; coordenadas iguales (pedido en la revisión del commit 3) | R-15 |
| T-38 | Coordenadas UTM declaradas como `EPSG:4258` | `FincaInvalida`: «las coordenadas no tienen sentido…» | R-04 |
| T-39 | Pinarejos, con un espía sobre `TransformerGroup` | Falla si la operación se elige sin área de interés o con una que no cubre la finca; `transformador_a_etrs89(crs, None)` → `ValueError`. Comprobado que falla al quitar `area_of_interest` | R-06 |
| T-40 | Lista de operaciones sin área de interés (la (10) primero) y la misma invertida | Se elige la (12) en los dos órdenes; en Canarias no se elige ninguna | R-06 |
| T-41 | Cuadrado en Lugo escrito en `EPSG:23030` y en `EPSG:25830` (fuera de su huso) | (12) y «Inverse of UTM zone 30N» respectivamente; vértice ≈ (−7,55, 43,0) | R-06, R-15 |
| T-42 | Cuadrado de 100 m en Melilla (lon −2,94, lat 35,29) en `EPSG:23030` | `FincaInvalida` «la finca está fuera de la zona que cubre la transformación oficial ED50→ETRS89…»; ni «falta la rejilla» ni «no tienen sentido» | R-06 |
| T-43 | Finca de 4,5 × 4 km cubierta por una rejilla de parcelas de 2 km | Igual que T-34 y menos de 5 s. **Es la guarda de D-11:** falla sin densificar (comprobado), mientras que T-30 y T-34 no, porque en fincas pequeñas el desvío no llega a 0,01 m² | R-14 |

### Matriz requisito → test

| Req. | Tests |
|---|---|
| R-01 | T-01, T-09 |
| R-02 | T-07, T-09 |
| R-03 | T-08 |
| R-04 | T-02, T-04, T-12, T-38 |
| R-05 | T-13, T-27 |
| R-06 | T-14, T-15, T-16, T-17, T-35, T-39, T-40, T-41, T-42 |
| R-07 | T-18, T-19, T-21 |
| R-08 | T-18 |
| R-09 | T-11, T-26 |
| R-10 | T-25, T-26, T-27 |
| R-11 | T-22, T-23 |
| R-12 | T-28, T-29 |
| R-13 | T-30, T-31, T-34 |
| R-14 | T-30, T-32, T-34, T-43 |
| R-15 | T-10, T-36, T-37, T-41 |
| R-16 | T-18, T-19, T-21; todos sin red |

> Huecos aceptados al quitar tests (A-4): D-04 (El Hierro) y D-07 (coordenadas Z) se implementan según la recomendación de §5, pero **no tienen test**. El caso de CRS geocéntrico (antes T-03) tampoco.

---

## 5. Decisiones abiertas (las toma José Ángel)

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D-01 | Cómo disponer de la rejilla IGN `es_ign_SPED2ETV2.tif` | (a) Versionarla en el repo y cargarla con `pyproj.datadir.append_data_dir`. (b) Descargarla en el Dockerfile con `projsync`. (c) `PROJ_NETWORK=ON` en ejecución. (d) No usarla y quedarse con la Helmert (7)/(8), de 1,5 m. | **(a)**. Licencia y tamaño comprobados en §11; falta tu visto bueno para descargarla y versionarla. (c) se descarta porque los tests dependerían de la red. |
| D-02 | Qué hacer si falta la rejilla | Error duro, o bajar a Helmert dejando constancia | **Error duro**: los resultados son siempre los mismos. |
| D-03 | Método principal de superficie | Geodésica (UTM como comprobación) o UTM (geodésica como comprobación) | **Geodésica**: es el área real sobre el elipsoide y no depende del huso. |
| D-04 | Huso al oeste de 18°W (El Hierro): la fórmula da 27 y `EPSG:25827` **no existe** en PROJ | Limitar el huso a [28, 31] y comprobar «España» con un rectángulo lon/lat, o rechazar | **Limitar a 28** y documentarlo. Ver duda Q-01. |
| D-05 | Coordenadas ED50 en Canarias | Rechazar (no hay transformación precisa, H-08) o aceptar la Ballpark | **Rechazar** con un motivo claro. Ver duda Q-02. |
| D-06 | Errores múltiples | Devolver todos los motivos o solo el primero | **Todos** (más útil para el usuario). |
| D-07 | Coordenadas Z | Ignorarlas (`force_2d`) o rechazar | **Ignorarlas**: no cambian el área en planta. No es reparar la geometría. |
| D-08 | Umbral de intersección despreciable | Absoluto (p. ej. 0,01 m²) o relativo al área de la finca | **0,01 m²** (solo ruido numérico). Las tiras reales se conservan y se explican. |
| D-09 | Redondeo de salida | — | Precisión completa al calcular; al salir, 4 decimales en ha y 2 en %. |
| D-10 | Dependencias | `requirements.txt` con versiones fijadas, o `pyproject.toml` con uv | `requirements.txt` (lo más simple de reproducir). |
| D-11 | **CERRADA (2026-12-03): opción (a).** Coherencia entre el recorte en UTM y el área geodésica (H-14) | (a) Densificar en UTM antes de medir. (b) Relajar el criterio. (c) Recortar en grados. | **Decisión de José Ángel: (a)**, con `shapely.segmentize` y paso de **10 m** (`PASO_DENSIFICACION_M`) antes de **cada** medida geodésica: la finca, cada intersección y cada parcela entera (para que `pct_parcela` use la misma medida). **Por qué:** el punto de corte se calcula en UTM y cae sobre la recta UTM; si los lados se miden como geodésicas entre vértices, la suma de las piezas no cuadra con la finca y el desvío crece con el tamaño (−0,44 m² en 4,5 × 4 km). Densificando, todos los lados son rectas UTM medidas igual, y el método sigue siendo recorte en UTM + área geodésica. **Por qué 10 m (H-15):** la superficie ya ha convergido: frente a 1 m, cambia 2,7e-6 m² en Pinarejos y 4,3e-5 m² en la finca grande (2,4e-12 relativo), mientras que con 100 m Pinarejos aún se separa 1,2e-4 m². Con 1 m el cruce de la finca grande tarda 8 veces más (82 ms frente a 10 ms) sin ganar nada medible. **Efecto:** la superficie de Pinarejos pasa de 136 089,1435 a 136 089,1512 m² (+0,0076 m², 5,6e-8 relativo). **Comprobación:** T-30, T-34 y T-43 comprueban la suma de forma relativa (< 1e-6) y absoluta (< 1e-6 ha, A-1). |

## 6. Dudas de dominio (confirmar antes de implementar)

| ID | Duda | Qué sé y qué no |
|---|---|---|
| Q-01 | El Hierro | Solo la parte al oeste de 18°W da huso 27 (lon −17,9 → 28; −18,0 → 28; −18,1 → 27). En España se usa el huso 28 para toda Canarias, y la metadata de `EPSG:25828` (bounds −16,1 a −12°) ni siquiera cubre Canarias. El cálculo UTM sería el mismo, pero aviso de ello. |
| Q-02 | Canarias y ED50 | Hasta donde sé, en Canarias no se usaba ED50 (sino PN84), y hoy se usa REGCAN95, que se trata como equivalente a ETRS89. **No lo he verificado en una fuente oficial.** |
| Q-03 | Validar antes o después de transformar | Propongo validar en el CRS de entrada (lo que envió el usuario) y volver a validar tras transformar, por si acaso. ¿De acuerdo? |

## 7. Alternativas descartadas

| Alternativa | Motivo |
|---|---|
| Huso 30 fijo | Falla en Lugo (29) y Tenerife (28). R-11. |
| Área en grados o en Web Mercator (`EPSG:3857`) | No es una medida real. R-09. |
| LAEA Europa (`EPSG:3035`) para áreas | Es válida, pero el enunciado pide UTM o geodésica (E:41). |
| `buffer(0)`, `make_valid` | Prohibido (R-03). Además, la finca dudosa tiene `area == 0.0` en shapely (H-09): cualquier «arreglo» inventaría una superficie. |
| Transformación Ballpark | ~169 m de error en Pinarejos (H-06). |
| Confiar en la transformación «por defecto» | Depende de qué rejillas haya instaladas y elige punto a punto (H-03). |
| `PROJ_NETWORK=ON` | Los tests dependerían de la red y del CDN. |
| Recortar en grados | Se recorta en metros (UTM del huso de la finca). |
| GeoPandas | Demasiado peso para lo que hace falta. |
| Calcular en PostGIS | El cálculo tiene que estar en Python (E:17). |

## 8. Reproducir los hechos H-01 a H-10

```bash
python -m venv .venv-check && .venv-check/Scripts/pip install pyproj==3.8.0 shapely==2.2.0   # Linux/macOS: .venv-check/bin/
.venv-check/Scripts/python - <<'EOF'
import math, pyproj, shapely.wkt
from pyproj import CRS, Transformer
from pyproj.transformer import TransformerGroup
from pyproj.aoi import AreaOfInterest
from shapely.validation import explain_validity
print("pyproj", pyproj.__version__, "PROJ", pyproj.proj_version_str, "red", pyproj.network.is_network_enabled())
tg = TransformerGroup("EPSG:23030", "EPSG:25830", always_xy=True)                    # H-01, H-02
for t in tg.transformers: print("OK ", t.description, t.accuracy)
for o in tg.unavailable_operations: print("N/A", o.name, o.accuracy, [g.short_name for g in o.grids])
x, y = 577778.48, 4455865.50
d = Transformer.from_crs("EPSG:23030", "EPSG:25830", always_xy=True)
print("H-03", d.description)
X, Y = d.transform(x, y); print("H-04", X, Y, math.hypot(X - x, Y - y))
for t in tg.transformers:                                                             # H-05, H-06
    a, b = t.transform(x, y); print(f"{a - X:+.2f} {b - Y:+.2f}", t.description[:60])
aoi = AreaOfInterest(-2.1, 40.24, -2.08, 40.26)
t = Transformer.from_crs("EPSG:23030", "EPSG:4258", always_xy=True, allow_ballpark=False, only_best=True, area_of_interest=aoi)
print("H-07", t.transform(x, y))
try:
    Transformer.from_crs("EPSG:23028", "EPSG:4258", always_xy=True, allow_ballpark=False,
                         area_of_interest=AreaOfInterest(-16.6, 28.2, -16.4, 28.4)); print("H-08 creado")
except Exception as e: print("H-08", type(e).__name__)
g = shapely.wkt.loads("POLYGON ((578000 4456000, 578300 4456300, 578300 4456000, 578000 4456300, 578000 4456000))")
print("H-09", g.is_valid, explain_validity(g), g.area)
try: CRS("EPSG:25827"); print("H-10 existe")
except Exception as e: print("H-10", e)
for lon in (-17.9, -18.0, -18.1): print("Q-01", lon, math.floor((lon + 180) / 6) + 1)
EOF
```

## 9. Correcciones respecto al plan anterior (para `AI_LOG.md`)

1. **«Con `only_best=True`, si falta la rejilla da error»: era falso.** Devuelve `(inf, inf)` sin lanzar excepción (H-07). Lo he detectado al ejecutarlo. Consecuencia: F-06 comprueba que las coordenadas son finitas y T-16 lo cubre.
2. **«El Hierro (lon ≈ −18) da huso 27»: era exagerado.** Solo da 27 la parte al oeste de 18°W (Q-01). El problema existe, pero afecta a menos territorio del que dije.

3. **(Revisión del commit 3, detectado por José Ángel)** Elegía la operación como la primera de la lista de PROJ, confiando en que el área de interés la ordenara bien. No era un criterio explícito: sin área de interés la primera es la (10) de Francia (unos 8 m de desvío), y ningún test lo habría detectado (T-14 sigue pasando sin área de interés, porque la (12) también es la primera en ese caso concreto). Corregido con `_elegir_operacion` y T-39 a T-41.
4. Al probar el criterio de cobertura vi que habría rechazado una finca de Lugo escrita en `EPSG:25830`, porque el ámbito de una conversión UTM es solo el de su huso. Se distingue entre operaciones con y sin cambio de datum.
5. **(Commit 4, detectado por mí antes de implementarlo)** F-11 del plan (`abs(geometry_area_perimeter)`) era incorrecta: con un hueco orientado igual que el exterior, pyproj lo **suma** (1 099 795 m² en vez de 796 403 m² en la prueba, H-13). Lo vi al probar `Geod` con huecos antes de escribir la función. Ahora se mide anillo a anillo y T-11 cubre las dos orientaciones.
6. **(Commit 4, detectado por T-21)** Con lat y lon intercambiadas en `EPSG:4258`, la finca se rechazaba con «No hay una transformación precisa desde ETRS89 a ETRS89», un mensaje engañoso: la zona caía en el océano Índico y PROJ no devolvía ninguna operación. Ahora se comprueba «fuera de España» en `area_de_interes`, antes de elegir la operación.
7. **(Commit 5, error mío en el test)** La primera versión de T-34 falló (diferencia de 5,26 m²) porque la rejilla de parcelas empezaba en Y0 y el vértice sur de Pinarejos en ETRS89 queda 1,2 cm por debajo: había una franja sin cubrir. El cruce la detectaba bien. Corregido: la rejilla empieza 200 m antes y el test comprueba primero que las parcelas cubren toda la finca.
8. **(Commit 5, detectado al revisar el margen de T-34)** T-34 pasaba con poco margen (7,7e-7 frente a 1e-6). Al buscar la causa: no es el umbral (no se descarta nada), sino la incoherencia entre recortar en UTM y medir con geodésicas (H-14), que en fincas grandes incumple A-1. Pendiente de D-11.
9. **(Commit 5, D-11)** Dije que el desvío de 0,44 m² en la finca grande «incumple tu 1e-6» sin aclarar que me refería al criterio absoluto (1e-6 ha). Con el criterio relativo que se fijó después (1e-6), ese desvío (2,4e-8) pasa, y la primera versión de T-43 **pasaba también sin densificar**. Lo detecté al comprobar que el test fallaba sin el cambio. Corregido: se comprueban los dos criterios y T-43 falla sin densificar.

## 10. Commits previstos tras la aprobación

1. `chore: estructura backend y dependencias de cálculo`
2. `feat(geo): parseo y validación de CRS y WKT` + `test(geo): ...`
3. `feat(geo): transformación a ETRS89 con rejilla IGN` + tests
4. `feat(geo): huso UTM y superficies UTM/geodésica` + tests
5. `feat(geo): cruce finca-parcelas` + tests

No se hace ningún commit sin que `pytest` pase, y se enseña su salida. **Desde la revisión del commit 3, los commits los hace José Ángel** (CLAUDE.md §Commits); Claude deja los cambios preparados y propone el mensaje.

## 11. Rejilla IGN: licencia y tamaño (A-2)

Comprobado el 2026-12-03 sin descargar la rejilla (petición `HEAD` al CDN de PROJ y lectura de los metadatos de PROJ-data).

| Dato | Valor | Fuente |
|---|---|---|
| Fichero | `es_ign_SPED2ETV2.tif` (GeoTIFF convertido del NTv2 `SPED2ETV2.gsb` del IGN) | `https://cdn.proj.org/files.geojson` |
| Tamaño | **180 404 bytes** (~176 KiB) | `Content-Length` de `https://cdn.proj.org/es_ign_SPED2ETV2.tif` y `file_size` en `files.geojson` |
| SHA-256 | `61896f5d74bdc7c1d5850839ae743b08e19f9a627e8febb4ac93353ded835961` | `files.geojson` |
| Licencia | **CC-BY-4.0**, «2009, Instituto Geográfico Nacional (IGN) Spain» | `copyright_and_licenses.csv` de OSGeo/PROJ-data |
| Condición | Derivada de datos originales del IGN (www.ign.es), CC-BY 4.0. Hay que **atribuir** al IGN. | `es_ign/es_ign_README.txt` de OSGeo/PROJ-data |
| Ámbito | España peninsular y Baleares; ED50 (`EPSG:4230`) → ETRS89 (`EPSG:4258`) | `files.geojson` |

Conclusión: se puede versionar en un repositorio público siempre que se atribuya. Propuesta: guardarla en `backend/app/proj_data/`, con un `README.md` en esa carpeta que recoja la atribución, la licencia, la URL de origen y el SHA-256, y mencionarla en el README principal.

Observación: según el README de PROJ-data, el `.gsb` de origen no se bajó directamente del IGN, sino de una copia en GitHub (proyecto geocalc). La suma SHA-256 garantiza que tenemos el mismo fichero que distribuye PROJ, pero no que coincida bit a bit con el del IGN.

**Hecho (2026-12-03):** rejilla descargada en `backend/app/proj_data/` con SHA-256 verificado y `README.md` de atribución. **Pendiente:** citar también al IGN (CC BY 4.0) en el `README.md` principal cuando se escriba (fase 6).
