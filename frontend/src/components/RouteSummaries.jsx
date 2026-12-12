
import { memo, useState } from "react";
import { Box, Card, CardActionArea, Paper, Stack, Typography } from "@mui/material";
import { compareExposure } from "../forecastVisualization";
import { RISK_STYLE, ROUTE_COLORS, formatRouteTradeoff, formatUtc, formatWeather, miles } from "../tripPresentation";

const averageScore = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
const levels = Object.keys(RISK_STYLE);

function Metrics({ values }) {
  return (
    <dl className="metric-list">
      {values.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  );
}

function RiskDistribution({ mileage }) {
  const present = levels.filter((level) => mileage[level] > 0);
  if (!present.length) return null;
  const label = present.map((level) => RISK_STYLE[level].label + " " + miles.format(mileage[level]) + " miles").join(", ");
  return (
    <Box role="img" aria-label={"ETA risk distribution. " + label}
      sx={{ display: "flex", height: 8, borderRadius: 1, overflow: "hidden", bgcolor: "divider" }}>
      {present.map((level) => (
        <Box key={level} sx={{ flex: mileage[level], bgcolor: RISK_STYLE[level].markerColor || RISK_STYLE[level].color }} />
      ))}
    </Box>
  );
}

const EtaComparison = memo(function EtaComparison({ routes, recommendation, selectedId, onSelect }) {
  const recommendedRoute = routes.find(({ id }) => id === recommendation.route_id);
  return (
    <div className="analysis-grid">
      {routes.map((route, index) => {
        const risk = route.risk_summary;
        const recommended = route === recommendedRoute;
        const selected = route.id === selectedId;
        const comparison = recommendation.comparisons?.find(({ route_id }) => route_id === route.id);
        const status = recommended ? "Recommended" : risk.eligible ? "Eligible alternative" : "Excluded";
        return (
          <Card key={route.id} component="article" variant="outlined" sx={{
            borderColor: selected ? "primary.main" : "divider",
            borderTop: "4px solid", borderTopColor: ROUTE_COLORS[index % ROUTE_COLORS.length],
            bgcolor: recommended ? "#F0FDFA" : "background.paper", minWidth: 0,
          }}>
            <CardActionArea aria-pressed={selected} aria-label={`Compare ${route.name} and highlight it on the map`}
              onClick={() => onSelect(route.id)} sx={{ p: 2, height: "100%", alignContent: "start", textAlign: "start" }}>
              <Stack spacing={1.5}>
                <Typography variant="h3">{route.name}</Typography>
                <Metrics values={[
                  ["Average risk (0–4)", risk.average_score == null ? "Unavailable" : averageScore.format(risk.average_score)],
                  ["Recommendation status", status],
                ]} />
                <Box sx={{ borderTop: 1, borderColor: "divider", pt: 1.5 }}>
                  <Typography variant="subtitle2" sx={{ mb: 1 }}>Risk mileage at arrival</Typography>
                  <RiskDistribution mileage={risk.miles} />
                  <Box sx={{ mt: 1 }}>
                    <Metrics values={levels.map((level) => [RISK_STYLE[level].label, miles.format(risk.miles[level]) + " mi"])} />
                  </Box>
                </Box>
                {comparison && recommendedRoute && (
                  <Typography variant="body2" color="text.secondary">
                    Compared with {recommendedRoute.name} · {formatRouteTradeoff(comparison)}
                  </Typography>
                )}
              </Stack>
            </CardActionArea>
          </Card>
        );
      })}
    </div>
  );
});

function ForecastExposure({ routes, frame, metric, selectedTime }) {
  const { eligibleCount, leaders, equalExposure, tiedOnExposure, durationTiebreak } = compareExposure(routes, frame);
  const label = metric.label.toLowerCase();
  const names = leaders.map(({ name }) => name).join(", ");
  let summary = names;
  if (eligibleCount < 2) summary = "Two routes with complete coverage are needed to compare exposure.";
  else if (equalExposure) summary = "Equal exposure across " + eligibleCount + " comparable routes.";
  else if (tiedOnExposure.length) summary = tiedOnExposure.map(({ name }) => name).join(", ") + " tie on the lowest exposure.";
  return (
    <Stack spacing={1.25} sx={{ pt: 1.5 }}>
      <Typography variant="body2" color="text.secondary">
        This preview uses {formatUtc(selectedTime)} along every route. The trip recommendation uses each checkpoint’s arrival forecast.
      </Typography>
      <Typography variant="body2"><strong>Lowest {label} exposure</strong> · {summary}</Typography>
      {durationTiebreak && <Typography variant="caption">{names} has the shortest duration among the tied routes.</Typography>}
      {eligibleCount < routes.length && <Typography variant="caption">{routes.length - eligibleCount} routes excluded from exposure ranking for incomplete coverage.</Typography>}
      <div className="analysis-grid">
        {routes.map((route, index) => {
          const stats = frame.routes[index];
          return (
            <Box key={route.id} sx={{ bgcolor: "background.default", p: 1.5, borderRadius: 1 }}>
              <Typography variant="h3" sx={{ mb: 1 }}>{route.name}</Typography>
              <Metrics values={[
                ["Maximum " + label, formatWeather(stats.maximum, metric.unit)],
                ["Distance-weighted average", formatWeather(stats.average, metric.unit)],
                ...["High", "Severe", "No Travel"].map((level, i) => [level + " miles", stats.coveredMiles > 0 ? miles.format(stats.riskMiles[i + 2]) + " mi" : "Unavailable"]),
                ["Checkpoint coverage", stats.available + "/" + stats.checkpointCount],
                ["Mileage coverage", miles.format(stats.coveredMiles) + "/" + miles.format(stats.totalMiles) + " mi"],
              ]} />
            </Box>
          );
        })}
      </div>
    </Stack>
  );
}

export default function RouteComparison({ result, selectedId, frame, metric, selectedTime, onSelect }) {
  const [previewOpen, setPreviewOpen] = useState(false);
  const { routes, recommendation } = result;
  return (
    <Stack component="section" spacing={1.5} aria-labelledby="route-comparison">
      <Box>
        <Typography id="route-comparison" variant="h2">Route comparison</Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>Compare risk at arrival. Select a route to inspect its checkpoints.</Typography>
      </Box>
      <EtaComparison {...{ routes, recommendation, selectedId, onSelect }} />
      <Paper component="details" variant="outlined" onToggle={(event) => setPreviewOpen(event.currentTarget.open)} sx={{ p: 1.75 }}>
        <Typography component="summary" variant="body2" fontWeight={750}>
          {metric.label} exposure at the preview hour
        </Typography>
        {previewOpen && <ForecastExposure {...{ routes, frame, metric, selectedTime }} />}
      </Paper>
    </Stack>
  );
}
