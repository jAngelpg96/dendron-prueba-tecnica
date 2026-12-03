import type { Capa, EstadoCapa } from "./api";

const numero = (decimales: number) =>
  new Intl.NumberFormat("es-ES", {
    minimumFractionDigits: decimales,
    maximumFractionDigits: decimales,
  });

export const formatoHa = (valor: number) => `${numero(4).format(valor)} ha`;
export const formatoPct = (valor: number) => `${numero(2).format(valor)} %`;

export const TEXTO_ESTADO: Record<EstadoCapa, string> = {
  ok: "Datos del Catastro obtenidos",
  vacio: "Sin parcelas del Catastro",
  fallida: "No se ha podido consultar el Catastro",
};

/** Título de la capa. Una fallida distingue si falló el servicio o el análisis. */
export function tituloCapa(capa: Pick<Capa, "estado" | "origen">): string {
  if (capa.estado === "fallida" && capa.origen === "analisis") {
    return "No se ha podido completar el análisis del Catastro";
  }
  return TEXTO_ESTADO[capa.estado];
}
