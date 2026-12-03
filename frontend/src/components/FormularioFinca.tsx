import { useEffect, useState, type FormEvent } from "react";
import { crearFinca, ErrorApi, MENSAJE_ERROR_GENERICO, type Finca } from "../api";

// Sistemas habituales en España, con un nombre que entienda quien no es técnico.
export const OPCIONES_CRS = [
  { valor: "EPSG:25830", texto: "EPSG:25830 · ETRS89 / UTM 30 (centro peninsular)" },
  { valor: "EPSG:25829", texto: "EPSG:25829 · ETRS89 / UTM 29 (oeste: Galicia…)" },
  { valor: "EPSG:25831", texto: "EPSG:25831 · ETRS89 / UTM 31 (este: Cataluña, Baleares)" },
  { valor: "EPSG:25828", texto: "EPSG:25828 · ETRS89 / UTM 28 (Canarias)" },
  { valor: "EPSG:4258", texto: "EPSG:4258 · ETRS89 en grados (longitud, latitud)" },
  { valor: "EPSG:4326", texto: "EPSG:4326 · WGS84 en grados (GPS, Google Maps, móvil)" },
  { valor: "EPSG:4081", texto: "EPSG:4081 · REGCAN95 en grados (Canarias)" },
  { valor: "EPSG:23030", texto: "EPSG:23030 · ED50 / UTM 30 (planos antiguos del centro)" },
  { valor: "EPSG:23029", texto: "EPSG:23029 · ED50 / UTM 29 (planos antiguos del oeste: Galicia…)" },
  { valor: "EPSG:23031", texto: "EPSG:23031 · ED50 / UTM 31 (planos antiguos del este: Cataluña, Baleares)" },
  { valor: "otro", texto: "Otro (escribir el código)" },
  { valor: "ninguno", texto: "No lo sé / sin indicar" },
];

const EJEMPLO = {
  nombre: "Los Pinarejos",
  geometria:
    "POLYGON ((577778.48 4455865.50, 578228.48 4455865.50, 578228.48 4456065.50, " +
    "578008.48 4456065.50, 578008.48 4456265.50, 577778.48 4456265.50, 577778.48 4455865.50))",
  crs: "EPSG:23030",
};

interface Props {
  onCreada: (finca: Finca) => void;
}

export function FormularioFinca({ onCreada }: Props) {
  const [nombre, setNombre] = useState("");
  const [geometria, setGeometria] = useState("");
  const [crs, setCrs] = useState("EPSG:23030");
  const [crsOtro, setCrsOtro] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [segundos, setSegundos] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!enviando) return;
    setSegundos(0);
    const reloj = setInterval(() => setSegundos((s) => s + 1), 1000);
    return () => clearInterval(reloj);
  }, [enviando]);

  async function enviar(evento: FormEvent) {
    evento.preventDefault();
    setError(null);
    setEnviando(true);
    try {
      const finca = await crearFinca({
        nombre,
        geometria,
        crs: crs === "ninguno" ? null : crs === "otro" ? crsOtro : crs,
      });
      onCreada(finca);
      setNombre("");
      setGeometria("");
    } catch (e) {
      setError(e instanceof ErrorApi ? e.message : MENSAJE_ERROR_GENERICO);
    } finally {
      setEnviando(false);
    }
  }

  function rellenarEjemplo() {
    setNombre(EJEMPLO.nombre);
    setGeometria(EJEMPLO.geometria);
    setCrs(EJEMPLO.crs);
    setError(null);
  }

  return (
    <form className="tarjeta formulario" onSubmit={enviar}>
      <h2>Dar de alta una finca</h2>

      <label>
        Nombre
        <input value={nombre} onChange={(e) => setNombre(e.target.value)} disabled={enviando} />
      </label>

      <label>
        Límite de la finca (WKT)
        <textarea
          value={geometria}
          onChange={(e) => setGeometria(e.target.value)}
          rows={5}
          placeholder="POLYGON ((x1 y1, x2 y2, x3 y3, x1 y1))"
          disabled={enviando}
        />
      </label>

      <label>
        Sistema de coordenadas
        <select value={crs} onChange={(e) => setCrs(e.target.value)} disabled={enviando}>
          {OPCIONES_CRS.map((o) => (
            <option key={o.valor} value={o.valor}>
              {o.texto}
            </option>
          ))}
        </select>
      </label>
      {crs === "otro" && (
        <label>
          Código del sistema de coordenadas
          <input
            value={crsOtro}
            onChange={(e) => setCrsOtro(e.target.value)}
            placeholder="EPSG:…"
            disabled={enviando}
          />
        </label>
      )}

      <div className="botones">
        <button type="submit" disabled={enviando}>
          {enviando ? "Analizando…" : "Dar de alta"}
        </button>
        <button type="button" className="secundario" onClick={rellenarEjemplo} disabled={enviando}>
          Rellenar con el ejemplo
        </button>
      </div>

      {enviando && (
        <p className="aviso" role="status">
          Consultando el Catastro… La respuesta puede tardar hasta 30 segundos ({segundos} s).
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
