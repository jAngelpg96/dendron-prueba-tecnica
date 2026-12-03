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

// Valores de una fila de parcela. La API redondea a 4 decimales en ha y a 2 en %,
// pero solo incluye cruces de más de 0,01 m², así que un 0 redondeado no es una
// parcela vacía: se muestra como «menos de».
export const formatoHaFila = (valor: number) => (valor === 0 ? "< 0,0001 ha" : formatoHa(valor));
export const formatoPctFila = (valor: number) => (valor === 0 ? "< 0,01 %" : formatoPct(valor));

/**
 * Explica la superficie de la finca que no cubre ninguna parcela (sin_cubrir_ha > 0)
 * o la que cuentan dos veces parcelas solapadas (< 0). Devuelve null si no hay dato
 * o si es despreciable: menos del 0,005 %, que se mostraría como 0,00 %.
 */
export function avisoSinCubrir(superficieHa: number, sinCubrirHa: number | null | undefined): string | null {
  if (sinCubrirHa == null || superficieHa <= 0) return null;
  const pct = (100 * sinCubrirHa) / superficieHa;
  if (Math.abs(pct) < 0.005) return null;
  const cantidad = `${formatoHa(Math.abs(sinCubrirHa))} (${formatoPct(Math.abs(pct))})`;
  if (sinCubrirHa > 0) {
    return (
      `Sin parcela catastral: ${cantidad}. Suelen ser calles, carreteras, caminos o cauces, ` +
      "que no tienen parcela en el Catastro."
    );
  }
  return (
    `Parcelas solapadas: ${cantidad}. En el Catastro hay parcelas que se pisan entre sí, así ` +
    "que esa superficie aparece en más de una fila y la suma supera la de la finca."
  );
}
