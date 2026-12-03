# Fixtures: respuestas reales del WFS INSPIRE del Catastro

Los tests de `catastro.py` usan estas respuestas guardadas: **ningún test llama al Catastro real**.

## Origen y licencia

- **Fuente:** servicio WFS INSPIRE de Parcela Catastral de la **Dirección General del Catastro**, `http://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx`.
- **Licencia:** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), según los metadatos INSPIRE del servicio. Atribución: «Fuente: Dirección General del Catastro».
- **Licencia de acceso y uso** publicada por el Catastro: <https://www.catastro.hacienda.gob.es/webinspire/index.html#licencia> (descripción en PDF: <https://www.catastro.hacienda.gob.es/webinspire/documentos/Licencia.pdf>).
- Los datos catastrales cambian con el tiempo. Estas respuestas son las del **2026-12-03**; volver a pedirlas puede dar otras.

## Cómo se obtuvieron

Con `curl --max-time 60 -A "fixtures-catastro/1.0" -D <fichero>.headers.txt -o <fichero>`, una petición cada vez. Todas comparten `service=wfs&version=2&request=getfeature&srsname=EPSG::4258`.

- **Cuerpo:** se guarda sin modificar.
- **Cabeceras** (`.headers.txt`): se guardan las de la respuesta, **sin la línea `Set-Cookie`** (una cookie de sesión del balanceador, que no hace falta publicar).
- **Finales de línea:** `.gitattributes` evita que git los convierta.

| Fichero | Petición (además de los parámetros comunes) | HTTP | Tamaño | Tiempo | Contenido | Uso en los tests |
|---|---|---|---|---|---|---|
| `bbox_pinarejos.xml` | P-01. `typenames=cp:CadastralParcel&bbox=40.24772096,-2.08679277,40.25136616,-2.08147808` (bbox de «Los Pinarejos» con `geo.bbox_catastro`) | 200 | 43 340 B | 0,69 s | `FeatureCollection`, 19 parcelas | Estado `ok`, parseo, lat/lon, cruce con la finca |
| `parcela_27023A14100219.xml` | P-02. `STOREDQUERIE_ID=GetParcel&refcat=27023A14100219` (Lugo) | 200 | 4 246 B | 0,08 s | `FeatureCollection`, 1 parcela, `areaValue` 18 409 m² | `GetParcel`, huso 29 |
| `parcela_38043A01700438.xml` | P-03. `STOREDQUERIE_ID=GetParcel&refcat=38043A01700438` (Tenerife) | 200 | 27 652 B | 0,18 s | `FeatureCollection`, 1 parcela, `areaValue` 1 944 084 m² | `GetParcel`, huso 28 |
| `bbox_mar.xml` | P-04. `typenames=cp:CadastralParcel&bbox=39.00000000,1.00000000,39.00100000,1.00100000` (mar entre Valencia e Ibiza) | 200 | 313 B | 0,09 s | `ExceptionReport`: «No records founded for BBOX and SRS provided» | Estado `vacio` |
| `bbox_pamplona.xml` | P-08. `typenames=cp:CadastralParcel&bbox=42.81200000,-1.64700000,42.81300000,-1.64600000` (centro urbano de Pamplona; 2026-12-03) | 200 | 313 B | 0,12 s | `ExceptionReport`: «No records founded for BBOX and SRS provided». **Idéntico byte a byte a `bbox_mar.xml`**: Navarra no está en el servicio de la D.G. del Catastro (catastro foral), y la respuesta no permite distinguirlo de una zona sin parcelas | Estado `vacio` con la pista de País Vasco y Navarra en el `motivo` |
| `bbox_mal_formado.xml` | P-05. `typenames=cp:CadastralParcel&bbox=abc` | 200 | 301 B | 0,07 s | `ExceptionReport`: «One or more BBOX values are null» | Estado `fallida` con un `ExceptionReport` real |
| `parcela_inexistente.xml` | P-06. `STOREDQUERIE_ID=GetParcel&refcat=00000A00000000` | 200 | 332 B | 0,07 s | `ExceptionReport`: «No se ha encontrado la parcela 00000A00000000 para el huso 4258» | Referencia inexistente |
| `extracto_casos_especiales.xml` | **Extracto** de P-07 (`typenames=cp:CadastralParcel&bbox=40.22500000,-2.10900000,40.27500000,-2.05900000`, 4,4 MB y 45,6 s, que no se versiona) | — | 14 914 B | — | 4 parcelas copiadas **sin modificar** de P-07: `16172A00909004` (multipolígono), `16172A01000179` (con hueco), `7341002WK7574S` y `7445401WK7574N` (**geometría no válida**). El contenedor `FeatureCollection` se ha regenerado (con `numberMatched`/`numberReturned` = 4) | Multipolígonos, huecos y parcelas no válidas |

## SHA-256

```
59585f53911ad2d9d4149db7eb81ac405ba4a981beb0cbf7276df82ccf64ad6f  bbox_mal_formado.xml
7307c7fafe7d086135136aaa3245c266df0d3d9e012dfc242fe574569c04d1bf  bbox_mar.xml
7307c7fafe7d086135136aaa3245c266df0d3d9e012dfc242fe574569c04d1bf  bbox_pamplona.xml
2ee00f8273099b702de10195337ccb826af0fa5806f2aed0d143a4bedde66000  bbox_pinarejos.xml
2975d0126b3a571e8de9b8d508292d1b08d43da035ca14d6a581284f03608e8a  extracto_casos_especiales.xml
6c9592c9c971e4a037f7e04536b8afe4d2d51b7aab2657172289d80c632597b0  parcela_27023A14100219.xml
e8f3a992a93d4a830a5deff4076bcb426680f0de412118d7bc6226e3d22fcc21  parcela_38043A01700438.xml
3d04b509fc7c7b5d59345959508097278045df0808ca0e3a3e6f6586ac5b5563  parcela_inexistente.xml
```
