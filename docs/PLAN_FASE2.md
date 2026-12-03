# Plan — Fase 2: `backend/app/catastro.py` y sus tests

> **Estado:** APROBADO el 2026-12-03 con los cambios de §0. Peticiones P-01 a P-07 hechas y §3 verificado (2026-12-03). Aún no hay código del parser.
> **Fecha:** 2026-12-03.
> **Fuentes:** `docs/ENUNCIADO.md` (citado como `E:línea`), `CLAUDE.md` (`C:§sección`) y `docs/PLAN_FASE1.md` (`P1:ID`).
>
> **Cómo revisar este documento (instrucciones para una IA revisora):**
> 1. Cada requisito `R2-xx` cita su fuente. Comprueba que la cita existe y dice eso.
> 2. Cada requisito tiene función `F2-xx` y test `T2-xx` en la matriz (§5).
> 3. Las afirmaciones sobre el formato del Catastro que aún **no** se han comprobado están marcadas como `V-xx` (§3) y se verificarán con las peticiones `P-xx` (§4). Nada del plan debe darlas por ciertas antes de eso.
> 4. Las decisiones `D2-xx` (§6) están abiertas hasta que José Ángel las apruebe.

---

## 0. Cambios pedidos en la aprobación

| ID | Cambio | Dónde |
|---|---|---|
| A2-1 | D2-04 separado en dos casos. **Error de lectura del GML** (falta `posList`, número impar de coordenadas, `uom` raro) → capa `fallida`, en `catastro.py`. **Geometría no válida** → `catastro.py` no decide (no conoce la finca): devuelve la parcela marcada como no válida, y decide el paso que une Catastro y geo: si toca la finca → `fallida`; si no → se ignora y se anota en `detalle`. `ParcelaInvalida` de `geo.cruzar_parcelas` tiene que acabar en `fallida`, nunca en un error 500. | F2-04, F2-12, D2-04, T2-17 a T2-20 |
| A2-2 | Medir cuánto tardan P-01 y P-07 y proponer el timeout con esas cifras. | V-09, D2-02 |
| A2-3 | Limitación: País Vasco y Navarra no están en el servicio de la D.G. del Catastro (darán `vacio`). Si el bbox cae allí, decirlo en el `motivo`. | F2-13, T2-16, §8 |
| A2-4 | Licencia: CC BY 4.0, D.G. del Catastro (metadatos INSPIRE del WFS). Versionar los fixtures con esa atribución y enlazar la licencia de la web INSPIRE del Catastro. | V-11, `backend/tests/fixtures/README.md` |
| A2-5 | Resto de decisiones: según la recomendación. Peticiones P-01 a P-07 autorizadas. | §4, §6 |

## 1. Requisitos

| ID | Requisito | Fuente |
|---|---|---|
| R2-01 | La URL base del WFS se configura con la variable de entorno `CATASTRO_WFS_URL` (la usarán para simular fallos). | E:141, C:§Servicio del Catastro |
| R2-02 | Consulta por rectángulo: `service=wfs&version=2&request=getfeature&typenames=cp:CadastralParcel&srsname=EPSG::4258&bbox=LAT_MIN,LON_MIN,LAT_MAX,LON_MAX`, con la **latitud primero**. | E:45–49 |
| R2-03 | Consulta por referencia: `service=wfs&version=2&request=getfeature&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=...`. | E:51–55 |
| R2-04 | De cada `cp:CadastralParcel`: `cp:nationalCadastralReference`, `cp:areaValue` (m²) y `gml:posList`. Los vértices vienen en pares (lat, lon) y hay que darles la vuelta. | E:57, C:§Servicio del Catastro |
| R2-05 | No fiarse del código HTTP: casi siempre es 200. | E:59 |
| R2-06 | `FeatureCollection` con parcelas → `ok`. | E:63 |
| R2-07 | `ExceptionReport` con «No records founded» → `vacio`. | E:64 |
| R2-08 | Cualquier otro `ExceptionReport`, HTTP ≠ 200, respuesta que no es XML o tiempo de espera agotado → `fallida`, con su `motivo`. | E:65, C:§Servicio del Catastro |
| R2-09 | Si el Catastro falla, la finca se guarda igualmente, con la capa `catastro` en `fallida` y su motivo. `catastro.py` no lanza excepciones por fallos del servicio: devuelve el estado. | E:141, C:§Servicio del Catastro |
| R2-10 | Tests sin red: XML guardados en `tests/fixtures` y `respx` / `CATASTRO_WFS_URL`. Cubrir los tres estados, el timeout y la respuesta no XML. | E:143, C:§Forma de trabajar 3 |
| R2-11 | Funcionar con cualquier finca de España (multipolígonos y huecos en las parcelas, si los hay). | E:139 |
| R2-12 | Mensajes (`motivo`) comprensibles para alguien que no es informático. | E:145, C:§Frontend |

---

## 2. Funciones previstas en `backend/app/catastro.py`

Las parcelas salen en **EPSG:4258 con orden (lon, lat)**, la convención de la fase 1, listas para `geo.cruzar_parcelas`.

| ID | Firma (orientativa) | Qué hace | Req. |
|---|---|---|---|
| F2-01 | `url_base() -> str` | Lee `CATASTRO_WFS_URL` **en cada llamada** (no al importar, para que los tests y los revisores puedan cambiarla). Por defecto `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx` (D2-01). | R2-01 |
| F2-02 | `parametros_bbox(bbox) -> dict` | Parámetros de la consulta por rectángulo. Recibe la tupla de `geo.bbox_catastro` (latitud primero) y la formatea con 8 decimales (~1 mm). | R2-02 |
| F2-03 | `parametros_parcela(refcat) -> dict` | Parámetros de `GetParcel`. Comprueba antes que `refcat` tiene el formato esperado (D2-07): quita espacios de los extremos, pasa a mayúsculas y exige 14 o 20 letras o dígitos ASCII; si no, `ReferenciaNoValida` con un mensaje llano. | R2-03 |
| F2-03b | `url_peticion(parametros) -> str` | **Añadida en el commit 4.** URL completa = `url_base()` + parámetros, combinando la query de `CATASTRO_WFS_URL` sin duplicar claves (sin distinguir mayúsculas; las nuestras mandan). Se construye como texto con `urlencode(safe=":,")` y **no** con `params=` de `httpx`, porque se comprobó (httpx 0.29.0) que `params=` **sustituye** la query de la URL en vez de combinarla, y que codifica `:` y `,` como `%3A` y `%2C`. Así la URL es idéntica a la de P-01 a P-08, y `httpx.URL` la deja tal cual. | R2-01, R2-02, D2-01 |
| F2-04 | `@dataclass ParcelaCatastro(refcat, area_catastro_m2, geometria, motivo_no_valida)` | Una parcela: geometría en (lon, lat). Si la geometría no es válida, `motivo_no_valida` lleva `explain_validity` y la parcela **se devuelve igual**, sin reparar (A2-1). | R2-04 |
| F2-05 | `@dataclass ResultadoCapa(estado, motivo, parcelas, detalle)` | `estado` ∈ {`ok`, `vacio`, `fallida`}. `motivo` en lenguaje llano; `detalle` técnico (código HTTP, texto del `ExceptionReport`) para el log y como campo extra de la API (D2-05). **Implementado (commit 6):** con estado `ok`, `motivo` es `None` (no hay nada que explicar). | R2-06…R2-09, R2-12 |
| F2-06 | `interpretar_respuesta(status_http, cuerpo: bytes) -> ResultadoCapa` | **Función pura**, sin red: aplica la tabla del enunciado. Es la que más se prueba con los fixtures. `ExceptionReport` y `ExceptionText` se reconocen por su **nombre local**, con o sin namespace (pedido por José Ángel): el enunciado define el caso por el nombre y el texto, y el servidor simulado de los revisores puede no usar el de OWS 1.1. El texto «no records found» tiene que estar en un `ExceptionText`. | R2-05…R2-08 |
| F2-07 | `parsear_parcelas(raiz) -> list[ParcelaCatastro]` | Recorre los `cp:CadastralParcel`: refcat, `areaValue` (comprueba `uom`), y todas las superficies (`gml:PolygonPatch` o `gml:Polygon`) con `gml:exterior` y `gml:interior`. **Implementado (commit 5) de forma estricta**: cualquier cosa que no cuadre con §3 lanza `GMLIlegible` con la referencia de la parcela (o su `gml:id` si falta la refcat), y el commit 6 lo convertirá en `fallida`. Comprueba además: un solo `cp:CadastralParcel` por `wfs:member`, `areaValue` numérico y ≥ 0, `srsName` de EPSG:4258 en la geometría, en cualquiera de sus formas habituales (`http(s)://www.opengis.net/def/crs/EPSG/0/4258`, `urn:ogc:def:crs:EPSG::4258`, `EPSG:4258`, `EPSG::4258`); con otro CRS, o con la forma antigua `…/gml/srs/epsg.xml#4258` (orden de ejes ambiguo), invertir los pares sería un error, anillos cerrados (shapely los cerraría solo, añadiendo un lado que el Catastro no ha dado) y con ≥ 4 vértices. Una parte → `Polygon`; varias → `MultiPolygon`. | R2-04, R2-11 |
| F2-08 | `poslist_a_coordenadas(texto, dimension) -> list[tuple[lon, lat]]` | Parte el `posList`, comprueba que el número de valores es múltiplo de la dimensión e **invierte** cada par (lat, lon) → (lon, lat) (directamente, sin `geo.invertir_ejes`). **Tolerante** con lo que no cambia el resultado: `count` y `srsDimension` son opcionales (sin `srsDimension` en el `posList` se hereda el de la geometría y, si no hay, se toma 2); `count` se comprueba solo si viene. **Estricto** con lo que sí lo cambia: número par de valores, números finitos, anillo cerrado y `srsDimension` explícito distinto de 2 → error. | R2-04 |
| F2-09 | `consultar_bbox(geometria) -> ResultadoCapa` | `geo.bbox_catastro` → petición `httpx` con timeout → `interpretar_respuesta`. Captura timeout y errores de conexión → `fallida`. **Nunca lanza** por fallos del servicio. **Implementado (commit 6):** el timeout de `httpx` es **por fase** (conectar, y como máximo ese tiempo entre dos bloques de datos), no un límite del total; para el caso medido (P-07, primer byte a los 44,7 s) actúa igual. Se siguen **hasta 3 redirecciones** (pedido por José Ángel: una http → https no es un fallo del servicio); con más, `fallida` (`TooManyRedirects`), y si la última respuesta no es 200, `fallida` con su código. `CATASTRO_TIMEOUT_S` y `CATASTRO_WFS_URL` mal configuradas (no numérico o ≤ 0; sin esquema http(s) o sin servidor) → `fallida` con un motivo de configuración, **sin hacer la petición** y sin sustituir el valor en silencio. | R2-08, R2-09 |
| F2-10 | `consultar_parcela(refcat) -> ResultadoCapa` | Igual con `GetParcel` (lo usa la Parte A para Lugo y Tenerife). | R2-03, R2-09 |
| F2-12 | `analisis.analizar_catastro(finca) -> (ResultadoCapa, ResultadoCruce \| None)` (módulo nuevo `app/analisis.py`, el paso que une Catastro y geo) | `consultar_bbox`. Si `ok`: parcelas no válidas que **tocan** la finca → capa `fallida` («El Catastro devuelve la parcela X con un límite mal dibujado…»); las que no la tocan → se ignoran y se anotan en `detalle`. Para saber si la tocan sin repararla: `intersects` sobre la geometría tal cual; si GEOS no puede evaluarlo, se considera que la toca (lo prudente). Después `geo.cruzar_parcelas` con las válidas; `ParcelaInvalida` (o cualquier error de geometría) → `fallida`, **nunca** una excepción hacia la API. **Implementado (commit 7):** recibe la finca en EPSG:4258 (lon, lat) ya validada; capturados `ParcelaInvalida`, `ShapelyError` (incluye `GEOSException`), `ProjError` y `ValueError`. Si la capa es `vacio` o `fallida` no se cruza y se devuelve tal cual. Si la capa es `ok` pero ninguna parcela llega a cruzarse con la finca (por ejemplo, una finca dentro de un hueco del Catastro), la capa sigue en `ok` y el cruce queda vacío, con `sin_cubrir_m2` = superficie de la finca. **Ajuste (pedido por José Ángel, junto con la Parte A):** en ese caso la capa lleva un `motivo` en lenguaje llano («El Catastro tiene parcelas en los alrededores, pero ninguna dentro del límite de la finca…»); con parcelas cruzadas, `motivo` sigue siendo `None`. La lógica se separó en `analizar_capa(finca, capa)`, que la Parte A reutiliza en modo `--offline`. **Ajuste al probar la app (fase 5):** una finca grande alrededor de Villalba de la Sierra quedaba en `fallida` por `7445401WK7574N`, un resto degenerado de ~2 m con `areaValue` 0 (V-13). Ahora una parcela no válida con `areaValue` = 0 se ignora aunque toque la finca y se anota en `detalle`; con `areaValue` > 0 la capa sigue en `fallida` (T2-17b y T2-17c, con el extracto real). Además, `ResultadoCapa` lleva `origen` cuando la capa es `fallida`: `servicio` (el Catastro no respondió bien, `catastro.py`) o `analisis` (respondió, pero el cruce no se pudo completar, `analisis.py`). La API lo devuelve como campo añadido de la capa, y el frontend lo usa para el título («No se ha podido consultar el Catastro» o «No se ha podido completar el análisis del Catastro»). | R2-08, R2-09, A2-1 |
| F2-13 | `posible_zona_foral(bbox) -> bool` | Rectángulos lon/lat aproximados de País Vasco y Navarra. Si el estado es `vacio` y el bbox cae allí, el `motivo` lo dice (A2-3). Es una pista, no una afirmación: los rectángulos incluyen también partes de provincias vecinas. | R2-12, A2-3 |
| F2-11 | `_parser_xml_seguro()` | `lxml.etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)`: el XML viene de fuera (y en las pruebas, de un servidor que no controlamos), así que no se resuelven entidades ni DTD externas (XXE). Lo usa `leer_xml(cuerpo: bytes)`, que además **rechaza cualquier XML con DOCTYPE** (el Catastro no lo usa nunca) y la respuesta vacía, con `GMLIlegible`. | R2-08 |

**Orden en `interpretar_respuesta`:**
1. HTTP ≠ 200 → `fallida` («El Catastro no ha respondido correctamente», detalle `HTTP 503`).
2. El cuerpo no se puede leer como XML → `fallida` («El Catastro ha devuelto una respuesta que no se puede leer»).
3. Raíz `ExceptionReport`: si algún `ExceptionText` contiene «No records founded» → `vacio`; si no → `fallida` con el texto en `detalle`.
4. Raíz `FeatureCollection` → `parsear_parcelas`. Con parcelas → `ok` (aunque alguna tenga la geometría no válida: eso lo decide F2-12). Si una parcela no se puede **leer** → `fallida` (D2-04). Si no tiene parcelas → `vacio` (D2-03).
5. Cualquier otra raíz → `fallida`.

---

## 3. Formato del Catastro: verificado con las peticiones del 2026-12-03

Antes eran afirmaciones sin verificar. Resultado de comprobar cada una con P-01 a P-07 (detalle de cada respuesta en §4 y en `backend/tests/fixtures/README.md`):

| ID | Afirmación | Resultado |
|---|---|---|
| V-01 | Raíz `wfs:FeatureCollection` (WFS 2.0) con `wfs:member` → `cp:CadastralParcel` | **Confirmado.** `{http://www.opengis.net/wfs/2.0}FeatureCollection`, con atributos `numberMatched`, `numberReturned` y `timeStamp`. |
| V-02 | Espacios de nombres | **Confirmado:** `gml` = `http://www.opengis.net/gml/3.2`; `cp` = `http://inspire.ec.europa.eu/schemas/cp/4.0`; `wfs` = `http://www.opengis.net/wfs/2.0`; `ows` = `http://www.opengis.net/ows/1.1` (en los `ExceptionReport`). |
| V-03 | Ruta de la geometría | **Confirmado:** `cp:geometry/gml:MultiSurface/gml:surfaceMember/gml:Surface/gml:patches/gml:PolygonPatch/gml:exterior` (y `gml:interior`) `/gml:LinearRing/gml:posList`. Los multipolígonos llevan varios `surfaceMember` (en P-07 hay 2 parcelas así). |
| V-04 | `posList` con `srsDimension="2"` y pares (lat, lon) | **Confirmado.** Leídos como (lat, lon) e invertidos, Pinarejos cae en lon −2,087…−2,081 y lat 40,247…40,251; Lugo en lon −7,62, lat 42,93; Tenerife en lon −16,40, lat 28,44. |
| V-05 | `cp:areaValue` con `uom="m2"` | **Confirmado** en todas las parcelas (1 936 en P-07). |
| V-06 | Sin parcelas → `ExceptionReport` con «No records founded», HTTP 200 | **Confirmado.** Texto exacto: «No records founded for BBOX and SRS provided», `exceptionCode="OperationProcessingFailed"`, en `<![CDATA[...]]>`. |
| V-07 | Otros errores → `ExceptionReport` con HTTP 200 y otro texto | **Confirmado** con P-05: «One or more BBOX values are null», mismo `exceptionCode`. **El `exceptionCode` no sirve para distinguir `vacio` de `fallida`**: hay que mirar el texto. |
| V-08 | `GetParcel` de una referencia que no existe | **Resuelto:** `ExceptionReport` con «No se ha encontrado la parcela 00000A00000000 para el huso 4258». No contiene «No records founded» → según la tabla del enunciado es `fallida` (D2-06). |
| V-09 | Límite de tamaño y tiempos | **Sin límite visible** con 0,05° × 0,05°: P-07 devolvió 1 937 parcelas (4,4 MB) con HTTP 200, pero tardó **45,6 s** (primer byte a los 44,7 s: el tiempo es del servidor, no de la descarga). P-01 (19 parcelas) tardó **0,69 s**. Una sola medición de cada uno. Ver D2-02. |
| V-10 | Codificación | **Inconsistente:** el XML declara `encoding="ISO-8859-1"`, la cabecera HTTP dice `charset=utf-8`, y los únicos bytes no ASCII (en un comentario: «precisión») están en UTF-8. Los campos que se leen (refcat, `areaValue`, `posList`) son ASCII, así que no afecta. Se parsean los **bytes** con `lxml`, que sigue la declaración del XML; no se decodifica antes como texto. |
| V-11 | Licencia | **Resuelto (A2-4):** CC BY 4.0, D.G. del Catastro, según los metadatos INSPIRE del servicio (comprobado por José Ángel). La web INSPIRE del Catastro tiene una sección «Licencia de acceso y uso»: <https://www.catastro.hacienda.gob.es/webinspire/index.html#licencia> (PDF: `documentos/Licencia.pdf`, no descargado). Los XML incluyen el comentario «Parcela Catastral de la D.G. del Catastro». |
| V-12 | **Nuevo.** `numberReturned` coincide con el número de parcelas | **No siempre:** en P-07, `numberReturned="1937"` pero hay 1 936 `wfs:member`, todos `CadastralParcel` y sin refcats repetidas. En P-01 a P-03 coincide. **No se usa `numberReturned` para validar nada**; se cuentan los `member`. |
| V-13 | **Nuevo.** Geometrías no válidas en datos reales | **Existen.** En P-07, 2 de 1 936: `7341002WK7574S` («Ring Self-intersection», `areaValue` 2 567) y `7445401WK7574N` («Self-intersection», multipolígono degenerado de ~2 m con `areaValue` 0). **En P-01 (Pinarejos), P-02 y P-03, todas son válidas.** P-07 tiene también 14 parcelas con huecos. |
| V-14 | País Vasco y Navarra devuelven `vacio` (A2-3) | **Confirmado con P-08** (bbox de ~100 m en el centro urbano de Pamplona, 2026-12-03): HTTP 200, 313 B, 0,12 s, «No records founded for BBOX and SRS provided». La respuesta es **idéntica byte a byte** a la del mar (P-04), así que no se puede distinguir «zona foral» de «sin parcelas» por el contenido: la pista del `motivo` sale de los rectángulos de F2-13. Fixture `bbox_pamplona.xml`. País Vasco no se ha comprobado con una petición. |

## 4. Peticiones reales al Catastro (pendientes de tu confirmación)

**No se hará ninguna hasta que lo confirmes.** Cada respuesta se guarda tal cual (bytes sin tocar) en `backend/tests/fixtures/`, con el código HTTP y las cabeceras en un `.headers.txt` al lado, y se anota en `backend/tests/fixtures/README.md` la URL exacta, la fecha y para qué sirve.

Base: `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx` (la del enunciado, E:48). Común a todas: `service=wfs&version=2&request=getfeature&srsname=EPSG::4258`.

| ID | Para qué | URL completa | Fixture |
|---|---|---|---|
| P-01 | `ok` con varias parcelas: las de Pinarejos (Parte A, pregunta 2). bbox calculado con `geo.bbox_catastro` sobre la finca transformada con la rejilla del IGN. | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&typenames=cp:CadastralParcel&srsname=EPSG::4258&bbox=40.24772096,-2.08679277,40.25136616,-2.08147808` | `bbox_pinarejos.xml` |
| P-02 | `ok` con una parcela por referencia: Lugo (Parte A, pregunta 3). | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=27023A14100219` | `parcela_27023A14100219.xml` |
| P-03 | Ídem, Tenerife (huso 28). | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=38043A01700438` | `parcela_38043A01700438.xml` |
| P-04 | `vacio`: rectángulo de ~100 m en el mar, entre la costa de Valencia y Ibiza (lat 39,000, lon 1,000). | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&typenames=cp:CadastralParcel&srsname=EPSG::4258&bbox=39.00000000,1.00000000,39.00100000,1.00100000` | `bbox_mar.xml` |
| P-05 | `fallida` con un `ExceptionReport` real que no es «No records founded»: bbox mal escrito. | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&typenames=cp:CadastralParcel&srsname=EPSG::4258&bbox=abc` | `bbox_mal_formado.xml` |
| P-06 | Qué devuelve `GetParcel` con una referencia que no existe (V-08). | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&STOREDQUERIE_ID=GetParcel&srsname=EPSG::4258&refcat=00000A00000000` | `parcela_inexistente.xml` |
| P-07 | **Opcional** (V-09): rectángulo grande, de ~0,05° × 0,05° (~4 × 5,5 km) alrededor de Pinarejos, para saber si hay límite. **Puede ser una respuesta de varios MB**; no se versionaría salvo que sea pequeña o un `ExceptionReport`. | `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx?service=wfs&version=2&request=getfeature&typenames=cp:CadastralParcel&srsname=EPSG::4258&bbox=40.22500000,-2.10900000,40.27500000,-2.05900000` | (solo para mirar; D2-08) |

**Cómo se harían:** una a una, con `curl` (`--max-time 60`, `-D` para guardar las cabeceras), con un `User-Agent` genérico, sin datos personales y con unos segundos de pausa entre ellas. Después te enseño, de cada una: código HTTP, `Content-Type`, tamaño, raíz del XML y número de parcelas.

**Resultados (2026-12-03):**

| ID | HTTP | Tamaño | Tiempo total | Raíz | Parcelas | Fixture |
|---|---|---|---|---|---|---|
| P-01 | 200 | 43 340 B | 0,69 s | `FeatureCollection` | 19 (todas válidas) | `bbox_pinarejos.xml` |
| P-02 | 200 | 4 246 B | 0,08 s | `FeatureCollection` | 1 (`areaValue` 18 409 m²) | `parcela_27023A14100219.xml` |
| P-03 | 200 | 27 652 B | 0,18 s | `FeatureCollection` | 1 (`areaValue` 1 944 084 m²) | `parcela_38043A01700438.xml` |
| P-04 | 200 | 313 B | 0,09 s | `ExceptionReport` | 0: «No records founded for BBOX and SRS provided» | `bbox_mar.xml` |
| P-05 | 200 | 301 B | 0,07 s | `ExceptionReport` | 0: «One or more BBOX values are null» | `bbox_mal_formado.xml` |
| P-06 | 200 | 332 B | 0,07 s | `ExceptionReport` | 0: «No se ha encontrado la parcela … para el huso 4258» | `parcela_inexistente.xml` |
| P-07 | 200 | 4 431 695 B | **45,6 s** | `FeatureCollection` | 1 936 (2 no válidas, 14 con hueco, 2 multipolígono) | No se versiona; extracto de 4 parcelas en `extracto_casos_especiales.xml` |
| P-08 | 200 | 313 B | 0,12 s | `ExceptionReport` | 0: «No records founded…», idéntica a P-04 (Navarra, catastro foral) | `bbox_pamplona.xml` |

Las cabeceras se guardan sin `Set-Cookie`. Un `.gitattributes` evita que git cambie los finales de línea de los XML.

P-08 (autorizada después): `typenames=cp:CadastralParcel&bbox=42.81200000,-1.64700000,42.81300000,-1.64600000`, centro urbano de Pamplona, para verificar V-14.

**Sin petición real** (simulados con `respx`): HTTP ≠ 200, respuesta que no es XML (HTML de error), timeout y error de conexión. No hace falta provocarlos en el servicio real.

---

## 5. Tests y trazabilidad

Fichero `backend/tests/test_catastro.py`. Ninguno usa la red: `respx` intercepta `httpx` y falla si se escapa alguna petición (`assert_all_mocked`).

| ID | Entrada | Resultado esperado | Req. |
|---|---|---|---|
| T2-01 | `CATASTRO_WFS_URL` con un host inventado (`monkeypatch.setenv`) + `respx` sobre ese host | La petición va a ese host, no al Catastro real | R2-01 |
| T2-02 | `parametros_bbox` con el bbox de Pinarejos | `bbox=40.24772096,-2.08679277,...`: **latitud primero**; el resto de parámetros como en E:48 | R2-02 |
| T2-03 | `parametros_parcela("27023A14100219")` | Parámetros como en E:54, con `STOREDQUERIE_ID` escrito así | R2-03 |
| T2-04 | Fixture P-01 → `interpretar_respuesta(200, ...)` | `ok`; refcats, `areaValue` y número de parcelas iguales a los del fixture (contados aparte, no con el parser) | R2-04, R2-06 |
| T2-05 | **Test lat/lon**: parcelas del fixture P-01 | Todas las coordenadas con x ∈ [−2,2; −2,0] (lon) e y ∈ [40,2; 40,3] (lat). Además, al menos una parcela **se cruza con Pinarejos** (`geo.cruzar_parcelas` no vacío). Falla si no se invierten los pares | R2-04 |
| T2-06 | Fixtures P-02 y P-03 | `ok`, una parcela cada uno, refcat y `areaValue` correctos; coordenadas dentro de Lugo (lon ~−7,5) y de Tenerife (lon ~−16,5) | R2-04 |
| T2-07 | Fixture P-04 | `vacio`, sin parcelas | R2-07 |
| T2-08 | Fixture P-05 | `fallida`; el texto del `ExceptionReport` queda en `detalle`, no en `motivo` | R2-08, R2-12 |
| T2-09 | Fixture P-06 | Según lo que devuelva (V-08) y D2-06 | R2-03, R2-08 |
| T2-10 | **Parametrizado**, con `respx`: HTTP 500 y 503 con cuerpo XML válido; HTTP 200 con HTML; HTTP 200 vacío; `httpx.TimeoutException`; `httpx.ConnectError` | Siempre `fallida`, con `motivo` legible y sin lanzar excepción | R2-05, R2-08, R2-09 |
| T2-11 | HTTP **500 con un `FeatureCollection` válido** | `fallida`: manda el código HTTP (orden de §2) | R2-05, R2-08 |
| T2-12 | `extracto_casos_especiales.xml` (parcelas **reales**) | `16172A00909004` → `MultiPolygon` de 2 partes; `16172A01000179` → `Polygon` con 1 hueco; las dos no válidas se devuelven con `motivo_no_valida`, sin reparar; estado `ok` | R2-11, A2-1 |
| T2-13 | Fixtures sintéticos mínimos (generados en el test a partir de `parcela_27023A14100219.xml`, cambiando una sola cosa): `posList` con número impar de valores, sin `posList`, sin `areaValue`, `uom` distinto de `m2` | `fallida`, indicando la parcela en `detalle` (D2-04) | R2-04 |
| T2-14 | XML con una entidad externa (`<!DOCTYPE ... SYSTEM "file:///...">`) | No se resuelve; `fallida`, sin leer ficheros locales | R2-08 |
| T2-16 | `respx` devuelve `bbox_mar.xml` para un bbox en Pamplona; y otro en Cuenca | Los dos `vacio`; el de Pamplona menciona País Vasco y Navarra en el `motivo`, el de Cuenca no | R2-12, A2-3 |
| T2-17 | `analizar_catastro` con `respx` devolviendo `extracto_casos_especiales.xml` y una finca que **toca** `7341002WK7574S` | Capa `fallida`; el `motivo` nombra la parcela; ninguna excepción | A2-1 |
| T2-18 | Igual, con una finca que **no toca** las parcelas no válidas | Capa `ok`; las no válidas aparecen en `detalle` como ignoradas; el cruce se hace con las demás | A2-1 |
| T2-19 | `geo.cruzar_parcelas` forzado a lanzar `ParcelaInvalida` (con `monkeypatch`) | `analizar_catastro` devuelve `fallida`, no lanza | A2-1, R2-09 |
| T2-20 | `analizar_catastro` con `respx` devolviendo `bbox_pinarejos.xml` y la finca Pinarejos | `ok`; `sum(pct_finca)` ≈ 100 (o, si no, `sin_cubrir_m2` lo explica) | R2-06 |
| T2-15 | El timeout configurado | `httpx` se llama con el timeout de D2-02 (con `respx` y un `side_effect` que comprueba la petición) | R2-08 |

| Req. | Tests |
|---|---|
| R2-01 | T2-01 |
| R2-02 | T2-02 |
| R2-03 | T2-03, T2-09 |
| R2-04 | T2-04, T2-05, T2-06, T2-13 |
| R2-05 | T2-10, T2-11 |
| R2-06 | T2-04, T2-20 |
| R2-07 | T2-07 |
| R2-08 | T2-08, T2-09, T2-10, T2-11, T2-14, T2-15, T2-17, T2-19 |
| R2-09 | T2-10, T2-19 |
| R2-10 | Todos: sin red |
| R2-11 | T2-12 |
| A2-1 | T2-12, T2-17, T2-18, T2-19 |
| A2-3 | T2-16 |
| R2-12 | T2-08, T2-10, T2-16 |

---

## 6. Decisiones para José Ángel

| ID | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D2-01 | Qué contiene `CATASTRO_WFS_URL` | (a) Solo el endpoint (`http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx`); los parámetros los pone el código. (b) La URL con `service=...&version=...` ya puestos. | **(a)**, y si trae query se **combina** con la nuestra sin duplicar. Valor por defecto, el del enunciado; documentado en `.env.example`. |
| D2-02 | Timeout (A2-2) | Valor por defecto, con las mediciones de V-09 | **Decidido por José Ángel: 30 s**, configurable con `CATASTRO_TIMEOUT_S`. **Justificación:** es una plataforma forestal y se prefiere cubrir fincas grandes. **Mediciones** (una de cada): P-01 (19 parcelas) 0,69 s; P-07 (1 937 parcelas) 45,6 s, con el primer byte a los 44,7 s, es decir, tiempo del servidor, unos **23 ms por parcela**. Extrapolando de forma lineal, 30 s cubren rectángulos de unas 1 300 parcelas; uno como P-07 acabaría en `fallida`. **Coste:** si el Catastro no responde, la API tarda **30 s** en contestar (el análisis es síncrono), y la finca se guarda con la capa `fallida`. **Para la fase del frontend:** el formulario debe avisar de que la consulta al Catastro puede tardar hasta 30 s (ver §8). |
| D2-03 | `FeatureCollection` **sin** parcelas (no está en la tabla del enunciado) | `vacio` o `fallida` | **`vacio`**: es una respuesta correcta sin datos. Se documenta. |
| D2-04 | Parcelas que no se pueden leer o no son válidas | — | **Decidido (A2-1):** error de lectura → `fallida` en `catastro.py`; geometría no válida → la decide `analizar_catastro` (F2-12) según toque o no la finca. Nunca se repara. |
| D2-05 | Dónde va el detalle técnico | Solo `motivo` (llano), o `motivo` + campo extra `detalle` | **`motivo` + `detalle`** (el contrato permite añadir campos, nunca quitar). El frontend muestra `motivo`. |
| D2-06 | `GetParcel` de una referencia que no existe | V-08: devuelve «No se ha encontrado la parcela …», que no es «No records founded». (a) `fallida`, aplicando la tabla del enunciado al pie de la letra. (b) `vacio`, porque en la práctica significa «no hay datos». | **(a) `fallida`**, con el motivo «No existe ninguna parcela con la referencia …». Sigue la tabla, que es lo que comprobarán automáticamente. Solo afecta a `GetParcel` (Parte A). |
| D2-07 | Validar el formato de `refcat` antes de pedirla | No validar, o exigir 14 (o 20) caracteres alfanuméricos | **Validar** 14 o 20 alfanuméricos: evita mandar texto arbitrario en la URL. |
| D2-08 | Rectángulos grandes (V-09) | (a) Una sola petición; si el Catastro da error, `fallida` con el motivo. (b) Partir el rectángulo en trozos y unir los resultados. | **(a)** en esta fase, y documentarlo como limitación. Hacer P-07 para saber dónde está el límite. (b) solo si sobra tiempo. |
| D2-09 | Versionar en un repo público las respuestas reales del Catastro | Versionarlas con atribución, o generar fixtures sintéticos con la misma estructura | **Versionarlas con atribución**, **si** la licencia lo permite (V-11). Si no, sintéticos. |
| D2-10 | Coincidencia del texto «No records founded» (texto real en V-06) | Exacta, o insensible a mayúsculas y aceptando también «No records found» | **Contiene «no records found»** sin distinguir mayúsculas (cubre las dos variantes). Se documenta. |
| D2-11 | Reintentos ante timeout o 5xx | Ninguno, o uno | **Ninguno**: la finca se guarda igual con `fallida`; un reintento duplica el tiempo de espera de la API. |
| D2-12 | Dependencias nuevas | `httpx`, `lxml`, `respx`, con versión fijada | Las tres, con la versión que instale `pip` hoy, fijada en `requirements*.txt`. |

---

## 7. Alternativas descartadas

| Alternativa | Motivo |
|---|---|
| `requests` en lugar de `httpx` | `respx` simula `httpx` de forma directa y sin red; además `httpx` tiene timeouts explícitos. |
| `xml.etree` de la biblioteca estándar | Peor manejo de espacios de nombres y sin las opciones de seguridad de `lxml` que se usan aquí. |
| `OWSLib` (cliente WFS) | Más dependencias y lógica que no controlamos; el enunciado da las URLs exactas. |
| Decidir el estado por el código HTTP o por el `Content-Type` | El enunciado (E:59) dice que no basta; se decide por el contenido. |
| Buscar elementos por nombre local ignorando el espacio de nombres | Más tolerante, pero puede leer elementos que no son los que creemos. Se usan las URIs exactas del fixture (V-02). |
| Grabar las respuestas con una librería tipo VCR | Más magia; los ficheros XML a mano son más fáciles de leer y de explicar. |
| Llamar al Catastro real en algún test, aunque sea marcado | Prohibido por E:143 y C:§Forma de trabajar 3. |

---

## 8. Limitaciones conocidas

- **País Vasco y Navarra** tienen catastro propio (foral) y no están en el servicio de la D.G. del Catastro: una finca allí da `vacio` (A2-3; Navarra comprobado con P-08, V-14; País Vasco sin comprobar). El `motivo` lo sugiere cuando el bbox cae en esa zona (F2-13).
- **Rectángulos con muchas parcelas y tiempo de respuesta:** el tiempo crece con el número de parcelas (~23 ms por parcela, V-09). Con el timeout de 30 s (D2-02), un rectángulo de más de ~1 300 parcelas acabará en `fallida`, y si el Catastro no responde la API tarda 30 s en contestar. No se parte el rectángulo (D2-08).
- **Nota para la fase 5 (frontend):** el formulario de alta tiene que avisar de que el análisis puede tardar hasta 30 s mientras se consulta al Catastro, y mostrar que está trabajando.
- **Datos que cambian:** los fixtures son del 2026-12-03; el Catastro real puede devolver otras parcelas más adelante.
- `numberReturned` no es fiable (V-12) y la codificación declarada no coincide con la real (V-10); el parser no depende de ninguna de las dos.

## 9. Commits previstos (los hace José Ángel)

1. `chore: dependencias httpx, lxml y respx`
2. `docs: plan de la fase 2 (catastro.py) con el formato verificado`
3. `test: fixtures reales del Catastro con atribución CC BY 4.0`
4. `feat(catastro): URLs de bbox y GetParcel con CATASTRO_WFS_URL` + tests
5. `feat(catastro): parseo del GML de parcelas` + tests
6. `feat(catastro): estados ok/vacio/fallida y consulta con timeout` + tests
7. `feat(analisis): unir Catastro y cruce, parcelas no válidas` + tests

Claude deja cada cambio listo con `pytest` pasando y el mensaje propuesto, y espera al commit antes del siguiente.

## 10. Estado y siguiente paso (2026-12-03)

**Hecho:**
- Plan aprobado con los cambios A2-1 a A2-5; D2-02 cerrada (30 s, `CATASTRO_TIMEOUT_S`).
- Dependencias `httpx` 0.29.0, `lxml` 6.2.1 y `respx` 0.23.1 fijadas (commit `afffbbb`).
- Peticiones P-01 a P-08 hechas; §3 (V-01 a V-14) verificado con sus resultados.
- Fixtures reales con README, SHA-256 y atribución CC BY 4.0 (commit `76e0602`; P-08 añadido después).
- Commit 4 preparado: `app/catastro.py` con F2-01 a F2-03 y `url_peticion` (F2-03b); tests T2-01 a T2-03 en `tests/test_catastro.py`. 89 tests pasan (64 de la fase 1 + 25). El test de T2-02 recorre la cadena completa (finca ED50 → `geo.bbox_catastro` → URL) y compara con la URL exacta de P-01; se comprobó que falla si se intercambian lat y lon en el bbox. La parte de T2-01 que comprueba con `respx` que la petición sale hacia el host configurado va en el commit 6, cuando exista `consultar_bbox`.
- Commit 5 preparado: lectura del GML (F2-04, F2-07, F2-08, F2-11, `leer_xml`, `GMLIlegible`); tests T2-04 a T2-06 y T2-12 a T2-14. 118 tests pasan. Como `interpretar_respuesta` llega en el commit 6, los tests de este commit comprueban `GMLIlegible` (con la parcela en el mensaje) donde el plan dice `fallida`; la conversión a estado se probará en el 6. **Prueba de mutación** (en una copia, sin tocar el repo): no invertir lat/lon, reparar con `make_valid`, no rechazar DOCTYPE, resolver entidades, no exigir anillo cerrado, ignorar huecos y quedarse con la primera parte de un multipolígono hacen fallar al menos un test cada una.
- Commit 6 preparado: `ResultadoCapa`, `interpretar_respuesta`, `consultar_bbox`, `consultar_parcela`, `posible_zona_foral` y `timeout_s`; tests T2-01 (con `respx`), T2-04, T2-06 a T2-11, T2-13 a T2-16. 194 tests pasan, también con un proxy inexistente en `HTTP(S)_PROXY` para comprobar que ninguno sale a la red. Mutaciones (14): de entrada sobrevivieron 3, que señalaron huecos en los tests (un `ok` en zona foral se convertía en `vacio` sin que nada fallara; un error de conexión acababa con el motivo genérico; un `ExceptionReport` de otro namespace daba `fallida` por otro camino). Se añadieron tests y ahora fallan las 14.
- Commit 7 preparado: `app/analisis.py` (`analizar_catastro`) y `tests/test_analisis.py` (T2-17 a T2-20, y que `vacio`/`fallida` no cruzan). 210 tests pasan. Con el fixture P-01 y la finca Pinarejos: 19 parcelas en el bbox, 14 cruzan, `pct_finca` suma 100,0000000 % y `sin_cubrir_m2` = −0,00002 m² (son cifras del fixture; las de `resultados.json` las calcula la Parte A). Mutaciones, solo de la decisión de `fallida` (por tiempo, pedido por José Ángel): 7, todas detectadas (ignorar las no válidas que tocan; `fallida` con cualquier no válida; suponer «no toca» si GEOS no puede evaluarlo; pasar las no válidas al cruce; no capturar errores del cruce; capturar solo `ParcelaInvalida`; cruzar con la capa en `vacio`).
- Revisión antes del commit 6, pedida por José Ángel: `ExceptionReport` por nombre local (test con «No records founded» sin namespace → `vacio`) y hasta 3 redirecciones (test con una 301 a https → `ok`; 3 saltos → `ok`, 4 → `fallida`). 202 tests pasan. Mutaciones de estos dos cambios: las 4 detectadas (una sobrevivió al principio porque el test ponía el texto en un comentario; corregido).
- Revisión antes del commit 5, pedida por José Ángel: (1) se prueba que `srsName` acepta las formas habituales de EPSG:4258 (la expresión regular ya las admitía, pero sin test) y rechaza otros CRS; (2) `count` y `srsDimension` dejan de ser obligatorios. Un test por tolerancia, más tests de que lo estricto se mantiene sin ellos. 132 tests pasan. Mutaciones repetidas (14: las 7 anteriores y 7 sobre lo nuevo: no exigir pares, no comparar `count`, `srsName` solo de una forma o de cualquiera con «4258», ignorar el `srsDimension` heredado, aceptar dimensión ≠ 2, no comprobar `uom`): todas detectadas.
- **Parser sobre P-07 completo** (respuesta del 2026-12-03 guardada fuera del repo, SHA-256 `9670e475…6d22`): lee **las 1 936 parcelas sin error** en 0,13 s; refcats y `areaValue` coinciden uno a uno con un conteo por expresión regular; 1 934 `Polygon` y 2 `MultiPolygon`, 14 con hueco, 2 no válidas (las de V-13); 51 526 vértices, igual a la suma de los `count`; lon −2,125…−2,045 y lat 40,209…40,286.

**Pendiente:**
1. ~~Commit 4~~ (`9c04354`).
2. ~~Commit 5~~ (`8f8db9e`).
3. ~~Commit 6~~ (`61a4865`): estados y consulta con timeout de 30 s (F2-05, F2-06, F2-09, F2-10, F2-13; T2-07 a T2-11, T2-15, T2-16).
4. ~~Commit 7~~ (a la espera del commit de José Ángel): `app/analisis.py`, que une Catastro y cruce (F2-12; T2-17 a T2-20).
5. Añadir `CATASTRO_WFS_URL` y `CATASTRO_TIMEOUT_S` a `.env.example` (fase 4, con la API).
6. Fase 5: aviso de hasta 30 s en el formulario (§8).

Forma de trabajo: un commit cada vez; Claude deja el cambio con `pytest` pasando y el mensaje propuesto, y espera a que José Ángel haga el commit.
