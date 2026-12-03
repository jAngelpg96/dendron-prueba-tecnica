// Traduce el «detalle» técnico de la capa del Catastro (como lo genera el backend
// en catastro.py y analisis.py) a frases en lenguaje llano, solo para mostrarlo.
// La API no cambia: el detalle sigue siendo técnico para los registros.

// Motivos de GEOS (explain_validity), los mismos que traduce geo.py.
const MOTIVOS_GEOS: [string, string][] = [
  ["Ring Self-intersection", "se toca a sí mismo en un punto"],
  ["Self-intersection", "se cruza consigo mismo"],
  ["Too few points", "tiene menos de 3 vértices distintos"],
  ["Hole lies outside shell", "tiene un hueco que queda fuera del contorno"],
  ["Nested holes", "tiene un hueco dentro de otro hueco"],
  ["Interior is disconnected", "tiene huecos que la dividen en partes separadas"],
  ["Nested shells", "tiene un polígono dentro de otro"],
  ["Duplicate Rings", "tiene contornos repetidos"],
  ["Invalid Coordinate", "tiene coordenadas que no son números válidos"],
  ["Ring is not closed", "no se cierra"],
];

const numero = new Intl.NumberFormat("es-ES", { maximumFractionDigits: 6 });

/** «Self-intersection[-2.089642 40.238182]» → «se cruza consigo mismo (latitud 40,238182, longitud −2,089642)». */
function problemaLimite(explicacion: string): string {
  const m = /^(.*?)\[(\S+) (\S+)\]$/.exec(explicacion.trim());
  const motivo = m ? m[1] : explicacion.trim();
  const traducido = MOTIVOS_GEOS.find(([clave]) => motivo.startsWith(clave))?.[1];
  let texto = traducido ?? "no está bien dibujado";
  if (m && Number.isFinite(Number(m[2])) && Number.isFinite(Number(m[3]))) {
    texto += ` (latitud ${numero.format(Number(m[3]))}, longitud ${numero.format(Number(m[2]))})`;
  }
  return texto;
}

/** «7445401WK7574N: Self-intersection[…]; …» → [[refcat, problema], …] */
function parcelas(lista: string): [string, string][] {
  return lista
    .split("; ")
    .map((item) => {
      const i = item.indexOf(": ");
      return i < 0 ? null : ([item.slice(0, i), problemaLimite(item.slice(i + 2))] as [string, string]);
    })
    .filter((p): p is [string, string] => p !== null);
}

const PREFIJOS_PARCELAS: [string, (refcat: string, problema: string) => string][] = [
  [
    "Parcelas no válidas que tocan la finca: ",
    (r, p) =>
      `La parcela ${r} toca la finca, pero su límite en el Catastro ${p}. ` +
      "Como no se corrige automáticamente, no se puede calcular qué parte de la finca ocupa.",
  ],
  [
    "Ignoradas por no válidas y con superficie 0 en el Catastro (tocan la finca): ",
    (r, p) =>
      `No se ha tenido en cuenta la parcela ${r}: su límite ${p}, pero el Catastro le ` +
      "asigna una superficie de 0 m², así que no ocupa nada de la finca.",
  ],
  [
    "Ignoradas por no válidas y no tocar la finca: ",
    (r, p) =>
      `No se ha tenido en cuenta la parcela ${r}: su límite ${p}, pero no toca la finca, ` +
      "así que no afecta al resultado.",
  ],
];

const ERRORES_CALCULO = ["ParcelaInvalida", "GEOSException", "ShapelyError", "ProjError", "ValueError"];

function explicarParte(parte: string): string[] {
  for (const [prefijo, frase] of PREFIJOS_PARCELAS) {
    if (parte.startsWith(prefijo)) {
      const lista = parcelas(parte.slice(prefijo.length));
      if (lista.length) return lista.map(([r, p]) => frase(r, p));
    }
  }

  let m: RegExpExecArray | null;
  if ((m = /^(\d+) parcelas$/.exec(parte))) {
    const n = Number(m[1]);
    return [
      `El Catastro ha devuelto ${n === 1 ? "1 parcela" : `${n} parcelas`} en el rectángulo que rodea la finca.`,
    ];
  }
  if (parte === "FeatureCollection sin parcelas" || parte.toLowerCase().includes("no records found")) {
    return ["El Catastro ha respondido que no tiene ninguna parcela en el rectángulo que rodea la finca."];
  }
  if ((m = /^HTTP (\d{3})$/.exec(parte))) {
    return [`El servidor del Catastro ha respondido con un error (código ${m[1]}).`];
  }
  if ((m = /^ExceptionReport: (.*)$/s.exec(parte))) {
    if (m[1].toLowerCase().includes("no se ha encontrado la parcela")) {
      return ["El Catastro dice que no tiene ninguna parcela con esa referencia catastral."];
    }
    return [`El Catastro no ha podido atender la consulta y ha respondido con este aviso: «${m[1]}».`];
  }
  if ((m = /^(\w+): /.exec(parte))) {
    const tipo = m[1];
    if (tipo.endsWith("Timeout")) {
      return ["El Catastro ha tardado demasiado en contestar y se ha dejado de esperar la respuesta."];
    }
    if (tipo === "ConnectError" || tipo.endsWith("NetworkError") || tipo === "ReadError" || tipo === "WriteError") {
      return ["No se ha podido establecer la conexión con el servidor del Catastro (puede estar caído o sin acceso a internet)."];
    }
    if (tipo === "TooManyRedirects") {
      return ["El servidor del Catastro ha redirigido la consulta demasiadas veces y se ha abandonado."];
    }
    if (tipo === "UnsupportedProtocol" || tipo === "InvalidURL") {
      return ["La dirección del servicio del Catastro configurada en el servidor no es correcta."];
    }
    if (ERRORES_CALCULO.includes(tipo)) {
      return ["Ha fallado el cálculo de qué parte de la finca ocupa cada parcela del Catastro."];
    }
  }
  // «Parcela X: …»: un GML que no se puede leer (catastro.parsear_parcelas).
  if ((m = /^Parcela (\S+): /.exec(parte))) {
    return [`Los datos de la parcela ${m[1]} vienen en un formato que no se puede interpretar.`];
  }
  if (parte.startsWith("CATASTRO_")) {
    return ["La configuración del servidor para conectar con el Catastro no es correcta."];
  }
  if (parte === "La respuesta está vacía.") {
    return ["El Catastro ha respondido sin ningún contenido."];
  }
  if (parte.startsWith("La respuesta no es XML") || parte.startsWith("Raíz XML inesperada")) {
    return ["La respuesta del Catastro no tiene el formato esperado, así que no se ha podido leer."];
  }
  if (/gml:|cp:|srsName|srsDimension|anillo|wfs:|DOCTYPE/.test(parte)) {
    return ["Los datos de las parcelas que ha enviado el Catastro vienen en un formato que no se puede interpretar."];
  }
  // Algo que no se reconoce: se dice sin inventar una explicación.
  return [`Información adicional del servidor: «${parte}».`];
}

/** Frases en lenguaje llano a partir del detalle técnico de la capa. */
export function explicarDetalle(detalle: string | null | undefined): string[] {
  if (!detalle) return [];
  return detalle
    .split(" | ")
    .map((p) => p.trim())
    .filter(Boolean)
    .flatMap(explicarParte);
}
