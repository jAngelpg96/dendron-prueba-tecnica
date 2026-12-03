# AI_LOG

Registro de las herramientas de IA que he usado en esta prueba, para qué las he usado y los casos en los que se equivocaron o se quedaron cortas.

## Herramientas

| Herramienta | Modelo | Para qué |
|---|---|---|
| Claude (app, chat) | Claude Opus 5.5 / Sonnet 5.5 | Entender el enunciado, preparar `CLAUDE.md`, convertir el enunciado a Markdown y revisar los planes y los resultados de Claude Code como segunda opinión, repitiendo cálculos por otra vía. |
| Claude Code | Claude Opus 5.5 / Sonnet 5.5 | Planificar cada fase, escribir el código y los tests y ejecutar las comprobaciones. |
| Antigravity (agente) | Gemini | Hacer los commits, el push y la sincronización de ramas, comprobando antes que los tests pasaban. |

## Cómo he trabajado con la IA

- Antes de programar escribí un `CLAUDE.md` con las reglas del dominio (sistema de coordenadas, orden latitud/longitud, huso por finca, no reparar geometrías), el contrato de la API y la forma de trabajar.
- En cada fase, Claude Code propone primero un plan (`docs/PLAN_FASE*.md`) sin escribir código, y yo lo reviso y lo apruebo o lo corrijo antes de implementarlo.
- Ninguna cifra se da por buena si no sale de ejecutar código, y las más importantes las he contrastado por otra vía, como la verificación independiente de la Parte A (`backend/scripts/verificar_independiente.py`).
- Los commits los hago yo, y solo con los tests en verde.

## Casos en los que la IA se equivocó o se quedó corta

### 1. La transformación de coordenadas se elegía por su posición en una lista

Para pasar la finca de ED50 a ETRS89 hay varias transformaciones posibles, y Claude Code se quedaba con la primera que devolvía la librería (`pyproj`) en lugar de elegirla con un criterio. El orden de esa lista depende de cómo se haga la consulta: si no se indica dónde está la finca, la primera es una transformación pensada para Francia, que desplaza los vértices de Los Pinarejos unos 8 metros. Los tests pasaban, ya que en ese momento el código sí indicaba la zona, pero nada impedía que un cambio posterior lo rompiera.

Me di cuenta al revisar el resultado con la IA del chat, que repitió la transformación con la rejilla del IGN y sin indicar la zona. La solución fue elegir la transformación con un criterio explícito (que cubra la finca, que sea la más precisa y, a igualdad, la que usa la rejilla del IGN), y añadir un test que falla si se elige sin conocer la zona de la finca. Comprobé que el test fallaba de verdad quitando esa información del código.

### 2. Se rechazaban las fincas de Canarias en coordenadas de GPS

Al probar la aplicación en el navegador con una finca de Tenerife en WGS84 (EPSG:4326, el sistema de los GPS y de Google Maps), se rechazaba con el mensaje «No hay una transformación precisa desde WGS 84 a ETRS89». El motivo es que, según el registro EPSG, ETRS89 no cubre Canarias, ya que allí el sistema oficial es REGCAN95, y la única transformación entre WGS84 y ETRS89 tiene esa misma zona de validez, así que el criterio de cobertura que había diseñado Claude Code no encontraba ninguna transformación válida. En la práctica eso dejaba fuera cualquier finca de Canarias en WGS84 o REGCAN95, e incluso en ETRS89 en grados, cuando se pide que funcione con cualquier finca de España.

Me di cuenta probando la aplicación con datos de prueba arbitrarios, que daba por hecho que ese caso funcionaría sin haberlo ejecutado. La solución fue tratar en Canarias WGS84, REGCAN95 y ETRS89 como equivalentes, que es la práctica habitual ya que se diferencian en menos de un metro, y dejar indicada la transformación usada en la respuesta de la API. ED50 en Canarias se sigue rechazando. Después lo comprobé contra el Catastro real con una finca de Tenerife en WGS84, que devolvió 4 parcelas sumando el 100 %.

### 3. Recortar y medir con métodos distintos hacía que la suma no cuadrara en fincas grandes

Las parcelas se recortaban tratando los lados como rectas en el plano UTM, pero la superficie se medía sobre el elipsoide, donde los lados son curvas. En Los Pinarejos la diferencia era mínima (0,0077 m²), pero en una finca de 4,5 × 4 km la suma de las hectáreas de cada parcela se desviaba 0,44 m² de la superficie total.

Claude Code no dio por bueno un test que pasaba con muy poco margen, investigué la causa y lo revisé con la IA. La IA del chat me recomendó aceptar la diferencia con una tolerancia, ya que era muy inferior a la precisión de los datos, pero preferí resolver el error en lugar de conformarme con ignorarlo: antes de medir cada superficie (la finca, cada trozo de parcela y cada parcela entera) se añaden vértices cada 10 metros en los lados, de modo que recta y curva prácticamente coinciden. Con eso la diferencia en la finca grande baja a unos 18 mm² y el cálculo apenas tarda más.

### 4. Mensajes técnicos que llegaban al usuario con los tests en verde

Claude Code traducía los errores de la librería de geometría a mensajes comprensibles con una tabla de textos, pero uno de ellos no coincidía exactamente con el que devuelve la librería, así que con un contorno de menos de 4 puntos el usuario veía un texto en inglés del tipo «detalle técnico: Too few points…». El enunciado pide errores que se entiendan sin ser informático, y los tests no lo detectaban, ya que comprobaban que la finca se rechazaba pero no qué mensaje veía el usuario.

Lo detecté cuando Claude imprimió los mensajes reales de cada caso, no gracias a los tests. La solución fue comparar solo el principio del texto y hacer que el test falle si aparece cualquier resto técnico en el mensaje.

### 5. Un cambio propuesto a partir de datos que no eran los reales

La IA del chat vio que el margen de seguridad del cálculo podía hacer que se rechazara una finca de Melilla en ED50, y propuso cambiar el criterio y añadir un test que la aceptara. Lo había razonado con la zona de validez que publica el registro EPSG para esa transformación, que incluye Melilla, pero el archivo de la rejilla del IGN no tiene datos allí, así que cualquier punto de Melilla da coordenadas infinitas y el test propuesto era imposible de cumplir.

Me di cuenta al preguntar si ese cambio podía fallar en otros casos, ya que para responder la IA probó puntos reales con la rejilla y vio que Melilla quedaba fuera. La solución fue no cambiar el criterio, documentar que ED50 en Melilla se rechaza y dar un mensaje claro que pide enviar las coordenadas en ETRS89.
