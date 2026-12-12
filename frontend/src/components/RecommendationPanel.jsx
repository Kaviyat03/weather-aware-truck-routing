
import { memo } from "react";
import { Alert, AlertTitle, Box, Button, Chip, Paper, Stack, Typography } from "@mui/material";
import { RISK_STYLE, checkpointCoverage, formatDuration, formatHazardTradeoff, formatUtc, miles } from "../tripPresentation";
import DashboardIcon from "./DashboardIcon";
import { RiskChip } from "./RouteOptions";

const mileageLevels = ["severe", "high", "no_travel"];

function cargoRiskIncrease(route) {
  return route?.checkpoints.find(({ risk }) => risk.cargo_escalation && risk.base_level !== risk.level)
    ?.risk.cargo_escalation;
}

function RecommendationReasons({ route, fastest, recommendation }) {
  const comparison = fastest && route.durationSeconds > fastest.durationSeconds
    ? recommendation.comparisons?.find(({ route_id }) => route_id === fastest.id)
    : null;
  const reasons = [["shield", recommendation.explanation]];

  if (comparison) {
    const timing = fastest.name + " is fastest. " + route.name + " takes " + formatDuration(-comparison.extra_seconds) + " longer.";
    const mileageChanged = [comparison.high_miles_avoided, comparison.severe_miles_avoided]
      .some((difference) => Number.isFinite(difference) && difference !== 0);
    reasons.push(["calendar", mileageChanged ? timing + " " + formatHazardTradeoff(comparison, true) + "." : timing]);
  }

  const cargoReason = cargoRiskIncrease(route);
  const fastestCargoReason = comparison && cargoRiskIncrease(fastest);
  if (cargoReason) reasons.push(["weight", route.name + " cargo adjustment. " + cargoReason]);
  else if (fastestCargoReason) reasons.push(["weight", fastest.name + " cargo adjustment. " + fastestCargoReason]);

  return (
    <Box className="recommendation-reasons">
      <Typography variant="h3">Why this route?</Typography>
      <ul role="list">
        {reasons.map(([icon, reason]) => (
          <li key={icon}>
            <DashboardIcon name={icon} />
            <Typography variant="body2" component="span">{reason}</Typography>
          </li>
        ))}
      </ul>
    </Box>
  );
}

export default memo(function RecommendationPanel({ result, onEditDeparture, onRetryWeather, loading }) {
  const { routes, recommendation } = result;
  const route = routes.find(({ id }) => id === recommendation.route_id);
  if (!route) {
    const containsNoTravel = routes.some(({ risk_summary: risk }) => risk.level === "no_travel");
    const allNoTravel = routes.length > 0 && routes.every(({ risk_summary: risk }) => risk.level === "no_travel");
    const retryAvailable = onRetryWeather && !containsNoTravel && result.weather.complete_checkpoints === 0;
    return (
      <Alert component="section" aria-labelledby="recommendation-title" severity={containsNoTravel ? "error" : "warning"}>
        <AlertTitle id="recommendation-title" component="h2" variant="h2">No advisable route available</AlertTitle>
        <Typography variant="body2">
          {allNoTravel
            ? "No route is advised for this departure time. Every option includes No Travel conditions. Try a later departure."
            : recommendation.explanation}
        </Typography>
        <Box component="ul" sx={{ my: 1, pl: 2 }}>
          {routes.map((option) => (
            <Typography component="li" variant="body2" key={option.id}>
              <strong>{option.name}</strong> · {option.risk_summary.exclusion_reason || RISK_STYLE[option.risk_summary.level].label}
            </Typography>
          ))}
        </Box>
        {retryAvailable ? (
          <Button color="inherit" variant="outlined" onClick={onRetryWeather} disabled={loading}>
            {loading ? "Retrying trip…" : "Retry same trip"}
          </Button>
        ) : (
          <Button color="inherit" variant="outlined" onClick={onEditDeparture} disabled={loading}
            aria-label="Edit departure time">Edit Departure Time</Button>
        )}
      </Alert>
    );
  }

  const risk = route.risk_summary;
  const fastest = routes.find(({ id }) => recommendation.fastest_route_ids?.includes(id));
  const metrics = [
    ["Travel time", formatDuration(route.durationSeconds)],
    ["Distance", miles.format(route.distanceMiles) + " mi"],
    ["Estimated arrival (UTC)", formatUtc(route.arrivalTime)],
    ["Weather coverage", checkpointCoverage(route)],
  ];

  return (
    <Paper component="section" aria-labelledby="recommendation-title" variant="outlined"
      sx={{ p: { xs: 2, md: 3 }, borderLeft: "4px solid #0D9488" }}>
      <div className="recommendation-layout">
        <Stack spacing={2} sx={{ minWidth: 0 }}>
          <Stack direction="row" useFlexGap spacing={1} sx={{ alignItems: "center", flexWrap: "wrap" }}>
            <Chip size="small" icon={<DashboardIcon name="shield" />} label="Recommended route" aria-label="Recommended route"
              sx={{ bgcolor: "#CCFBF1", color: "#115E59", fontWeight: 700, "& .MuiChip-icon": { color: "inherit" } }} />
            <Typography id="recommendation-title" variant="h2" sx={{ fontSize: "1.5rem", fontWeight: 700 }}>{route.name}</Typography>
            <RiskChip level={risk.level} />
          </Stack>
          <dl className="recommendation-metrics">
            {metrics.map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
            ))}
          </dl>
          <Stack direction="row" useFlexGap spacing={1} role="group" aria-label="Risk mileage at arrival"
            sx={{ flexWrap: "wrap", borderTop: 1, borderColor: "divider", pt: 1 }}>
            {mileageLevels.map((level) => {
              const style = RISK_STYLE[level];
              const label = style.label + " " + miles.format(risk.miles[level]) + " mi";
              return <Chip size="small" key={level} label={label} aria-label={label}
                sx={{ color: style.color, bgcolor: style.background, fontWeight: 700 }} />;
            })}
          </Stack>
        </Stack>
        <RecommendationReasons {...{ route, fastest, recommendation }} />
      </div>
    </Paper>
  );
});
