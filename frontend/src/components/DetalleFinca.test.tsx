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

describe("tabla de parcelas", () => {
  const conParcelas = (sin_cubrir_ha: number) => {
    const div = document.createElement("div");
    const f: Finca = {
      id: 22,
      nombre: "Melilla",
      superficie_ha: 1.0008,
      sin_cubrir_ha,
      parcelas: [
        { refcat: "5358703WE0055N", ha_dentro: 0, pct_finca: 0, pct_parcela: 0.12 },
        { refcat: "OTRA", ha_dentro: 0.3843, pct_finca: 38.4, pct_parcela: 50 },
      ],
      capas: [{ capa: "catastro", estado: "ok", motivo: null, detalle: null }],
    };
    div.innerHTML = renderToStaticMarkup(<DetalleFinca finca={f} />);
    return div;
  };

  it("una fila que redondea a 0 dice «menos de»", () => {
    const celdas = [...conParcelas(0.6165).querySelectorAll("tbody tr")[0].querySelectorAll("td")];
    expect(celdas.map((c) => c.textContent)).toEqual([
      "5358703WE0055N",
      "< 0,0001 ha",
      "< 0,01 %",
      "0,12 %",
    ]);
  });

  it("muestra la superficie sin parcela solo si no es despreciable", () => {
    expect(conParcelas(0.6165).querySelector(".sin-cubrir")!.textContent).toContain(
      "Sin parcela catastral: 0,6165 ha (61,60 %)",
    );
    expect(conParcelas(0).querySelector(".sin-cubrir")).toBeNull();
  });
});
