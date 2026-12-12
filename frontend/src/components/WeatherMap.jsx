import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Box, Button, Typography } from "@mui/material";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { CircleMarker, MapContainer, Marker, Pane, Polyline, Popup, TileLayer, useMap } from "react-leaflet";
import { crossesRoundedRiskBoundary, forecastColor, riskLevel } from "../forecastVisualization";
import { RISK_STYLE, formatDuration, formatUtc, formatWeather, miles } from "../tripPresentation";
import DashboardIcon from "./DashboardIcon";
import WeatherHeatLayer from "./WeatherHeatLayer";

const DEFAULT_CENTER = [39.5, -98.35];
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
    map.closePopup();
    map.fitBounds(bounds, { padding: [32, 32], maxZoom: 12, animate: false });
  }, [bounds, map]);
  useEffect(fit, [fit]);
  if (!bounds?.isValid()) return null;
  return (
    <Button color="inherit" variant="outlined" size="small" startIcon={<DashboardIcon name="fit" fontSize="small" />} onClick={(event) => { event.stopPropagation(); fit(); }}
      onDoubleClick={(event) => event.stopPropagation()}
      sx={{ position: "absolute", top: 12, right: 12, zIndex: 500, bgcolor: "background.paper", borderColor: "divider", boxShadow: 1, minHeight: 36 }}>
      Fit all routes
    </Button>
  );
}

function ObserveMapSize() {
  const map = useMap();
  useEffect(() => {
    let frame;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => map.invalidateSize({ debounceMoveend: true }));
    });
    observer.observe(map.getContainer());
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [map]);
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

function CorridorPopup({ position, className, focus, children }) {
  const map = useMap();
  const popupRef = useRef(null);
  useEffect(() => {
    const popup = popupRef.current;
    const container = map.getContainer();
    if (focus) container.scrollIntoView({ block: "start" });
    let frame;
    let focusClose = focus;

    function fitPopup() {
      if (!popup.isOpen()) return;
      const { x, y } = map.getSize();
      const viewport = container.getBoundingClientRect();
      const stickyBar = document.querySelector(".site-bar")?.getBoundingClientRect().bottom ?? 0;
      const topPadding = Math.min(Math.max(80, stickyBar - viewport.top + 12), y - 136);
      const attribution = container.querySelector(".leaflet-control-attribution");
      const bottomPadding = Math.max(24, (attribution?.offsetHeight ?? 0) + 8);
      L.setOptions(popup, {
        maxWidth: Math.min(288, x - 64),
        maxHeight: Math.min(272, y - topPadding - bottomPadding - 52),
      });
      popup.update();

      // Measure the rendered content, including the close button, after React mounts the portal.
      const element = popup.getElement();
      const rect = element.getBoundingClientRect();
      const left = viewport.left + 12;
      const top = viewport.top + topPadding;
      const right = viewport.right - 12;
      const bottom = viewport.bottom - bottomPadding;
      const dx = rect.left < left ? Math.floor(rect.left - left) : Math.max(0, Math.ceil(rect.right - right));
      const dy = rect.top < top ? Math.floor(rect.top - top) : Math.max(0, Math.ceil(rect.bottom - bottom));
      if (dx || dy) map.panBy([dx, dy], { animate: false });
      if (focusClose) {
        element.querySelector(".leaflet-popup-close-button")?.focus({ preventScroll: true });
        focusClose = false;
      }
    }

    function scheduleFit() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(fitPopup);
    }

    const observer = new ResizeObserver(scheduleFit);
    observer.observe(popup.getElement());
    scheduleFit();
    map.on("resize zoomend", scheduleFit);
    return () => {
      observer.disconnect();
      map.off("resize zoomend", scheduleFit);
      cancelAnimationFrame(frame);
    };
  }, [focus, map]);

  const size = map.getSize();
  return (
    <Popup ref={popupRef} position={position} maxWidth={Math.min(288, size.x - 64)} maxHeight={Math.min(272, size.y - 156)}
      autoPan={false} className={className}>
      {children}
    </Popup>
  );
}

function CheckpointPopup({ shape, index, metric, selectedTime, sample, focus }) {
  const { route } = shape;
  const { checkpoint, position } = shape.checkpoints[index];
  const weather = checkpoint.weather;
  const selectedRisk = RISK_STYLE[riskLevel(sample.score)];
  const { risk } = checkpoint;
  const etaRisk = RISK_STYLE[risk.level];
  const explanation = risk.cargo_escalation
    ? risk.explanation.replace(risk.cargo_escalation, "").trim()
    : risk.explanation;
  return (
    <CorridorPopup position={position} focus={focus} className="checkpoint-popup">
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
        {crossesRoundedRiskBoundary(weather, risk) && <div>Risk uses the unrounded forecast reading.</div>}
        {risk.cargo_escalation && <div className="checkpoint-popup-cargo">{risk.cargo_escalation}</div>}
      </div>
      <div className="checkpoint-popup-section">Selected forecast hour</div>
      <dl className="checkpoint-popup-values">
        <dt>Forecast preview</dt><dd>{formatUtc(selectedTime)}</dd>
        <dt>{metric.label}</dt><dd>{formatWeather(sample.value, metric.unit)}</dd>
        <dt>{metric.label} risk</dt><dd style={{ color: selectedRisk.color }}>{selectedRisk.label}</dd>
      </dl>
    </CorridorPopup>
  );
}

function RouteSummaryPopup({ route, position, recommended }) {
  const risk = RISK_STYLE[route.risk_summary.level];
  return (
    <CorridorPopup position={position} className="checkpoint-popup route-summary-popup">
      <div className="checkpoint-popup-heading">
        <strong>{route.name}</strong>
        {recommended && <span className="map-summary-recommended">Recommended route</span>}
      </div>
      <dl className="checkpoint-popup-values">
        <dt>Distance</dt><dd>{miles.format(route.distanceMiles)} mi</dd>
        <dt>Travel time</dt><dd>{formatDuration(route.durationSeconds)}</dd>
        <dt>Estimated arrival</dt><dd>{formatUtc(route.arrivalTime)}</dd>
        <dt>Overall risk</dt><dd style={{ color: risk.color }}>{risk.label}</dd>
      </dl>
    </CorridorPopup>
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
  const handlers = useMemo(() => ({ click: ({ latlng }) => onSelect(route.id, latlng) }), [onSelect, route.id]);
  const width = [4, 6, 7][priority];
  const opacity = dimmed ? 0.6 : 1;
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
      pathOptions={{ fillColor, fillOpacity: dimmed ? 0.44 : 0.95, opacity: dimmed ? 0.55 : 1,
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

function labelPosition(shape, fraction = 0.5) {
  return shape.positions[Math.round((shape.positions.length - 1) * fraction)];
}

function RouteLabels({ shapes, selectedId, recommendedId, onSelect }) {
  const map = useMap();
  const [zoom, setZoom] = useState(() => map.getZoom());
  useEffect(() => {
    const syncZoom = () => setZoom(map.getZoom());
    map.on("zoomend", syncZoom);
    return () => { map.off("zoomend", syncZoom); };
  }, [map]);

  const labels = useMemo(() => {
    const placed = [];
    const ordered = [...shapes].sort((a, b) =>
      routePriority(b.route.id, selectedId, recommendedId) - routePriority(a.route.id, selectedId, recommendedId));
    for (const shape of ordered) {
      const candidates = [0.5, 0.35, 0.65, 0.22, 0.78].map((fraction) => {
        const position = labelPosition(shape, fraction);
        return { position, point: map.project(position, zoom) };
      });
      // Stagger labels only when placing them directly along the routes would overlap.
      for (const offset of [0, 34, -34, 68, -68]) {
        const choice = candidates.find(({ point }) => placed.every((other) =>
          Math.abs(point.x - other.point.x) >= 84 || Math.abs((point.y - offset) - (other.point.y - other.offset)) >= 34));
        if (choice) {
          placed.push({ shape, ...choice, offset });
          break;
        }
      }
    }
    return placed;
  }, [map, shapes, selectedId, recommendedId, zoom]);

  return labels.map(({ shape, position, offset }) => (
    <RouteLabel key={shape.route.id} {...{ shape, position, offset, onSelect }}
      recommended={shape.route.id === recommendedId} selected={shape.route.id === selectedId} />
  ));
}

const RouteLabel = memo(function RouteLabel({ shape, position, offset, recommended, selected, onSelect }) {
  const icon = useMemo(() => {
    const label = document.createElement("span");
    label.textContent = shape.route.name;
    label.style.borderColor = shape.color;
    if (recommended) label.classList.add("route-map-label-recommended");
    if (selected) label.classList.add("route-map-label-selected");
    return L.divIcon({ className: "route-map-label", html: label, iconSize: [68, 24], iconAnchor: [34, 28 + offset] });
  }, [shape, offset, recommended, selected]);
  const handlers = useMemo(() => ({ click: () => onSelect(shape.route.id, position) }), [onSelect, position, shape.route.id]);
  const label = `Select ${shape.route.name}${recommended ? ", recommended" : ""}`;
  return <Marker position={position} icon={icon} title={label} alt={label}
    zIndexOffset={selected ? 1000 : recommended ? 500 : 0} eventHandlers={handlers} />;
});

function RouteLayers({ shapes, frame, metric, selectedTime, selectedId, recommendedId, onSummarize, onOpen, mapPopup }) {
  const map = useMap();
  const markerRenderer = useMemo(() => L.svg({ pane: "truck-checkpoints" }), []);
  useEffect(() => () => { map.removeLayer(markerRenderer); }, [map, markerRenderer]);

  const popupShape = shapes.find(({ route }) => route.id === mapPopup?.routeId);

  return (
    <>
      {ROUTE_PANES.map((name, priority) => (
        <Pane key={name} name={name} style={{ zIndex: 440 + priority }}>
          {shapes.map((shape) => routePriority(shape.route.id, selectedId, recommendedId) === priority && (
            <RouteCorridor key={shape.route.id} shape={shape} priority={priority} onSelect={onSummarize} metric={metric}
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
        <RouteLabels {...{ shapes, selectedId, recommendedId }} onSelect={onSummarize} />
      </Pane>
      {popupShape && (mapPopup.position
        ? <RouteSummaryPopup key={mapPopup.opening} route={popupShape.route} position={mapPopup.position}
            recommended={popupShape.route.id === recommendedId} />
        : <CheckpointPopup key={mapPopup.opening} shape={popupShape} index={mapPopup.index} focus={mapPopup.focus}
            selectedTime={selectedTime} metric={metric} sample={frame.routes[popupShape.index].samples[mapPopup.index]} />)}
    </>
  );
}

export default function WeatherMap({ result, shapes, frame, interval, metric, selectedTime, selectedId, recommendedId,
  heatmapEnabled, loading, noRoutes, mapPopup, onSummarize, onOpen }) {
  const bounds = useMemo(() => shapes.length ? L.latLngBounds(shapes.flatMap(({ positions }) => positions)) : null, [shapes]);
  const endpoints = shapes[0]?.positions;
  const selection = shapes.find(({ route }) => route.id === selectedId);

  return (
    <>
      <Box sx={{ position: "relative", height: "100%" }}>
        <MapContainer className="trip-map" center={DEFAULT_CENTER} zoom={4} preferCanvas scrollWheelZoom={false}>
          <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
            attribution={'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Routes &copy; <a href="https://www.tomtom.com/">TomTom</a> · Weather <a href="https://open-meteo.com/">Open-Meteo</a>'} />
          <ObserveMapSize />
          <FitTrip bounds={bounds} />
          {result && <WeatherHeatLayer {...{ shapes, frame, interval, metric }} enabled={heatmapEnabled} />}
          {frame.arrows.length > 0 && <WindArrows arrows={frame.arrows} />}
          <RouteLayers {...{ shapes, frame, metric, selectedTime, selectedId, recommendedId, onSummarize, onOpen, mapPopup }} />
          {endpoints && [endpoints[0], endpoints.at(-1)].map((position, index) => {
            const place = index === 0 ? result.origin.label : result.destination.label;
            const label = `${index === 0 ? "Origin" : "Destination"} · ${place}`;
            return <Marker key={index} position={position} icon={endpointIcons[index]} title={label} alt={label}><Popup>{label}</Popup></Marker>;
          })}
          {selection && (
            <Button className="map-summary-trigger" size="small" variant="outlined"
              startIcon={<DashboardIcon name="info" fontSize="small" />}
              onClick={() => onSummarize(selection.route.id, labelPosition(selection))}>
              {selection.route.name} summary
            </Button>
          )}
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
