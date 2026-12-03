# Resultados de la Parte A

Las respuestas están en [`resultados.json`](resultados.json). Este documento explica, para cada pregunta, cómo se obtuvo la respuesta y cómo se comprobó. Todas las cifras salen de ejecutar el código.

## Cómo se generan

Desde la raíz del repositorio, con el entorno del backend instalado:

```bash
# Consulta el Catastro real (3 peticiones; unos segundos)
python backend/scripts/parte_a.py

# Sin red: usa las respuestas reales guardadas el 2026-12-03 en backend/tests/fixtures
python backend/scripts/parte_a.py --offline

# Verificación independiente (ver más abajo); compara con resultados.json
python backend/scripts/verificar_independiente.py
```

`parte_a.py` escribe `resultados.json` con exactamente el formato del enunciado y muestra por pantalla las comprobaciones que se citan aquí. Si alguna consulta al Catastro no devuelve parcelas («ok»), termina con error y no escribe nada. En modo `--offline` comprueba antes que el rectángulo que calcula es el mismo con el que se descargó el fichero guardado.

**Real frente a offline:** el 2026-12-03 las dos versiones dieron un `resultados.json` idéntico byte a byte. El Catastro puede cambiar sus datos más adelante; entonces la versión real podría diferir de la guardada.

**Redondeo:** se calcula con precisión completa y se redondea solo al escribir: 4 decimales en hectáreas, 2 en porcentajes y 2 en m².

### Verificación independiente

`backend/scripts/verificar_independiente.py` repite los cálculos sin usar nada de `backend/app`:

- Lee el GML con `xml.etree` de la biblioteca estándar, no con el parser de la aplicación.
- Pasa de ED50 a ETRS89 con un pipeline PROJ escrito a mano sobre la misma rejilla del IGN.
- Recorta y mide en **ETRS89 / LAEA Europe (EPSG:3035)**, una proyección de igual área, en lugar de UTM con área geodésica.

Da los mismos resultados:

| | Aplicación | Verificación (LAEA) |
|---|---|---|
| Superficie de la finca | 13,6089 ha | 13,6089 ha |
| Parcelas que cruzan la finca | 14 | Las mismas 14 |
| Mayor diferencia en `ha_dentro`, `pct_finca` o `pct_parcela` (redondeados) | — | 0,0001 |
| Lugo (27023A14100219) | 18 421,70 m² | 18 421,70 m² |
| Tenerife (38043A01700438) | 1 944 766,09 m² | 1 944 765,76 m² |

La diferencia de 0,33 m² en Tenerife (0,00002 %) se debe a que en LAEA los lados del polígono son rectas en LAEA, mientras que en la aplicación son rectas en UTM. En una parcela de 16 km de perímetro eso pesa algo más que en las otras.

---

## 1. Superficie de la finca

**Respuesta: 13,6089 ha.**

**Cómo se obtuvo** (`geo.preparar_finca`):

1. Se valida la entrada: CRS conocido, WKT bien formado, polígono válido y dentro de España.
2. Se transforma de ED50 / UTM 30 (EPSG:23030) a ETRS89 con la **rejilla oficial del IGN** (`es_ign_SPED2ETV2.tif`; operación «ED50 to ETRS89 (12)», precisión declarada de 0,2 m). Sin la rejilla, el programa falla: no usa en silencio una transformación peor.
3. Se mide el **área geodésica** sobre el elipsoide GRS80. Antes se densifican los lados cada 10 m en UTM, para medir igual la finca y los trozos del cruce: 136 089,15 m².

**Cómo se comprobó:**
- **En UTM del huso 30** (calculado a partir de la longitud del centroide, no fijado a mano): 136 000,60 m², un 0,065 % menos. Esa es la diferencia esperable por el factor de escala de UTM a esa distancia de su meridiano central.
- **En LAEA EPSG:3035** (verificación independiente): 13,6089 ha.

## 2. Parcelas que ocupa la finca

**Respuesta:** 14 parcelas. Ordenadas por hectáreas dentro:

| refcat | ha_dentro | pct_finca | pct_parcela |
|---|---:|---:|---:|
| 16255A50900041 | 2,7669 | 20,33 | 56,26 |
| 16255A50900027 | 1,9464 | 14,30 | 39,70 |
| 16255A50909011 | 1,6982 | 12,48 | 17,39 |
| 16255A50900048 | 1,4600 | 10,73 | 99,64 |
| 16255A50900049 | 1,3264 | 9,75 | 92,09 |
| 16255A50900043 | 1,3153 | 9,67 | 100,00 |
| 16255A50900026 | 1,0927 | 8,03 | 52,12 |
| 16255A50900042 | 0,6890 | 5,06 | 100,00 |
| 16255A50900050 | 0,5923 | 4,35 | 36,18 |
| 16255A50900025 | 0,3677 | 2,70 | 13,53 |
| 16255A50909015 | 0,2986 | 2,19 | 11,19 |
| 16255A50900051 | 0,0209 | 0,15 | 1,02 |
| 16255A51000079 | 0,0183 | 0,13 | 1,77 |
| 16255A51000080 | 0,0163 | 0,12 | 0,79 |

**Cómo se obtuvo** (`catastro.consultar_bbox` y `analisis.analizar_capa`):

1. Se pide al Catastro el rectángulo de la finca, **con la latitud primero** (`bbox=40.24772096,-2.08679277,40.25136616,-2.08147808`). Devuelve 19 parcelas.
2. Se leen `nationalCadastralReference`, `areaValue` y `posList`, **dando la vuelta a cada par** (lat, lon) → (lon, lat). Todas las geometrías son válidas.
3. El rectángulo devuelve parcelas que no tocan la finca. Por eso **cada parcela se recorta con el polígono exacto** de la finca, en UTM 30, y se mide el área geodésica de la parte común. Se descartan las intersecciones que no son polígonos o que miden menos de 0,01 m². Quedan 14.
4. `pct_finca` = parte común / superficie de la finca. `pct_parcela` = parte común / superficie geodésica de la parcela entera, no su `areaValue`.

**¿Cuadra la suma con la pregunta 1? Sí:**
- **`pct_finca` suma 100,000000 % sin redondear.**
- **Con los valores redondeados de `resultados.json` suma 99,99 %.** No es un error. Cada porcentaje se redondea por separado a 2 decimales y puede desviarse hasta ±0,005; con 14 parcelas, la suma de los redondeados puede separarse hasta ±0,07 de 100. Por lo mismo, la suma de `ha_dentro` redondeadas da 13,6090 ha, frente a 13,6089.
- **Sin redondear, la suma de `ha_dentro` es 13,608915 ha, igual que la superficie.** Lo que queda sin cubrir es −0,00002 m²: en esta zona el Catastro no tiene huecos ni solapes apreciables.
- `pct_parcela` no suma 100, como se espera. Dos parcelas están enteras dentro de la finca (100 %); las demás, en parte.

**Cómo se comprobó:**
- Las comprobaciones de suma anteriores, que imprime `parte_a.py`.
- **La verificación independiente en LAEA**, que da las mismas 14 parcelas, con una diferencia máxima de 0,0001 en los valores redondeados.
- Las tres parcelas con menos de 0,021 ha dentro **no son artefactos** de la transformación. Comprobado aparte, sobre la geometría del cruce: son franjas de unos 5 m de ancho medio que llegan a 11–16 m dentro de la finca, decenas de veces la precisión de la rejilla (0,2 m).
- **Tests** (`backend/tests`, sin red):
  - un test falla si no se invierten latitud y longitud: las parcelas caerían fuera de España y no cruzarían la finca;
  - otro comprueba que la URL generada es la de la petición real;
  - otro, que la suma de `pct_finca` es 100.

## 3. Lugo y Tenerife: superficie calculada frente a `cp:areaValue`

**Respuesta** (`superficie_calculada_m2` es la geodésica):

| | Huso | Geodésica (calculada) | UTM del huso | `areaValue` (Catastro) | Geodésica − areaValue | UTM − areaValue |
|---|---|---:|---:|---:|---:|---:|
| Lugo, 27023A14100219 | 29 | 18 421,70 m² | 18 412,72 m² | 18 409 m² | +12,70 m² (+0,069 %) | +3,72 m² (+0,020 %) |
| Tenerife, 38043A01700438 | 28 | 1 944 766,09 m² | 1 944 105,31 m² | 1 944 084 m² | +682,09 m² (+0,035 %) | +21,31 m² (+0,001 %) |

**Cómo se obtuvo:**
- Se pide cada parcela por su referencia (`GetParcel`) y se lee su geometría como en la pregunta 2.
- El huso sale de la longitud del centroide: Lugo (lon −7,62) cae en el 29 y Tenerife (lon −16,39) en el 28.
- Se mide de las dos formas, geodésica y UTM del huso correcto.

**Por qué difieren.** Los datos apoyan lo siguiente:

1. **La diferencia de nuestra superficie (geodésica) con `areaValue` es la deformación de UTM.**
   - La relación entre el área UTM y la geodésica es −0,0488 % en Lugo y −0,0340 % en Tenerife.
   - Coincide hasta el cuarto decimal con el factor de escala de área de UTM que da `pyproj` en el centroide de cada parcela.
   - Las dos parcelas están a unos 1,4° del meridiano central de su huso, donde UTM reduce las áreas.
2. **`areaValue` coincide con el área plana en UTM del huso, no con la geodésica.**
   - La diferencia UTM − areaValue es de 3,72 m² en Lugo y 21,31 m² en Tenerife: 0,020 % y 0,001 %.
   - La diferencia geodésica − areaValue es de 0,069 % y 0,035 %.
   - Es coherente con que el Catastro calcule `areaValue` sobre sus coordenadas UTM. Es una inferencia a partir de los datos, no algo que el servicio declare.
3. **El resto (UTM − areaValue) cabe en el redondeo de las coordenadas.**
   - El servicio publica las coordenadas con 6 decimales de grado (~0,1 m), y `areaValue` es un número entero.
   - Hicimos una simulación aparte, no incluida en los comandos: se perturba cada vértice ±0,5·10⁻⁶ grados y se mide cuánto varía el área UTM. La desviación típica resultante es de 2,9 m² en Lugo y 20,7 m² en Tenerife, del mismo orden que las diferencias observadas.
   - En un análisis exploratorio de 973 parcelas de la zona de Pinarejos (una respuesta de 4,4 MB que no se ha versionado), la mediana de areaValue − UTM fue −0,09 m², frente a −4,2 m² con la geodésica.

**Si se usara el huso 30 para todo** (el error de fijar el huso), las superficies saldrían mal:
- **Tenerife daría 2 027 764,65 m², un +4,27 % frente a la geodésica (+4,3 % frente a `areaValue`).**
- **Lugo daría 18 471,43 m², un +0,27 %.**

Por eso el huso se calcula para cada geometría.

**Cómo se comprobó:**
- La verificación independiente en LAEA da 18 421,70 m² en Lugo y 1 944 765,76 m² en Tenerife.
- `parte_a.py` imprime las dos medidas, el factor de escala y el resultado con huso 30.

## 4. Finca dudosa

**Respuesta: no se acepta.** `"aceptada": false`, `"superficie_ha": null`.

**Motivos.** Son dos, y cualquiera de ellos basta:

1. **No indica el sistema de coordenadas.** Llega «sin más información» y no se supone ninguno. Aunque los números se parezcan a los de Pinarejos (UTM 30), podrían estar en ED50 o en ETRS89, y la diferencia entre los dos es de unos 235 m.
2. **La geometría no es válida: el límite se cruza consigo mismo** en el punto (578150, 4456150). El polígono tiene forma de «pajarita»: los lados de (578000, 4456000) a (578300, 4456300) y de (578300, 4456000) a (578000, 4456300) se cortan. No se repara automáticamente, porque cualquier reparación inventaría una superficie. Para esta figura, `shapely` da un área de 0 m². Cada forma de «arreglarla» da un valor distinto (comprobado aparte, no lo hace la aplicación):

| Reparación | Área |
|---|---:|
| `make_valid` | 45 000 m² |
| `buffer(0)` | 22 500 m² |
| Envolvente convexa | 90 000 m² |

El motivo de `resultados.json` es el mismo texto que verá un usuario de la aplicación.

**Cómo se comprobó:**
- `parte_a.py` repite la validación **suponiendo EPSG:23030**: la finca se sigue rechazando por la autointersección. El rechazo no depende solo de que falte el CRS.
- Tests: con `crs=None` se devuelven los dos motivos; la geometría no se modifica; y el código no llama a `buffer` ni a `make_valid`.
