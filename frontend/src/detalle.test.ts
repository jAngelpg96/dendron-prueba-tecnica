import { describe, expect, it } from "vitest";
import { explicarDetalle } from "./detalle";

// Detalles reales generados por el backend (catastro.py y analisis.py) con los
// fixtures de backend/tests/fixtures.
const REALES = {
  ok: "19 parcelas",
  vacio: "No records founded for BBOX and SRS provided",
  http: "HTTP 503",
  noXml:
    "La respuesta no es XML: Premature end of data in tag html line 1, line 1, column 11 (<string>, line 1)",
  excepcion: "ExceptionReport: One or more BBOX values are null",
  noExiste: "ExceptionReport: No se ha encontrado la parcela 00000A00000000 para el huso 4258",
  timeout: "ReadTimeout: timed out",
  conexion: "ConnectError: [Errno 111] Connection refused",
  toca: "Parcelas no válidas que tocan la finca: 7341002WK7574S: Ring Self-intersection[-2.092679 40.231986]",
  cero:
    "4 parcelas | Ignoradas por no válidas y con superficie 0 en el Catastro (tocan la finca): " +
    "7445401WK7574N: Self-intersection[-2.089642 40.238182] | Ignoradas por no válidas y no " +
    "tocar la finca: 7341002WK7574S: Ring Self-intersection[-2.092679 40.231986]",
  lejos:
    "4 parcelas | Ignoradas por no válidas y no tocar la finca: 7341002WK7574S: Ring " +
    "Self-intersection[-2.092679 40.231986]; 7445401WK7574N: Self-intersection[-2.089642 40.238182]",
};

// Restos técnicos que no deben llegar al usuario.
const TECNICO = /Self-intersection|HTTP \d|Timeout|ConnectError|Errno|Premature|XML:|\[-?\d|\| /;

describe("explicarDetalle", () => {
  it.each(Object.entries(REALES))("«%s» sale en lenguaje llano", (_, detalle) => {
    const frases = explicarDetalle(detalle);
    expect(frases.length).toBeGreaterThan(0);
    for (const frase of frases) expect(frase).not.toMatch(TECNICO);
  });

  it("explica cada parte por separado", () => {
    expect(explicarDetalle(REALES.cero)).toEqual([
      "El Catastro ha devuelto 4 parcelas en el rectángulo que rodea la finca.",
      "No se ha tenido en cuenta la parcela 7445401WK7574N: su límite se cruza consigo mismo " +
        "(latitud 40,238182, longitud -2,089642), pero el Catastro le asigna una superficie de " +
        "0 m², así que no ocupa nada de la finca.",
      "No se ha tenido en cuenta la parcela 7341002WK7574S: su límite se toca a sí mismo en un " +
        "punto (latitud 40,231986, longitud -2,092679), pero no toca la finca, así que no afecta " +
        "al resultado.",
    ]);
  });

  it("una frase por parcela de la lista", () => {
    const frases = explicarDetalle(REALES.lejos);
    expect(frases).toHaveLength(3);
    expect(frases[1]).toContain("7341002WK7574S");
    expect(frases[2]).toContain("7445401WK7574N");
  });

  it("los fallos del servicio dicen qué ha pasado", () => {
    expect(explicarDetalle(REALES.http)).toEqual([
      "El servidor del Catastro ha respondido con un error (código 503).",
    ]);
    expect(explicarDetalle(REALES.timeout)[0]).toContain("ha tardado demasiado");
    expect(explicarDetalle(REALES.conexion)[0]).toContain("No se ha podido establecer la conexión");
    expect(explicarDetalle(REALES.vacio)[0]).toContain("no tiene ninguna parcela");
    expect(explicarDetalle(REALES.excepcion)[0]).toContain("«One or more BBOX values are null»");
    expect(explicarDetalle(REALES.toca)[0]).toMatch(/^La parcela 7341002WK7574S toca la finca/);
  });

  it("lo que no reconoce lo muestra sin inventar una explicación", () => {
    expect(explicarDetalle("algo nuevo")).toEqual(["Información adicional del servidor: «algo nuevo»."]);
    expect(explicarDetalle(null)).toEqual([]);
  });
});
