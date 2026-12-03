import { useCallback, useEffect, useState } from "react";
import {
  ErrorApi,
  listarFincas,
  MENSAJE_ERROR_GENERICO,
  obtenerFinca,
  type Finca,
  type FincaResumen,
} from "./api";
import { DetalleFinca } from "./components/DetalleFinca";
import { FormularioFinca } from "./components/FormularioFinca";
import { ListaFincas } from "./components/ListaFincas";

const mensaje = (e: unknown) => (e instanceof ErrorApi ? e.message : MENSAJE_ERROR_GENERICO);

export function App() {
  const [fincas, setFincas] = useState<FincaResumen[]>([]);
  const [finca, setFinca] = useState<Finca | null>(null);
  const [error, setError] = useState<string | null>(null);

  const recargar = useCallback(async () => {
    try {
      setFincas(await listarFincas());
      setError(null);
    } catch (e) {
      setError(mensaje(e));
    }
  }, []);

  useEffect(() => {
    void recargar();
  }, [recargar]);

  async function seleccionar(id: number) {
    try {
      setFinca(await obtenerFinca(id));
      setError(null);
    } catch (e) {
      setError(mensaje(e));
    }
  }

  function creada(nueva: Finca) {
    setFinca(nueva);
    void recargar();
  }

  return (
    <div className="pagina">
      <header>
        <h1>Fincas y Catastro</h1>
        <p className="tenue">
          Dé de alta una finca con su límite y vea qué parcelas del Catastro ocupa.
        </p>
      </header>
      <main>
        <div className="columna">
          <FormularioFinca onCreada={creada} />
          <ListaFincas fincas={fincas} seleccionada={finca?.id ?? null} onSeleccionar={seleccionar} />
        </div>
        <div className="columna ancha">
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {finca ? (
            <DetalleFinca finca={finca} />
          ) : (
            <section className="tarjeta vacia">
              <p className="tenue">Elija una finca de la lista o dé de alta una nueva.</p>
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
