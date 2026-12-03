// Cliente de la API de fincas. Los errores de la API ({"detail": "texto"}) ya están
// en lenguaje llano, así que se muestran tal cual.
import type { Geometry } from "geojson";

export const API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export type EstadoCapa = "ok" | "vacio" | "fallida";

export interface Capa {
  capa: string;
  estado: EstadoCapa;
  motivo: string | null;
  detalle?: string | null;
  // Solo si es fallida: "servicio" (el Catastro no respondió bien) o "analisis"
  // (respondió, pero el cruce con la finca no se pudo completar).
  origen?: "servicio" | "analisis" | null;
}

export interface Parcela {
  refcat: string;
  ha_dentro: number;
  pct_finca: number;
  pct_parcela: number;
  geojson?: Geometry;
}

export interface Finca {
  id: number;
  nombre: string;
  superficie_ha: number;
  parcelas: Parcela[];
  capas: Capa[];
  crs?: string;
  geojson?: Geometry;
  sin_cubrir_ha?: number | null;
}

export interface FincaResumen {
  id: number;
  nombre: string;
  superficie_ha: number;
}

export interface NuevaFinca {
  nombre: string;
  geometria: string;
  crs: string | null;
}

export const MENSAJE_SIN_CONEXION =
  "No se ha podido conectar con el servidor. Compruebe su conexión o inténtelo más tarde.";
export const MENSAJE_ERROR_GENERICO =
  "El servidor ha respondido con un error. Inténtelo más tarde.";

export class ErrorApi extends Error {}

async function pedir<T>(ruta: string, init?: RequestInit): Promise<T> {
  let respuesta: Response;
  try {
    respuesta = await fetch(`${API_URL}${ruta}`, init);
  } catch {
    throw new ErrorApi(MENSAJE_SIN_CONEXION);
  }
  if (!respuesta.ok) {
    let detalle: unknown;
    try {
      detalle = ((await respuesta.json()) as { detail?: unknown }).detail;
    } catch {
      // El cuerpo no es JSON: se usa el mensaje genérico.
    }
    throw new ErrorApi(typeof detalle === "string" && detalle ? detalle : MENSAJE_ERROR_GENERICO);
  }
  return (await respuesta.json()) as T;
}

export const listarFincas = () => pedir<FincaResumen[]>("/fincas");

export const obtenerFinca = (id: number) => pedir<Finca>(`/fincas/${id}`);

export const crearFinca = (finca: NuevaFinca) =>
  pedir<Finca>("/fincas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(finca),
  });
