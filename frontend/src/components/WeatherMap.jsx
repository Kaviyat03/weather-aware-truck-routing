import { memo, useCallback, useEffect, useMemo, useRef } from "react";
import { Box, Button, Typography } from "@mui/material";
import L from "leaflet";
import "leaflet.heat";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Marker, Pane, Polyline, Popup, TileLayer, useMap } from "react-leaflet";
import { forecastColor, heatGradient, riskLevel } from "../forecastVisualization";
import { RISK_STYLE, formatUtc, formatWeather, miles } from "../tripPresentation";
import DashboardIcon from "./DashboardIcon";

const DEFAULT_CENTER = [39.5, -98.35];
const CORRIDOR_RADIUS_METERS = 16000;
const ROUTE_PANES = ["truck-routes", "recommended-route", "selected-route"];
const endpointIcons = ["A", "B"].map((letter, index) => L.divIcon({
  className: `trip-endpoint ${index ? "trip-endpoint-arrival" : "trip-endpoint-departure"}`,
  html: `<span>${letter}</span>`,
  iconSize: [32, 36],
  iconAnchor: [16, 36],
  popupAnchor: [0, -32],
}));

function FitTrip({ bounds }) {
  const map = useMap();
  const fit = useCallback(() => {
    if (!bounds?.isValid()) return;
    map.fitBounds(bounds, { padding: [32, 32], maxZoom: 12, animate: false });
  }, [bounds, map]);
  useEffect(() => {
    fit();
    function fitOnResize({ oldSize, newSize }) {
      if (oldSize.x !== newSize.x) fit();
    }
    map.on("resize", fitOnResize);
    return () => { map.off("resize", fitOnResize); };
  }, [fit, map]);
  if (!bounds?.isValid()) return null;
  return (
    <Button color="inherit" variant="outlined" size="small" startIcon={<DashboardIcon name="fit" fontSize="small" />} onClick={(event) => { event.stopPropagation(); fit(); }}
      onDoubleClick={(event) => event.stopPropagation()}
      sx={{ position: "absolute", top: 12, right: 12, zIndex: 500, bgcolor: "background.paper", borderColor: "divider", boxShadow: 1, minHeight: 36 }}>
      Fit all routes
    </Button>
  );
}

function HeatLayer({ points, metric }) {
  const map = useMap();
  const layerRef = useRef(null);
  const pointsRef = useRef([]);
  const visibleRef = useRef(false);
  useEffect(() => {
    const layer = L.heatLayer([], { max: 1, maxZoom: 0, minOpacity: 0.1 });
    layerRef.current = layer;
    layer.addTo(map);

    function resizeHeat() {
      const center = map.latLngToContainerPoint(map.getCenter());
      const metersPerPixel = map.distance(map.containerPointToLatLng(center), map.containerPointToLatLng(center.add([1, 0])));
      const footprint = Math.min(30, CORRIDOR_RADIUS_METERS / metersPerPixel);
      visibleRef.current = footprint >= 2;
      layer.setOptions({ radius: Math.max(1, footprint * 0.6), blur: Math.max(1, footprint * 0.4) });
      layer.setLatLngs(visibleRef.current ? pointsRef.current : []);
    }

    resizeHeat();
    map.on("moveend", resizeHeat);
    return () => {
      map.off("moveend", resizeHeat);
      // Leaflet.heat can still have a draw queued when React removes the layer.
      L.Util.cancelAnimFrame(layer._frame);
      layer._frame = null;
      map.removeLayer(layer);
      layerRef.current = null;
    };
  }, [map]);

  useEffect(() => { layerRef.current?.setOptions({ gradient: heatGradient(metric) }); }, [metric]);

  useEffect(() => {
    pointsRef.current = points;
    layerRef.current?.setLatLngs(visibleRef.current ? points : []);
  }, [points]);
  return null;
}

const WindArrows = memo(function WindArrows({ arrows }) {
  const icons = useMemo(() => arrows.map(({ bearing }) => L.divIcon({
    className: "forecast-wind-arrow",
    html: `<span style="transform:rotate(${bearing}deg)">↑</span>`,
    iconSize: [16, 16], iconAnchor: [8, 23],
  })), [arrows]);

  return (
    <Pane name="forecast-wind-arrows" style={{ zIndex: 452 }}>
      {arrows.map(({ position }, index) => (
        <Marker key={position.join(",")} position={position} icon={icons[index]} interactive={false} keyboard={false} />
      ))}
    </Pane>
  );
});

function CheckpointPopup({ shape, index, metric, selectedTime, sample, focus }) {
  const map = useMap();
  const popupRef = useRef(null);
  const { route } = shape;
  const { checkpoint, position } = shape.checkpoints[index];
  const weather = checkpoint.weather;
  const selectedRisk = RISK_STYLE[riskLevel(sample.score)];
  const { risk } = checkpoint;
  const etaRisk = RISK_STYLE[risk.level];
  const explanation = risk.cargo_escalation
    ? risk.explanation.replace(risk.cargo_escalation, "").trim()
    : risk.explanation;
  useEffect(() => {
    if (!focus) return;
    const center = map.project(position).subtract([0, Math.min(135, map.getSize().y / 2 - 20)]);
    map.panTo(map.unproject(center), { animate: false });
    const popup = popupRef.current?.getElement();
    const close = popup?.querySelector(".leaflet-popup-close-button");
    close?.focus({ preventScroll: true });
  }, [focus, map, position]);

  return (
    <Popup ref={popupRef} position={position} maxWidth={285} maxHeight={270} autoPan={false} className="checkpoint-popup">
      <div className="checkpoint-popup-heading">
        <strong>{route.name} · Checkpoint {index + 1}</strong>
        <span>{miles.format(checkpoint.distance_from_origin_miles)} mi from origin</span>
        <span>Arrives {formatUtc(checkpoint.estimated_arrival_time_utc)}</span>
      </div>
      <div className="checkpoint-popup-section">Weather at arrival</div>
      <dl className="checkpoint-popup-values">
        {checkpoint.risk.base_level && <><dt>Base weather risk</dt><dd>{RISK_STYLE[checkpoint.risk.base_level].label}</dd></>}
        <dt>Overall ETA-based risk</dt><dd style={{ color: etaRisk.color }}>{etaRisk.label}</dd>
        <dt>Wind at ETA</dt><dd>{formatWeather(weather?.wind_speed_mph, "mph")}</dd>
        <dt>Rainfall at ETA</dt><dd>{formatWeather(weather?.rain_inches_per_hour, "in/hr")}</dd>
        <dt>Snowfall at ETA</dt><dd>{formatWeather(weather?.snowfall_inches_per_hour, "in/hr")}</dd>
        <dt>Temperature at ETA</dt><dd>{formatWeather(weather?.temperature_f, "°F")}</dd>
      </dl>
      <div className="checkpoint-popup-explanation">
        {explanation}
        {risk.cargo_escalation && <div className="checkpoint-popup-cargo">{risk.cargo_escalation}</div>}
      </div>
      <div className="checkpoint-popup-section">Selected forecast hour</div>
      <dl className="checkpoint-popup-values">
        <dt>Forecast preview</dt><dd>{formatUtc(selectedTime)}</dd>
        <dt>{metric.label}</dt><dd>{formatWeather(sample.value, metric.unit)}</dd>
        <dt>{metric.label} risk</dt><dd style={{ color: selectedRisk.color }}>{selectedRisk.label}</dd>
      </dl>
    </Popup>
  );
}

const ETA_WIDTH = [0, 0.75, 1.5, 2, 2.5];
const ETA_DASHES = { 3: "8 4", 4: "2 3 8 3" };

const SegmentLine = memo(function SegmentLine({ positions, score, etaScore, zero, metric, weight, opacity, handlers }) {
  return <Polyline positions={positions} pathOptions={{ color: forecastColor(metric, score, zero),
    weight: weight + (ETA_WIDTH[etaScore] ?? 0), dashArray: etaScore === null ? "2 5" : ETA_DASHES[etaScore] ?? "", opacity }} eventHandlers={handlers} />;
});

const RouteCorridor = memo(function RouteCorridor({ shape, forecast, metric, priority, recommended, dimmed, onSelect }) {
  const { route, positions, segments, color } = shape;
  const handlers = useMemo(() => ({ click: () => onSelect(route.id) }), [onSelect, route.id]);
  const width = [4, 6, 7][priority];
  const opacity = dimmed ? 0.36 : 1;
  return (
    <>
      <Polyline positions={positions} pathOptions={{ color: "#fff", weight: width + (recommended ? 10 : 7), opacity: opacity * 0.9, interactive: false }} />
      <Polyline positions={positions} eventHandlers={handlers} pathOptions={{
        color, weight: width + (recommended ? 6 : 4), opacity,
      }} />
      {segments.map((segment, index) => segment.positions && (
        <SegmentLine key={index} positions={segment.positions} handlers={handlers} weight={width} metric={metric} etaScore={segment.etaScore} opacity={opacity}
          score={forecast[index].score} zero={forecast[index].zero} />
      ))}
    </>
  );
});

const WeatherCheckpoint = memo(function WeatherCheckpoint({ markerRenderer, position, etaRisk, score, zero, metric, selected, dimmed, handlers }) {
  const risk = RISK_STYLE[etaRisk];
  const fillColor = risk.markerColor || risk.color;
  return (
    <CircleMarker center={position} renderer={markerRenderer} radius={selected ? 5 : 3.5}
      pathOptions={{ fillColor, fillOpacity: dimmed ? 0.32 : 0.95, opacity: dimmed ? 0.4 : 1,
        color: forecastColor(metric, score, zero), weight: selected ? 2.5 : 1.75,
        dashArray: score === null ? "2 2" : "" }} eventHandlers={handlers} />
  );
});

const CheckpointMarkers = memo(function CheckpointMarkers({ shape, readings, metric, selected, dimmed, renderer, onOpen }) {
  const handlers = useMemo(() => shape.checkpoints.map((_, index) => ({ click: () => onOpen(shape.route.id, index) })), [shape, onOpen]);
  return shape.checkpoints.map(({ checkpoint, position }, index) => (
    <WeatherCheckpoint key={checkpoint.checkpoint_id} position={position} markerRenderer={renderer} metric={metric} etaRisk={checkpoint.risk.level}
      score={readings[index].score} zero={readings[index].value === 0}
      selected={selected} dimmed={dimmed} handlers={handlers[index]} />
  ));
});

function routePriority(routeId, selectedId, recommendedId) {
  if (routeId === selectedId) return 2;
  return routeId === recommendedId ? 1 : 0;
}

const RouteLabel = memo(function RouteLabel({ shape, recommended, selected, dimmed, onSelect }) {
  const icon = useMemo(() => {
    const label = document.createElement("span");
    label.textContent = shape.route.name;
    label.style.borderColor = shape.color;
    if (recommended || selected) label.className = "route-map-label-recommended";
    return L.divIcon({ className: "route-map-label", html: label, iconSize: [68, 24], iconAnchor: [34, 28] });
  }, [shape, recommended, selected]);
  const handlers = useMemo(() => ({ click: () => onSelect(shape.route.id) }), [onSelect, shape.route.id]);
  const offset = Math.floor((shape.positions.length - 1) * (0.42 + (shape.index % 3) * 0.12));
  return <Marker position={shape.positions[offset]} icon={icon} opacity={dimmed ? 0.74 : 1}
    title={`Select ${shape.route.name}${recommended ? ", recommended" : ""}`} eventHandlers={handlers} />;
});

function RouteLayers({ shapes, frame, metric, selectedTime, selectedId, recommendedId, onSelect, onOpen, mapPopup }) {
  const map = useMap();
  const markerRenderer = useMemo(() => L.svg({ pane: "truck-checkpoints" }), []);
  useEffect(() => () => { map.removeLayer(markerRenderer); }, [map, markerRenderer]);

  const popupShape = shapes.find(({ route }) => route.id === mapPopup?.routeId);

  return (
    <>
      {ROUTE_PANES.map((name, priority) => (
        <Pane key={name} name={name} style={{ zIndex: 440 + priority }}>
          {shapes.map((shape) => routePriority(shape.route.id, selectedId, recommendedId) === priority && (
            <RouteCorridor key={shape.route.id} shape={shape} priority={priority} onSelect={onSelect} metric={metric}
              recommended={shape.route.id === recommendedId} dimmed={Boolean(selectedId && shape.route.id !== selectedId)}
              forecast={frame.routes[shape.index].segments} />
          ))}
        </Pane>
      ))}
      <Pane name="truck-checkpoints" style={{ zIndex: 460 }}>
        {shapes.map((shape) => (
          <CheckpointMarkers key={shape.route.id} shape={shape} renderer={markerRenderer} onOpen={onOpen} metric={metric}
            selected={shape.route.id === selectedId} dimmed={Boolean(selectedId && shape.route.id !== selectedId)}
            readings={frame.routes[shape.index].samples} />
        ))}
      </Pane>
      <Pane name="truck-route-labels" style={{ zIndex: 465 }}>
        {shapes.map((shape) => <RouteLabel key={shape.route.id} shape={shape} recommended={shape.route.id === recommendedId}
          selected={shape.route.id === selectedId} dimmed={Boolean(selectedId && shape.route.id !== selectedId)} onSelect={onSelect} />)}
      </Pane>
      {popupShape && <CheckpointPopup key={mapPopup.opening} shape={popupShape} index={mapPopup.index} focus={mapPopup.focus}
        selectedTime={selectedTime} metric={metric} sample={frame.routes[popupShape.index].samples[mapPopup.index]} />}
    </>
  );
}

export default function WeatherMap({ result, shapes, frame, metric, selectedTime, selectedId, recommendedId,
  heatmapEnabled, loading, noRoutes, mapPopup, onSelect, onOpen }) {
  const bounds = useMemo(() => shapes.length ? L.latLngBounds(shapes.flatMap(({ positions }) => positions)) : null, [shapes]);
  const endpoints = shapes[0]?.positions;

  return (
    <>
      <Box sx={{ position: "relative", height: "100%" }}>
        <MapContainer className="trip-map" center={DEFAULT_CENTER} zoom={4} preferCanvas scrollWheelZoom={false}>
          <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
            attribution={'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Routes &copy; <a href="https://www.tomtom.com/">TomTom</a> · Weather <a href="https://open-meteo.com/">Open-Meteo</a>'} />
          <FitTrip bounds={bounds} />
          {result && heatmapEnabled && <HeatLayer points={frame.points} metric={metric} />}
          {frame.arrows.length > 0 && <WindArrows arrows={frame.arrows} />}
          <RouteLayers {...{ shapes, frame, metric, selectedTime, selectedId, recommendedId, onSelect, onOpen, mapPopup }} />
          {endpoints && [endpoints[0], endpoints.at(-1)].map((position, index) => {
            const place = index === 0 ? result.origin.label : result.destination.label;
            const label = `${index === 0 ? "Origin" : "Destination"} · ${place}`;
            return <Marker key={index} position={position} icon={endpointIcons[index]} title={label} alt={label}><Popup>{label}</Popup></Marker>;
          })}
        </MapContainer>
        {!result && <Box className="trip-map-message" role="status">
          <DashboardIcon name="route" color="primary" />
          <Typography variant="body2" fontWeight={700}>
            {loading ? "Searching for truck routes…" : noRoutes ? "No routes to display" : "Ready to plan a trip"}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {loading ? "We’ll check the forecast at each checkpoint." : noRoutes ? "Adjust the trip details and search again." : "Enter your trip details to see route options and weather along the way."}
          </Typography>
        </Box>}
      </Box>
    </>
  );
}
