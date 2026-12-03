import { describe, expect, it } from "vitest";
import { avisoSinCubrir, formatoHaFila, formatoPctFila, tituloCapa } from "./formato";

describe("tituloCapa", () => {
  it("un fallo del servicio dice que no se ha podido consultar el Catastro", () => {
    expect(tituloCapa({ estado: "fallida", origen: "servicio" })).toBe(
      "No se ha podido consultar el Catastro",
    );
  });

  it("un fallo del análisis (p. ej. parcela no válida) tiene otro título", () => {
    expect(tituloCapa({ estado: "fallida", origen: "analisis" })).toBe(
      "No se ha podido completar el análisis del Catastro",
    );
  });

  it("sin origen (fincas guardadas antes de este campo) se trata como fallo del servicio", () => {
    expect(tituloCapa({ estado: "fallida" })).toBe("No se ha podido consultar el Catastro");
  });
});

describe("valores de fila que redondean a 0", () => {
  it("se muestran como «menos de» y no como 0", () => {
    // Parcela 5358703WE0055N en la finca de Melilla: 0,0 ha y 0,0 % tras redondear.
    expect(formatoHaFila(0)).toBe("< 0,0001 ha");
    expect(formatoPctFila(0)).toBe("< 0,01 %");
  });
  it("el resto se muestra igual que siempre", () => {
    expect(formatoHaFila(2.7669)).toBe("2,7669 ha");
    expect(formatoPctFila(0.12)).toBe("0,12 %");
  });
});

describe("avisoSinCubrir", () => {
  it("Melilla: explica la superficie sin parcela (calles)", () => {
    expect(avisoSinCubrir(1.0008, 0.6165)).toBe(
      "Sin parcela catastral: 0,6165 ha (61,60 %). Suelen ser calles, carreteras, caminos o " +
        "cauces, que no tienen parcela en el Catastro.",
    );
  });
  it("Pinarejos: sin_cubrir_ha 0 no muestra nada", () => {
    expect(avisoSinCubrir(13.6089, 0)).toBeNull();
  });
  it("una diferencia despreciable (redondeo) no muestra nada", () => {
    expect(avisoSinCubrir(590.4678, 0.0001)).toBeNull(); // 0,00002 %
    expect(avisoSinCubrir(13.6089, -0.0001)).toBeNull(); // 0,0007 %
  });
  it("si es negativa explica el solape en lenguaje llano", () => {
    const aviso = avisoSinCubrir(10, -0.25)!;
    expect(aviso).toMatch(/^Parcelas solapadas: 0,2500 ha \(2,50 %\)\./);
    expect(aviso).toContain("se pisan entre sí");
    expect(aviso).not.toContain("-");
  });
  it("sin dato (capa no ok) no muestra nada", () => {
    expect(avisoSinCubrir(1, null)).toBeNull();
  });
});
