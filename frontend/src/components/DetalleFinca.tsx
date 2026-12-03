import type { Finca } from "../api";
import { explicarDetalle } from "../detalle";
import {
  avisoSinCubrir,
  formatoHa,
  formatoHaFila,
  formatoPct,
  formatoPctFila,
  tituloCapa,
} from "../formato";
import { COLORES, MapaFinca } from "./MapaFinca";

export function DetalleFinca({ finca }: { finca: Finca }) {
  const catastro = finca.capas.find((c) => c.capa === "catastro");
  const sumaHa = finca.parcelas.reduce((s, p) => s + p.ha_dentro, 0);
  const sumaPct = finca.parcelas.reduce((s, p) => s + p.pct_finca, 0);
  const sinCubrir = finca.parcelas.length > 0 ? avisoSinCubrir(finca.superficie_ha, finca.sin_cubrir_ha) : null;

  return (
    <section className="tarjeta detalle">
      <h2>{finca.nombre}</h2>
      <p>
        Superficie: <strong>{formatoHa(finca.superficie_ha)}</strong>
        {finca.crs && <span className="tenue"> · coordenadas recibidas en {finca.crs}</span>}
      </p>

      {catastro && (
        <div className={`capa capa-${catastro.estado}`} role="status">
          <strong>Catastro: {tituloCapa(catastro)}.</strong>
          {catastro.motivo && <span> {catastro.motivo}</span>}
          {catastro.detalle && (
            <details className="detalles-tecnicos">
              <summary>Ver detalles técnicos</summary>
              <ul>
                {explicarDetalle(catastro.detalle).map((frase) => (
                  <li key={frase}>{frase}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}

      <MapaFinca finca={finca} />

      {finca.parcelas.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>Referencia catastral</th>
              <th>Superficie dentro</th>
              <th title="Parte común / superficie de la finca">% de la finca</th>
              <th title="Parte común / superficie de la parcela entera">% de la parcela</th>
            </tr>
          </thead>
          <tbody>
            {finca.parcelas.map((p, i) => (
              <tr key={p.refcat}>
                <td>
                  <span className="muestra" style={{ background: COLORES[i % COLORES.length] }} />
                  {p.refcat}
                </td>
                <td>{formatoHaFila(p.ha_dentro)}</td>
                <td>{formatoPctFila(p.pct_finca)}</td>
                <td>{formatoPctFila(p.pct_parcela)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td>Total</td>
              <td>{formatoHa(sumaHa)}</td>
              <td>{formatoPct(sumaPct)}</td>
              <td />
            </tr>
          </tfoot>
        </table>
      )}
      {sinCubrir && (
        <p className="sin-cubrir" role="note">
          {sinCubrir}
        </p>
      )}
      {finca.parcelas.length > 0 && (
        <p className="tenue nota">
          Los totales, junto con la superficie sin parcela catastral si la hay, coinciden con la
          superficie de la finca y con el 100 %; pueden diferir en la última cifra porque cada
          fila está redondeada. «% de la parcela» indica qué parte de cada parcela queda dentro
          de la finca y no tiene por qué sumar 100 %.
        </p>
      )}
    </section>
  );
}
