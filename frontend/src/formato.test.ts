import { describe, expect, it } from "vitest";
import { tituloCapa } from "./formato";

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
