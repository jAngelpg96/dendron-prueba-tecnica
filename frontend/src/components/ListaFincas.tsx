import type { FincaResumen } from "../api";
import { formatoHa } from "../formato";

interface Props {
  fincas: FincaResumen[];
  seleccionada: number | null;
  onSeleccionar: (id: number) => void;
}

export function ListaFincas({ fincas, seleccionada, onSeleccionar }: Props) {
  return (
    <section className="tarjeta">
      <h2>Fincas</h2>
      {fincas.length === 0 ? (
        <p className="tenue">Todavía no hay fincas dadas de alta.</p>
      ) : (
        <ul className="lista">
          {fincas.map((f) => (
            <li key={f.id}>
              <button
                className={f.id === seleccionada ? "activa" : ""}
                onClick={() => onSeleccionar(f.id)}
              >
                <span>{f.nombre}</span>
                <span className="tenue">{formatoHa(f.superficie_ha)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
