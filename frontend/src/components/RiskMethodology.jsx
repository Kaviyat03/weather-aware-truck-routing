
import { Box, Button, Paper, Stack, Table, TableBody, TableCell, TableHead, TableRow, Typography } from "@mui/material";
import { Link } from "react-router";
import DashboardIcon from "./DashboardIcon";
import { RiskChip } from "./RouteOptions";

const workflow = [
  ["route", "Find truck routes", "Retrieve available truck route alternatives from TomTom."],
  ["interval", "Place checkpoints", "Sample each route at the chosen mileage interval and estimate when the truck will reach each point."],
  ["wind", "Match forecasts to ETAs", "Look up forecast weather for the hour of each checkpoint’s estimated arrival."],
  ["shield", "Compare eligible routes", "Apply weather and cargo rules, then rank routes that have sufficient coverage and pass the No Travel check."],
];
const riskLevels = ["low", "moderate", "high", "severe", "no_travel"];
const thresholds = [
  ["wind", "Wind", "mph", ["Below 25", "25 to below 35", "35 to below 45", "45 to below 55", "55 or above"]],
  ["rain", "Rainfall", "in/hr", ["Below 0.10", "0.10 to below 0.25", "0.25 to below 0.50", "0.50 to 1.00", "Above 1.00"]],
  ["snow", "Snowfall", "in/hr", ["Below 0.5", "0.5 to below 1.0", "1.0 to below 2.0", "2.0 to 3.0", "Above 3.0"]],
];
const loadRules = [
  ["Wind of 55 mph or above", "No Travel at any cargo weight.", "Example · 56 mph carrying 10,000 lb is No Travel.", "no_travel"],
  ["Wind of 45 to below 55 mph", "No Travel when cargo exceeds 30,000 lb.", "Example · 50 mph carrying 30,001 lb is No Travel.", "no_travel"],
  ["Wind of 35 to below 45 mph", "Severe when cargo exceeds 40,000 lb.", "Example · 40 mph carrying 40,001 lb is Severe.", "severe"],
];
const priorities = ["Fewest Severe-risk miles", "Fewest High-risk miles", "Lowest average risk", "Shortest travel time"];
const sources = [
  ["TomTom", "Truck routes and geocoding", "https://www.tomtom.com/"],
  ["Open-Meteo", "Weather forecasts", "https://open-meteo.com/"],
  ["OpenStreetMap", "Map data and attribution", "https://www.openstreetmap.org/copyright"],
  ["Leaflet", "Interactive map rendering", "https://leafletjs.com/"],
];

function Section({ id, title, children }) {
  return (
    <Stack component="section" spacing={1.5} aria-labelledby={id}>
      <Typography id={id} variant="h2">{title}</Typography>
      {children}
    </Stack>
  );
}

function ThresholdTable({ icon, title, unit, bands }) {
  return (
    <Paper variant="outlined" sx={{ overflow: "hidden", minWidth: 0 }}>
      <Stack direction="row" spacing={1} sx={{ p: 1.5, alignItems: "center" }}>
        <DashboardIcon name={icon} color="primary" />
        <Typography variant="h3">{title}</Typography>
      </Stack>
      <Table size="small" aria-label={title + " risk thresholds"}>
        <TableHead sx={{ bgcolor: "background.default" }}><TableRow>
          <TableCell scope="col" sx={{ fontWeight: 700 }}>Reading ({unit})</TableCell>
          <TableCell scope="col" sx={{ fontWeight: 700 }}>Risk</TableCell>
        </TableRow></TableHead>
        <TableBody>
          {bands.map((band, index) => <TableRow key={band}>
            <TableCell>{band}</TableCell>
            <TableCell><RiskChip level={riskLevels[index]} /></TableCell>
          </TableRow>)}
        </TableBody>
      </Table>
    </Paper>
  );
}

export default function RiskMethodology() {
  return (
    <main className="page-width methodology-page">
      <header className="methodology-intro">
        <Stack direction="row" useFlexGap sx={{ justifyContent: "space-between", gap: 2, flexWrap: "wrap", alignItems: "center" }}>
          <Box>
            <Typography variant="h1">Understanding Route Risk</Typography>
            <Typography sx={{ mt: 1, color: "#CBD5E1", maxWidth: "64ch" }}>
              Learn how WeatherRoute evaluates weather conditions, cargo weight and travel time to compare truck routes.
            </Typography>
          </Box>
          <Button component={Link} to="/" variant="contained" startIcon={<DashboardIcon name="route" />} sx={{ minHeight: 42 }}>
            Plan a Trip
          </Button>
        </Stack>
      </header>

      <Section id="how-weatherroute-works" title="How WeatherRoute works">
        <Box component="ol" className="methodology-steps">
          {workflow.map(([icon, title, body]) => (
            <Paper component="li" key={title} variant="outlined" sx={{ p: 1.75 }}>
              <Stack spacing={1}>
                <Box className="methodology-icon"><DashboardIcon name={icon} fontSize="small" /></Box>
                <Typography variant="h3">{title}</Typography>
                <Typography variant="body2" color="text.secondary">{body}</Typography>
              </Stack>
            </Paper>
          ))}
        </Box>
      </Section>

      <Section id="weather-thresholds" title="Weather risk thresholds">
        <div className="analysis-grid">
          {thresholds.map(([icon, title, unit, bands]) => <ThresholdTable key={title} {...{ icon, title, unit, bands }} />)}
        </div>
        <Typography variant="body2" color="text.secondary">
          Shared thresholds use the higher severity. Rainfall of exactly 1.00 in/hr and snowfall of exactly 3.0 in/hr stay Severe.
          The highest applicable weather or cargo rule determines checkpoint risk.
        </Typography>
      </Section>

      <Section id="truck-load-rules" title="Truck load safety rules">
        <div className="analysis-grid">
          {loadRules.map(([title, rule, example, level]) => (
            <Paper key={title} variant="outlined" sx={{ p: 1.75 }}>
              <Stack spacing={1} sx={{ alignItems: "start" }}>
                <RiskChip level={level} />
                <Typography variant="h3">{title}</Typography>
                <Typography variant="body2">{rule}</Typography>
                <Typography variant="caption" color="text.secondary">{example}</Typography>
              </Stack>
            </Paper>
          ))}
        </div>
      </Section>

      <Section id="route-ranking" title="Route recommendation">
        <Paper variant="outlined" sx={{ p: 2 }}>
          <Box className="recommendation-grid">
            <Stack component="ol" spacing={0.75} sx={{ mt: 0, mb: 0, pl: 2.5 }}>
              {priorities.map((priority) => <Typography key={priority} component="li" variant="body2" fontWeight={700}>{priority}</Typography>)}
            </Stack>
            <Stack spacing={1}>
              <Typography variant="body2">
                Routes are compared in this order. Each next criterion is used only if the previous one ties.
                A slower route can win if it has fewer Severe-risk miles.
              </Typography>
              <Typography variant="body2">
                A route with any No Travel checkpoint or incomplete essential weather coverage is excluded.
                If every route is excluded, the planner shows why it cannot recommend one.
              </Typography>
            </Stack>
          </Box>
        </Paper>
      </Section>

      <Section id="arrival-vs-preview" title="Arrival risk and forecast preview">
        <div className="methodology-pair">
          <Paper variant="outlined" sx={{ p: 1.75 }}>
            <Typography variant="h3" sx={{ mb: 0.75 }}>Risk at arrival</Typography>
            <Typography variant="body2" color="text.secondary">Uses weather at the truck’s estimated arrival at each checkpoint. These readings determine the trip recommendation.</Typography>
          </Paper>
          <Paper variant="outlined" sx={{ p: 1.75 }}>
            <Typography variant="h3" sx={{ mb: 0.75 }}>Forecast preview</Typography>
            <Typography variant="body2" color="text.secondary">Uses one selected forecast hour across the corridor. The slider updates the selected weather layer and exposure figures while the arrival-based recommendation stays fixed.</Typography>
          </Paper>
        </div>
      </Section>

      <Section id="data-sources" title="Data sources and limitations">
        <div className="methodology-sources">
          {sources.map(([name, use, url]) => (
            <Paper key={name} variant="outlined" sx={{ p: 1.5 }}>
              <Typography component="a" href={url} variant="body2" color="primary.dark" fontWeight={750}>{name}</Typography>
              <Typography variant="body2" color="text.secondary">{use}</Typography>
            </Paper>
          ))}
        </div>
        <Typography variant="body2" color="text.secondary">
          Forecasts can change, route availability depends on the routing provider, and travel times are estimates.
          Missing forecasts reduce recommendation reliability. WeatherRoute supports planning decisions and cannot guarantee travel safety.
        </Typography>
      </Section>
    </main>
  );
}
