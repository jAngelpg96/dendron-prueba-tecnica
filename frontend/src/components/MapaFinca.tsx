import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { useEffect } from "react";
import { GeoJSON, MapContainer, TileLayer, Tooltip, useMap } from "react-leaflet";
import type { Finca } from "../api";

// Colores distinguibles para las parcelas; la finca va con borde negro encima.
export const COLORES = ["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d", "#1f78b4"];

function Encuadrar({ finca }: { finca: Finca }) {
  const mapa = useMap();
  useEffect(() => {
    if (finca.geojson) {
      mapa.fitBounds(L.geoJSON(finca.geojson).getBounds(), { padding: [20, 20] });
    }
  }, [finca, mapa]);
  return null;
}

export function MapaFinca({ finca }: { finca: Finca }) {
  return (
    <MapContainer className="mapa" center={[40.4, -3.7]} zoom={6} scrollWheelZoom>
      <TileLayer
        attribution='&copy; colaboradores de <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {finca.parcelas.map((p, i) =>
        p.geojson ? (
          <GeoJSON
            key={`${finca.id}-${p.refcat}`}
            data={p.geojson}
            style={{ color: COLORES[i % COLORES.length], weight: 1, fillOpacity: 0.45 }}
          >
            <Tooltip sticky>
              {p.refcat}: {p.pct_finca.toLocaleString("es-ES")} % de la finca
            </Tooltip>
          </GeoJSON>
        ) : null,
      )}
      {finca.geojson && (
        <GeoJSON
          key={`finca-${finca.id}`}
          data={finca.geojson}
          style={{ color: "#000", weight: 3, fill: false }}
        />
      )}
      <Encuadrar finca={finca} />
    </MapContainer>
  );
}
