# Fincas y Catastro — prueba técnica DENDRON

Demo de una plataforma de gestión forestal: se da de alta una finca con su límite (WKT y sistema de coordenadas) y la aplicación calcula su superficie y qué parcelas del Catastro ocupa, con qué parte de la finca y de cada parcela.

- **Parte A:** un comando que responde las preguntas del enunciado y escribe [`resultados.json`](resultados.json). Cómo se obtuvo y comprobó cada respuesta: [`RESULTADOS.md`](RESULTADOS.md).
- **Parte B:** API (FastAPI + PostgreSQL) y frontend (React + Leaflet) con formulario de alta, lista de fincas, mapa con la finca y las parcelas recortadas, y tabla de resultados.
- **Uso de la IA:** [`AI_LOG.md`](AI_LOG.md).

## Arrancar con Docker (recomendado)

Requisitos: Docker Desktop (o Docker Engine con Compose v2).

1. Clone el repositorio y entre en la carpeta.
2. Arranque todo con un solo comando (no hace falta crear `.env`: el compose tiene valores por defecto):
   ```powershell
   docker compose up -d --build
   ```
3. Abra **http://localhost:8080** (frontend). La API queda en http://localhost:8000 (documentación interactiva en http://localhost:8000/docs).
4. Para parar: `docker compose down` (los datos se conservan en un volumen). `docker compose down -v` los borra.

Servicios: `db` (PostgreSQL 17, **sin puerto publicado** en el equipo), `api` (puerto 8000) y `frontend` (nginx, puerto 8080). Los puertos y la clave de la base de datos se pueden cambiar copiando [`.env.example`](.env.example) como `.env`.

## Arrancar sin Docker

Probado en Windows 11 con Python 3.12 y Node 24, desde un clon limpio. Los comandos son de PowerShell; en Linux o macOS, cambie `.\.venv\Scripts\python` por `.venv/bin/python`.

**1. Backend (Python 3.12, la versión probada y la de la imagen Docker)**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
```

**2. API**, con su propio PostgreSQL (la tabla se crea sola al arrancar):
```powershell
$env:DATABASE_URL = "postgresql://usuario:clave@127.0.0.1:5432/fincas"
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
Sin PostgreSQL, arranque sin `DATABASE_URL`: la API usa un **repositorio en memoria** y avisa en el log de que **las fincas se pierden al pararla**.
```powershell
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
En Windows, use `127.0.0.1` y no `localhost` en `DATABASE_URL`: `localhost` se resuelve primero a `::1` y, si el servidor solo escucha en IPv4, la conexión se queda esperando.

**3. Frontend**, en otra terminal:
```powershell
cd frontend
npm ci
npm run dev
```
Abra **http://localhost:5173**. El frontend llama a la API en `http://localhost:8000` (se cambia con `VITE_API_URL` en `frontend/.env`), y la API acepta por defecto peticiones de los puertos 5173 y 8080 (`CORS_ORIGINS`).

## Parte A y tests: sin Docker ni base de datos

La Parte A y los tests solo necesitan el entorno de Python del paso 1 (y Node para los del frontend). **Ningún test llama al Catastro real**: usan respuestas reales guardadas en [`backend/tests/fixtures`](backend/tests/fixtures/README.md).

```powershell
# Parte A, desde la raíz del repositorio
.\backend\.venv\Scripts\python backend\scripts\parte_a.py             # consulta el Catastro real
.\backend\.venv\Scripts\python backend\scripts\parte_a.py --offline   # sin red, con las respuestas guardadas

# Tests del backend (desde backend/)
.\.venv\Scripts\python -m pytest

# Tests del frontend (desde frontend/)
npm test
```

Los tests de PostgreSQL (repositorio) se saltan si no hay `TEST_DATABASE_URL`. Para ejecutarlos con Docker, publique la base de datos en `127.0.0.1:55432` con el fichero opcional [`docker-compose.db-local.yml`](docker-compose.db-local.yml) y cree una base **desechable** (cada test vacía la tabla):
```powershell
docker compose -f docker-compose.yml -f docker-compose.db-local.yml up -d
docker compose exec db createdb -U fincas fincas_test
$env:TEST_DATABASE_URL = "postgresql://fincas:fincas@127.0.0.1:55432/fincas_test"
cd backend; .\.venv\Scripts\python -m pytest tests\test_repositorio.py
```

## Estructura

```
backend/
  app/
    geo.py          CRS, validación, transformación a ETRS89, huso, superficies y cruce
    catastro.py     cliente WFS del Catastro, lectura del GML y estados ok/vacio/fallida
    analisis.py     une la capa del Catastro con el cruce (parcelas no válidas, errores)
    api.py          FastAPI: POST/GET /fincas, errores siempre como {"detail": "texto"}
    repositorio.py  PostgreSQL o memoria
    main.py         punto de entrada (uvicorn app.main:app)
    proj_data/      rejilla oficial ED50 → ETRS89 del IGN
  scripts/
    parte_a.py                 genera resultados.json
    verificar_independiente.py repite la Parte A con otro código (ver RESULTADOS.md)
  tests/            pytest; fixtures/ con respuestas reales del Catastro
frontend/src/       React: formulario, lista, mapa (Leaflet), tabla y textos para el usuario
docs/               planes de las fases 1 y 2 (decisiones, verificaciones y limitaciones)
docker-compose.yml  db + api + frontend; docker-compose.db-local.yml publica la db (opcional)
```

## Decisiones principales

- **Rejilla oficial del IGN para ED50.** ED50 y ETRS89 son datums distintos: sin transformar, Los Pinarejos queda ~235 m desplazada. La operación se elige con un criterio explícito (la más precisa cuyo ámbito cubra la finca), no la de por defecto de PROJ: en la península es «ED50 to ETRS89 (12)», con la rejilla `es_ign_SPED2ETV2.tif` (0,2 m). La rejilla está en el repositorio para que el resultado no dependa de la red; si falta, la API da un error en vez de usar otra peor. La operación usada se devuelve en el campo `transformacion`.
- **Superficie geodésica con densificación.** El método principal es el área sobre el elipsoide GRS80, anillo a anillo; la UTM queda como comprobación. Antes de medir, los lados se densifican cada 10 m en UTM, para que el área de la finca y la de sus trozos se midan igual y la suma de `ha_dentro` cuadre con la superficie. Nunca se calcula en grados.
- **Huso UTM por finca:** `floor((lon + 180) / 6) + 1` con la longitud del centroide, limitado a 28–31. Lugo es 29 y Tenerife 28; con el 30 fijo, Tenerife saldría un 4,3 % mayor (ver `RESULTADOS.md`).
- **Nunca se reparan geometrías** (ni `buffer(0)` ni `make_valid`): cambian la superficie sin avisar. Una finca no válida se rechaza explicando el motivo y el punto; sin sistema de coordenadas también se rechaza: nunca se supone uno.
- **Estados de la capa del Catastro**, sin fiarse del código HTTP (casi siempre 200): `ok` (hay parcelas), `vacio` («No records founded»), `fallida` (cualquier otro error, HTTP ≠ 200, respuesta que no es XML o timeout). Si el Catastro falla, la finca se guarda igualmente. Una capa `fallida` lleva `origen`: `servicio` (el Catastro no respondió bien) o `analisis` (respondió, pero el cruce no se pudo completar), y el frontend lo explica con un título distinto.
- **Parcelas no válidas del Catastro** (existen: 2 de 1 936 en una zona de Cuenca): no se reparan. Si no tocan la finca, se ignoran; si la tocan, la capa queda `fallida`, salvo que su `areaValue` sea 0 (un resto degenerado que no ocupa nada), que se ignora. Todo se anota en `detalle`.
- **Timeout de 30 s** por fase de la petición (configurable con `CATASTRO_TIMEOUT_S`), sin reintentos y con hasta 3 redirecciones. La URL del servicio se lee de `CATASTRO_WFS_URL` en cada petición, para poder simular fallos.
- **Canarias:** el ámbito EPSG de ETRS89 no llega a Canarias, así que no había ninguna operación válida. Allí, WGS84 (GPS) y REGCAN95 se toman como ETRS89 (transformación nula, ~1 m), la práctica habitual y coherente con que el Catastro sirva Canarias en ETRS89. Queda indicado en `transformacion`.
- **Mensajes para quien no es informático:** todo error 4xx de la API es `{"detail": "texto"}` en lenguaje llano (también los de validación de FastAPI), y el frontend lo muestra tal cual. El `detalle` técnico de la capa se traduce a frases en el frontend, en «Ver detalles técnicos».

## Pruebas reales con el Catastro

Hechas el 3/12/2026 contra el servicio real (tiempos de la petición `POST /fincas` completa).

| Finca | Resultado | Tiempo |
|---|---|---|
| Los Pinarejos (ED50, 13,6089 ha) | 14 parcelas, como `resultados.json`. La consulta al Catastro sola tarda ~0,7 s | ~1,1 s |
| Rectángulo de 590 ha en Villalba de la Sierra (WGS84) | 373 parcelas; suman el 99,73 %. Falta 1,02 ha, casi toda en una franja sin parcela de ~9,5 m × 1 km, probablemente una carretera (**sin comprobar**). Se ignora la parcela no válida 7445401WK7574N (`areaValue` 0) | 10,6 s |
| Rectángulo de ~2 360 ha en la misma zona | El Catastro no responde a tiempo: se guarda con la capa `fallida` (`origen` `servicio`) | 30,5 s |
| Manzana del centro de Melilla (ETRS89 / UTM 30, 1 ha) | 24 parcelas que cubren el 38,41 %: en zona urbana las calles no son parcelas catastrales, y el frontend lo explica. En ED50 se rechaza (ver limitaciones) | — |

## Limitaciones

- **País Vasco y Navarra** tienen catastro foral, que este servicio no incluye: la capa sale `vacio` y el motivo lo sugiere.
- **ED50 en Canarias y en Melilla se rechaza:** en Canarias no hay transformación precisa ED50 → ETRS89, y la rejilla del IGN no tiene datos en Melilla. Se pide enviar la finca en ETRS89.
- **Canarias:** WGS84 y REGCAN95 se toman como ETRS89; la diferencia real, del orden de 1 m, no se corrige.
- **Rectángulos muy grandes:** el Catastro tarda ~23 ms por parcela; con más de ~1 300 parcelas se supera el timeout de 30 s y la capa queda `fallida`. Mientras tanto, la API tarda en contestar. No se parte el rectángulo en trozos.
- **Error 500 sin CORS:** si la API falla de forma inesperada, el navegador recibe la respuesta sin cabecera CORS y el usuario ve «No se ha podido conectar con el servidor» en vez del error genérico. Los errores controlados no tienen este problema.
- **`VITE_API_URL` se fija al construir** la imagen del frontend: si cambia el puerto de la API, hay que reconstruirla (`docker compose up -d --build`).
- **Traducción del `detalle` en el frontend:** reconoce los textos que genera hoy el backend. Si cambian, se mostrarán tal cual como «Información adicional del servidor».
- Los datos del Catastro cambian con el tiempo: las respuestas guardadas son del 3/12/2026.

## Con más tiempo

- Análisis en segundo plano: guardar la finca al momento y consultar el Catastro después, para no hacer esperar hasta 30 s.
- Partir los rectángulos grandes en trozos y unir las parcelas.
- Rejilla del ICGC para Cataluña (0,05 m) y transformación entre marcos con época en Canarias.
- Devolver el texto del `detalle` ya traducido desde la API, para no depender de reconocer textos en el frontend.
- Integración continua con GitHub Actions (pytest y Vitest) y la capa Red Natura 2000.
- Pruebas de extremo a extremo del frontend con un navegador.

## Atribuciones

- **Rejilla ED50 → ETRS89** `es_ign_SPED2ETV2.tif`: © Instituto Geográfico Nacional (IGN), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), distribuida por el proyecto PROJ. Detalles en [`backend/app/proj_data/README.md`](backend/app/proj_data/README.md).
- **Datos catastrales** (servicio WFS INSPIRE y respuestas guardadas en los fixtures): Fuente: Dirección General del Catastro, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Detalles en [`backend/tests/fixtures/README.md`](backend/tests/fixtures/README.md).
- Mapa base: © colaboradores de OpenStreetMap.

## Tiempo dedicado

- **Sesión 1** (3/12/2026): de 15:45 a 19:30.
- Pausa de aproximadamente 3 h, que incluye instalar Docker Desktop.
- **Sesión 2** (3/12/2026): desde las 22:30 hasta las 00:30.
