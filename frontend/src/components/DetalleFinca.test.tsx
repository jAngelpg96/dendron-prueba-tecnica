import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { Capa, Finca } from "../api";
import { DetalleFinca } from "./DetalleFinca";

// El mapa (Leaflet) no hace falta para comprobar el bloque de la capa.
vi.mock("./MapaFinca", () => ({ COLORES: ["#000"], MapaFinca: () => null }));

const finca = (capa: Capa): Finca => ({
  id: 1,
  nombre: "Prueba",
  superficie_ha: 1,
  parcelas: [],
  capas: [capa],
});

const html = (capa: Capa) => {
  const div = document.createElement("div");
  div.innerHTML = renderToStaticMarkup(<DetalleFinca finca={finca(capa)} />);
  return div;
};

describe("detalles técnicos de la capa", () => {
  it("se muestran en un desplegable cerrado, debajo del motivo", () => {
    const div = html({ capa: "catastro", estado: "fallida", motivo: "Inténtelo más tarde.", detalle: "HTTP 503", origen: "servicio" });
    const detalles = div.querySelector("details")!;
    expect(detalles.open).toBe(false);
    expect(detalles.querySelector("summary")!.textContent).toBe("Ver detalles técnicos");
    expect(detalles.textContent).toContain(
      "El servidor del Catastro ha respondido con un error (código 503).",
    );
    expect(detalles.textContent).not.toContain("HTTP 503");
    const capa = div.querySelector(".capa")!.textContent!;
    expect(capa.indexOf("Inténtelo más tarde.")).toBeLessThan(capa.indexOf("Ver detalles técnicos"));
  });

  it("sin detalle no hay desplegable", () => {
    const div = html({ capa: "catastro", estado: "ok", motivo: null, detalle: null });
    expect(div.querySelector("details")).toBeNull();
  });
});
