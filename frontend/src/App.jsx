import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Alert, AppBar, Box, Button, Chip, LinearProgress, Paper, Stack, Typography } from "@mui/material";
import { ThemeProvider, createTheme } from "@mui/material/styles";
import CssBaseline from "@mui/material/CssBaseline";
import { NavLink, Route, Routes, useLocation } from "react-router";
import TripForm from "./components/TripForm";
import DashboardIcon from "./components/DashboardIcon";
import RecommendationPanel from "./components/RecommendationPanel";
import RouteOptions from "./components/RouteOptions";
import ForecastTimeline, { WeatherToolbar } from "./components/WeatherForecastControls";
import { buildForecastFrame, forecastTimestamp, METRICS, prepareRoutes } from "./forecastVisualization";
import { checkBackend, findRoutes } from "./services/api";
import { departureInputId, initialTripValues } from "./tripDraft";
import { ROUTE_COLORS, formatUtc } from "./tripPresentation";
import "./App.css";

const WeatherMap = lazy(() => import("./components/WeatherMap"));
const RouteComparison = lazy(() => import("./components/RouteSummaries"));
const CheckpointAnalysis = lazy(() => import("./components/CheckpointAnalysis"));
const RiskMethodology = lazy(() => import("./components/RiskMethodology"));
const EMPTY = [];

const theme = createTheme({
  palette: {
    primary: { main: "#2563EB", contrastText: "#FFFFFF" },
    secondary: { main: "#0F172A" },
    background: { default: "#F8FAFC", paper: "#FFFFFF" },
    text: { primary: "#0F172A", secondary: "#475569" },
    divider: "#E2E8F0",
  },
  typography: {
    fontFamily: 'Inter, "Segoe UI", system-ui, sans-serif',
    h1: { fontSize: "clamp(1.65rem, 3.2vw, 2.35rem)", fontWeight: 750, letterSpacing: "-0.04em", lineHeight: 1.15 },
    h2: { fontSize: "1.25rem", fontWeight: 750, letterSpacing: "-0.02em" },
    h3: { fontSize: "1rem", fontWeight: 700 },
    caption: { fontSize: "0.8125rem" },
  },
  shape: { borderRadius: 12 },
  components: {
    MuiButton: { defaultProps: { disableElevation: true }, styleOverrides: { root: { textTransform: "none", fontWeight: 700, borderRadius: 8 } } },
    MuiOutlinedInput: { styleOverrides: { root: { borderRadius: 8 } } },
    MuiPaper: { styleOverrides: { outlined: { boxShadow: "0 2px 5px rgb(15 23 42 / 4%)" } } },
    MuiFormHelperText: { styleOverrides: { root: { fontSize: "0.8125rem" } } },
    MuiSlider: { styleOverrides: { markLabel: { fontSize: "0.8125rem" } } },
  },
});

function SiteHeader() {
  const [online, setOnline] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    queueMicrotask(async () => {
      if (signal.aborted) return;
      const healthy = await checkBackend(signal);
      if (!signal.aborted) setOnline(healthy);
    });
    return () => controller.abort();
  }, []);

  const status = online === null ? "Checking" : online ? "Live" : "Offline";
  return (
    <AppBar position="sticky" color="secondary" elevation={0} className="site-bar">
      <Box className="page-width site-header">
        <NavLink end to="/" className="site-brand" aria-label="WeatherRoute home">
          <span className="brand-icon"><DashboardIcon name="truck" fontSize="small" /></span>
          <span>WeatherRoute</span>
          <span className="site-tagline">Weather-aware truck routing</span>
        </NavLink>
        <Box component="nav" className="site-nav" aria-label="Main navigation">
          <NavLink end to="/" aria-label="Route Planner">
            <DashboardIcon name="route" fontSize="small" /><span>Route Planner</span>
          </NavLink>
          <NavLink to="/methodology" aria-label="How risk works">
            <DashboardIcon name="shield" fontSize="small" /><span>How risk works</span>
          </NavLink>
        </Box>
        <span className="site-status" data-status={status.toLowerCase()} role="status" aria-label="Connection status">
          <span className="site-status-dot" aria-hidden="true" />
          {status}
        </span>
      </Box>
    </AppBar>
  );
}

function TripOverview({ result, trip, loading, plannerOpen, plannerId, onEdit, summaryRef }) {
  const action = plannerOpen ? "Hide planner" : "Edit trip";
  const facts = [
    ["calendar", "Departure " + formatUtc(trip.departureTime)],
    ["weight", "Cargo " + trip.loadWeight.toLocaleString() + " lb"],
    ["destination", "Every " + trip.interval + " mi"],
  ];
  return (
    <Box component="header" className="trip-overview" ref={summaryRef} tabIndex={-1}>
      <Typography component="h1" variant="h1" className="trip-title">
        {result.origin.label} <span className="journey-arrow">→</span> {result.destination.label}
      </Typography>
      <Button className="trip-action" variant="text" onClick={onEdit} disabled={loading} aria-expanded={plannerOpen}
        aria-label={action} aria-controls={plannerOpen ? plannerId : undefined}
        startIcon={<DashboardIcon name={plannerOpen ? "collapse" : "edit"} />}>
        {action}
      </Button>
      <Box className="trip-facts" role="group" aria-label="Trip details">
        {facts.map(([icon, label]) => (
          <Chip key={icon} icon={<DashboardIcon name={icon} />} label={label}
            aria-label={icon === "destination" ? "Checkpoints " + label.toLowerCase() : label} variant="outlined" />
        ))}
      </Box>
    </Box>
  );
}

export default function App() {
  const { pathname } = useLocation();
  const [draft, setDraft] = useState(initialTripValues);
  const [plannerOpen, setPlannerOpen] = useState(true);
  const [plan, setPlan] = useState(null);
  const [weatherType, setWeatherType] = useState("wind");
  const [selectedId, setSelectedId] = useState(null);
  const [forecastHour, setForecastHour] = useState(0);
  const [heatmapEnabled, setHeatmapEnabled] = useState(true);
  const [mapPopup, setMapPopup] = useState(null);
  const [routeError, setRouteError] = useState(null);
  const [loading, setLoading] = useState(false);
  const [draftChanged, setDraftChanged] = useState(false);
  const submitting = useRef(false);
  const summaryRef = useRef(null);
  const mapRef = useRef(null);
  const plannerId = useId();
  const result = plan?.result;
  const interval = plan?.trip.interval;
  const routes = result?.routes ?? EMPTY;
  const weather = result?.weather;
  const locations = weather?.locations ?? EMPTY;
  const recommendedId = result?.recommendation.route_id;
  const metric = METRICS[weatherType];
  const shapes = useMemo(() => prepareRoutes(routes, locations, interval).map((shape, index) => ({
    ...shape, index, color: ROUTE_COLORS[index % ROUTE_COLORS.length],
  })), [routes, locations, interval]);
  const frame = useMemo(() => buildForecastFrame(shapes, weather, metric, forecastHour),
    [shapes, weather, metric, forecastHour]);
  const selectedTime = forecastTimestamp(weather, forecastHour);

  useEffect(() => {
    document.title = pathname === "/methodology" ? "Risk Methodology | WeatherRoute" : "Route Planner | WeatherRoute";
    window.scrollTo(0, 0);
  }, [pathname]);

  const chooseRoute = useCallback((routeId) => {
    setSelectedId(routeId);
    setMapPopup(null);
  }, []);

  const openCheckpoint = useCallback((routeId, index, focus = false) => {
    setSelectedId(routeId);
    setMapPopup((previous) => ({ routeId, index, focus, opening: (previous?.opening ?? 0) + 1 }));
    if (focus) mapRef.current?.scrollIntoView({ block: "start" });
  }, []);

  function togglePlanner() {
    setPlannerOpen(!plannerOpen);
    if (!plannerOpen) requestAnimationFrame(() => document.getElementById(plannerId)?.querySelector("input")?.focus());
  }

  function focusDeparture() {
    setPlannerOpen(true);
    requestAnimationFrame(() => document.getElementById(departureInputId)?.focus());
  }

  function updateDraft(values) {
    setDraft(values);
    setDraftChanged(true);
    setRouteError(null);
  }

  async function handleTripSubmit(nextPayload) {
    if (submitting.current) return;
    submitting.current = true;
    setRouteError(null);
    setDraftChanged(true);
    setLoading(true);
    try {
      const nextResult = await findRoutes(nextPayload);
      setPlan({ result: nextResult, trip: nextPayload });
      chooseRoute(nextResult.recommendation.route_id ?? nextResult.routes[0]?.id ?? null);
      setDraftChanged(false);
      setPlannerOpen(false);
      requestAnimationFrame(() => summaryRef.current?.focus());
    } catch (error) {
      setRouteError(error);
    } finally {
      submitting.current = false;
      setLoading(false);
    }
  }

  const plannerPage = (
    <main className="page-width planner-page">
      {result ? (
        <TripOverview {...{ result, loading, plannerOpen, plannerId, summaryRef }} trip={plan.trip} onEdit={togglePlanner} />
      ) : (
        <header className="page-intro">
          <Typography variant="h1">Plan your next journey</Typography>
          <Typography color="text.secondary" sx={{ mt: 1, maxWidth: "68ch" }}>
            Compare truck routes using real-time routing, forecast weather and cargo-specific risk analysis.
          </Typography>
        </header>
      )}
      {result && draftChanged && (
        <Alert severity="info" role="status">
          Showing the previous trip plan for {result.origin.label} to {result.destination.label}.
          {loading ? " Your updated trip is being checked." : " Select Find Routes to apply your edits."}
        </Alert>
      )}
      {result && <RecommendationPanel result={result} loading={loading} onEditDeparture={focusDeparture} />}
      {result && result.routeCount < result.requestedRouteCount && (
        <Alert severity="info">{result.routeCount} of {result.requestedRouteCount} truck routes were available for this trip.</Alert>
      )}
      {weather && (weather.issues?.length > 0 || weather.complete_checkpoints < weather.total_checkpoints) && (
        <Alert severity="warning">
          Arrival forecasts are incomplete. {weather.complete_checkpoints} of {weather.total_checkpoints} checkpoints have all required weather readings.
        </Alert>
      )}
      <div className="workspace-grid">
        <div className="workspace-sidebar">
          {plannerOpen && (
            <Paper component="section" id={plannerId} className="planner-area" aria-labelledby="trip-planner" variant="outlined" sx={{ p: { xs: 2, lg: 2.5 } }}>
              <Typography id="trip-planner" variant="h2" sx={{ mb: 1 }}>Trip planner</Typography>
              <TripForm values={draft} onSubmit={handleTripSubmit} onChange={updateDraft} loading={loading} serverErrors={routeError?.fields} />
              {routeError && <Alert severity={routeError.code === "no_routes" ? "warning" : "error"} sx={{ mt: 2 }}>{routeError.message}</Alert>}
            </Paper>
          )}
          {result && <RouteOptions result={result} selectedId={selectedId} onSelect={chooseRoute} />}
        </div>
        <Paper component="section" variant="outlined" className="map-workspace" aria-labelledby="trip-map-title" aria-busy={loading} ref={mapRef}>
          <Stack className="map-toolbar" direction="row" useFlexGap sx={{ flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 1.25 }}>
            <Typography id="trip-map-title" variant="h2">Trip corridor</Typography>
            {result && <WeatherToolbar {...{ weatherType, setWeatherType, heatmapEnabled, setHeatmapEnabled }} />}
          </Stack>
          <Box className="map-viewport">
            {loading && <LinearProgress aria-label="Finding routes and checking weather" sx={{ position: "absolute", inset: "0 0 auto", zIndex: 1 }} />}
            <Suspense fallback={<Box className="trip-map" sx={{ display: "grid", placeItems: "center" }} role="status">Loading map…</Box>}>
              <WeatherMap {...{ result, shapes, frame, metric, selectedTime, selectedId, recommendedId, heatmapEnabled, loading, mapPopup }}
                noRoutes={routeError?.code === "no_routes"} onSelect={chooseRoute} onOpen={openCheckpoint} />
            </Suspense>
          </Box>
          {result && <ForecastTimeline {...{ metric, forecastHour, setForecastHour, heatmapEnabled, selectedTime, frame }}
            referenceTime={weather?.reference_time_utc} />}
        </Paper>
      </div>
      {result && (
        <Suspense fallback={<Typography variant="body2" role="status">Loading route comparison…</Typography>}>
          <RouteComparison {...{ result, selectedId, frame, metric, selectedTime }} onSelect={chooseRoute} />
          <CheckpointAnalysis {...{ routes, selectedId }} onSelect={chooseRoute} onInspect={openCheckpoint} />
        </Suspense>
      )}
    </main>
  );

  return (
    <ThemeProvider theme={theme}>
      <CssBaseline />
      <Box className="weatherroute-shell">
        <SiteHeader />
        <Routes>
          <Route path="/" element={plannerPage} />
          <Route path="/methodology" element={
            <Suspense fallback={<main className="page-width page-intro" role="status">Loading risk methodology…</main>}>
              <RiskMethodology />
            </Suspense>
          } />
        </Routes>
      </Box>
    </ThemeProvider>
  );
}
