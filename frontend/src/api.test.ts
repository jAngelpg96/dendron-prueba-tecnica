import { afterEach, describe, expect, it, vi } from "vitest";
import { crearFinca, ErrorApi, MENSAJE_ERROR_GENERICO, MENSAJE_SIN_CONEXION } from "./api";

const nueva = { nombre: "X", geometria: "POLYGON ((0 0, 1 0, 1 1, 0 0))", crs: null };

function respuesta(status: number, cuerpo: string) {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(cuerpo, { status })));
}

afterEach(() => vi.unstubAllGlobals());

describe("crearFinca", () => {
  it("envía nombre, geometría y crs null como JSON", async () => {
    respuesta(201, JSON.stringify({ id: 1 }));
    await crearFinca(nueva);
    const [url, init] = vi.mocked(fetch).mock.calls[0];
    expect(String(url)).toMatch(/\/fincas$/);
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual(nueva);
  });

  it("muestra tal cual el detail de la API", async () => {
    const detail = "Falta el sistema de coordenadas (CRS). Indíquelo, por ejemplo EPSG:25830.";
    respuesta(422, JSON.stringify({ detail }));
    await expect(crearFinca(nueva)).rejects.toThrow(new ErrorApi(detail));
  });

  it("usa un mensaje llano si la respuesta no trae detail", async () => {
    respuesta(502, "<html>Bad Gateway</html>");
    await expect(crearFinca(nueva)).rejects.toThrow(MENSAJE_ERROR_GENERICO);
  });

  it("explica que no hay conexión si fetch falla", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(crearFinca(nueva)).rejects.toThrow(MENSAJE_SIN_CONEXION);
  });
});
