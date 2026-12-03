# CLAUDE.md — Prueba técnica DENDRON (Full Stack)

> Contexto y reglas para Claude Code en este repositorio. Léelo entero antes de tocar nada.
> El enunciado completo está en `docs/ENUNCIADO.md` (no lo subas si la empresa no quiere que sea público; en ese caso, mantenlo fuera del repo o en `.gitignore`).

## Qué estamos construyendo

Demo de una plataforma de gestión forestal que cruza fincas con parcelas reales del Catastro.

- **Parte A:** un comando que calcula las respuestas y genera `resultados.json` con el formato exacto del enunciado, más `RESULTADOS.md` explicando cómo se obtuvo y cómo se comprobó cada respuesta.
- **Parte B:** una aplicación (API + frontend React con mapa) para dar de alta fincas y ver su análisis.
- **Documentación:** `README.md`, `RESULTADOS.md`, `resultados.json`, `AI_LOG.md`.

Tiempo: 4–6 h. Entrega: domingo 6/12/2026, 23:59. Se revisa el último commit anterior a esa fecha.

Criterios de evaluación, en este orden:
1. Resultados correctos **y comprobados**.
2. Que la explicación escrita coincida con lo que hace el código.
3. Criterio en el uso de la IA.
4. Claridad para el usuario final.
5. Evolución en el historial de commits.

## Stack (propuesta — revisar antes de empezar)

| Pieza | Elección | Motivo |
|---|---|---|
| Cálculo | Python 3.11+, `shapely` 2, `pyproj` | Obligatorio en Python. Estándar para geometría y CRS. |
| API | Python + FastAPI | Mismo lenguaje que el cálculo: sin puente Node↔Python. |
| HTTP Catastro | `httpx` (con timeout) | Fácil de simular en tests (`respx`). |
| XML | `lxml` | Parseo GML con namespaces. |
| BD | PostgreSQL (+ PostGIS opcional) en Docker Compose | Lo pide el enunciado. |
| Frontend | React + Vite + TypeScript + Leaflet (`react-leaflet`) | Lo pide el enunciado. |
| Tests | `pytest` (+ `respx`), Vitest si da tiempo | Sin depender del Catastro real. |

## Estructura prevista

```
/backend
  /app
    geo.py          # CRS, validación, superficies, recorte
    catastro.py     # cliente WFS + parseo GML + estados ok/vacio/fallida
    api.py          # FastAPI: POST/GET /fincas
    db.py
  /scripts
    parte_a.py      # genera resultados.json
  /tests
    /fixtures       # respuestas XML del Catastro guardadas
/frontend
docker-compose.yml
.env.example
README.md  RESULTADOS.md  resultados.json  AI_LOG.md
```

## Reglas del dominio (no negociables)

### Sistemas de coordenadas
- **Sin CRS → rechazar la finca.** Nunca suponer uno.
- ED50 (`EPSG:23030`) ≠ ETRS89. Hay que transformar antes de cruzar con el Catastro; si no, la finca queda ~235 m desplazada.
- **Comprobar qué transformación usa `pyproj`** para ED50 → ETRS89 (`TransformerGroup`, `transformer.description`). Preferir la rejilla oficial del IGN si está disponible y documentar en el README cuál se usa y su precisión. No dar por buena la de por defecto sin mirarlo.
- Catastro con `EPSG::4258`: **latitud primero, longitud después**, tanto en el `bbox` como en `gml:posList`. Hay que dar la vuelta a los pares.
- Con `pyproj`, usar siempre `always_xy=True` y ser explícito con el orden de ejes.

### Superficies
- **Nunca calcular áreas en grados.**
- Dos métodos válidos: UTM del huso correcto (`EPSG:25828`–`25831`) o geodésica (`pyproj.Geod(ellps="GRS80").geometry_area_perimeter`).
- El huso se calcula **por geometría** a partir de la longitud del centroide: `huso = floor((lon + 180) / 6) + 1`. Nada de fijar el 30 (Lugo = 29, Tenerife = 28).
- Calcular por los dos métodos en la Parte A y comprobar que casi coinciden.

### Validación de geometrías
- Geometría no válida (p. ej. se corta a sí misma) → **rechazar y explicar el motivo** (`shapely.validation.explain_validity`).
- **Prohibido repararla**: nada de `buffer(0)`, `make_valid` ni similares. Cambian la superficie sin avisar.
- Validar también: WKT mal formado, tipo de geometría no poligonal, CRS desconocido, finca fuera de España (husos 28–31).

### Cruce con parcelas
- El bbox devuelve parcelas que tocan el rectángulo aunque no toquen la finca → **recortar cada parcela con el polígono exacto** (`intersection`) y descartar las intersecciones vacías o de área despreciable.
- `pct_finca` = área común / área finca. La suma de todas debe dar ~100 %.
- `pct_parcela` = área común / área de la parcela completa. **No** suma 100 %.
- La suma de `ha_dentro` debe cuadrar con la superficie de la finca. Si no cuadra, investigar y explicarlo (huecos o solapes en el Catastro, etc.).

### Servicio del Catastro
- URL base configurable con la variable de entorno `CATASTRO_WFS_URL` (la usarán para simular fallos).
- El Catastro devuelve casi siempre HTTP 200 → **no fiarse del código de estado**. Estados de la capa:
  - `ok`: `FeatureCollection` con parcelas.
  - `vacio`: `ExceptionReport` con el texto «No records founded».
  - `fallida`: cualquier otro `ExceptionReport`, HTTP ≠ 200, respuesta que no es XML o timeout.
- Si el Catastro falla, **la finca se guarda igualmente**, con la capa `catastro` en `fallida` y su `motivo`.
- Campos a extraer por parcela: `cp:nationalCadastralReference`, `cp:areaValue`, `gml:posList`.

## Contrato de la API (lo comprueban automáticamente)

- `POST /fincas` con `{"nombre", "geometria" (WKT), "crs" (p. ej. "EPSG:23030" o null)}` → `201` con la finca; `4xx` con `{"detail": "mensaje"}` si la entrada no es válida.
- `GET /fincas` → `200` con `[{"id", "nombre", "superficie_ha"}]`.
- `GET /fincas/{id}` → `200` con la finca, o `404`.
- Finca: `{"id", "nombre", "superficie_ha", "parcelas": [{"refcat", "ha_dentro", "pct_finca", "pct_parcela"}], "capas": [{"capa": "catastro", "estado": "ok"|"vacio"|"fallida", "motivo"}]}`. Se pueden añadir campos, nunca quitar ni renombrar.

## Frontend
- Formulario de alta, lista de fincas y mapa (Leaflet) con la finca y las parcelas recortadas.
- **Mensajes de error comprensibles para alguien que no es informático** (nada de trazas ni de «422 Unprocessable Entity»).

## Forma de trabajar (para Claude Code)

1. **Plan antes que código.** Para cada fase, propón el plan y espera a que lo apruebe. Señala alternativas descartadas y por qué.
2. **Una fase cada vez**, en este orden:
   1. `geo.py` + tests
   2. `catastro.py` + fixtures + tests
   3. `parte_a.py` → `resultados.json`
   4. API + BD + tests del contrato
   5. Frontend
   6. Documentación
3. **Tests sin red.** Ningún test llama al Catastro real. Usar respuestas XML guardadas en `tests/fixtures` y `respx`/variable `CATASTRO_WFS_URL`. Cubrir los tres estados de capa, timeout y respuesta no XML.
4. **Ejecuta los tests antes de decir que algo está terminado** y enséñame la salida.
5. **No inventes cifras.** Cualquier número que vaya a `resultados.json` o a `RESULTADOS.md` sale de ejecutar el código, no de estimarlo.
6. **Comprobaciones explícitas**, no afirmaciones: suma de `pct_finca` ≈ 100, suma de `ha_dentro` ≈ superficie, UTM vs geodésica, test que falle si se intercambian lat/lon.
7. Si dudas de algo del dominio, **pregunta** en vez de suponer.
8. Si te equivocas y te lo señalo, dilo claramente: lo apunto en `AI_LOG.md`.

## Git
- Repositorio **público**: nada de secretos ni `.env` subidos. Incluir `.env.example` y `.gitignore` (node_modules, __pycache__, .venv, .env, dist).
- Commits pequeños, uno por avance lógico, con **Conventional Commits** en español o inglés, pero siempre igual (`feat:`, `fix:`, `test:`, `docs:`, `chore:`, `refactor:`).
- No hacer commit de código que rompa los tests.
- No reescribir el historial (`push --force`, `rebase` de lo ya subido).
- No añadas "Co-Authored-By" ni otras firmas a los mensajes de commit. El uso de IA se documenta en AI_LOG.md.
- No hagas commits por tu cuenta, los hago yo.

## Documentación
- `README.md`: cómo arrancarlo paso a paso (Docker Compose), decisiones y por qué, limitaciones y qué haría con más tiempo. Si algo no funciona, decirlo.
- `RESULTADOS.md`: cómo se obtuvo y comprobó cada respuesta de la Parte A, diferencia de superficie en Lugo y Tenerife, y por qué se rechaza la finca dudosa.
- `AI_LOG.md`: herramientas usadas, para qué, y **al menos dos casos** en que la IA se equivocó o se quedó corta y cómo se detectó. Se rellena **durante** el desarrollo, no al final.
- La documentación tiene que coincidir con el código. Si cambias el código, actualiza la doc en el mismo commit.

## Tiempo
Si se llega a 6 h, parar y contar en el README qué ha faltado y cómo se haría. Los opcionales (análisis en segundo plano, Red Natura 2000, CI) solo si sobra tiempo; CI con GitHub Actions es el más barato.
