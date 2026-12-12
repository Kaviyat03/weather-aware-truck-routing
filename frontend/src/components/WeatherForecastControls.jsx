import { Box, FormControlLabel, MenuItem, Slider, Stack, Switch, TextField, Typography } from "@mui/material";
import { METRICS, MISSING_FORECAST_COLOR, NEUTRAL_FORECAST_COLOR, riskLevel, severityBands, weatherScore } from "../forecastVisualization";
import { RISK_STYLE, formatUtc } from "../tripPresentation";
import DashboardIcon from "./DashboardIcon";

const marks = [0, 12, 24, 36, 48].map((value) => ({ value, label: `${value}h` }));

function LegendItem({ color, heatColor, hollow, children }) {
  return (
    <Stack component="span" direction="row" spacing={1} sx={{ alignItems: "center" }}>
      <Box component="span" aria-hidden="true" sx={{ width: heatColor ? 18 : 10, height: 10,
        borderRadius: heatColor ? "3px" : "50%", flexShrink: 0,
        background: heatColor ? `linear-gradient(90deg, ${color} 50%, ${heatColor} 50%)` : hollow ? "transparent" : color,
        border: hollow ? `2px dashed ${color}` : "1px solid #475569" }} />
      <Typography component="span" variant="caption">{children}</Typography>
    </Stack>
  );
}

function Legend({ metric, heatmapEnabled, referenceTime, hasArrows }) {
  return (
    <Box component="details" className="forecast-legend">
      <Typography component="summary" variant="body2" fontWeight={700}
        sx={{ cursor: "pointer", px: 1, py: 0.75, border: 1, borderColor: "divider", borderRadius: 1 }}>{metric.label} intensity legend</Typography>
      <Box sx={{ pt: 1.5 }}>
        <Stack spacing={1}>
          <Typography variant="subtitle2">{metric.label} at the preview hour ({metric.unit})</Typography>
          <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
            {severityBands(metric).map((band, index) => (
              <LegendItem key={band} color={metric.colors[index]} heatColor={heatmapEnabled ? metric.heatColors[index] : undefined}>
                {RISK_STYLE[riskLevel(index)].label} {band}
              </LegendItem>
            ))}
            {metric.neutralZero && <LegendItem color={NEUTRAL_FORECAST_COLOR}>Measured zero</LegendItem>}
            <LegendItem color={MISSING_FORECAST_COLOR} hollow>Unknown</LegendItem>
          </Stack>
          {heatmapEnabled && <Typography variant="caption" color="text.secondary">
            Swatches show the route colour on the left and heatmap tint on the right. Heat blends nearby readings along each route and fades away from it.
          </Typography>}
          {hasArrows && <Typography variant="caption">Arrows point in the direction the wind is blowing.</Typography>}
          <Typography variant="subtitle2">Risk at arrival</Typography>
          <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
            {Object.values(RISK_STYLE).map(({ label, color, markerColor }) => (
              <LegendItem key={label} color={markerColor || color}>{label}</LegendItem>
            ))}
          </Stack>
          <Typography variant="caption" color="text.secondary">
            Checkpoint centres and line patterns show arrival risk. Thicker segments indicate higher risk, long dashes indicate Severe, mixed dashes indicate No Travel, and dotted segments indicate Unknown. Checkpoint rings, inner line colours and heat show the preview hour.
          </Typography>
          {referenceTime && <Typography variant="caption" color="text.secondary">Forecast starts {formatUtc(referenceTime)}</Typography>}
        </Stack>
      </Box>
    </Box>
  );
}


export function WeatherToolbar({ weatherType, setWeatherType, heatmapEnabled, setHeatmapEnabled }) {
  return (
    <Stack direction="row" useFlexGap spacing={1.5} sx={{ flexWrap: "wrap", alignItems: "center" }}>
      <TextField select id="weather-type" label="Weather Type" size="small" value={weatherType}
        onChange={(event) => setWeatherType(event.target.value)} sx={{ minWidth: 142 }}>
        {Object.entries(METRICS).map(([key, value]) => (
          <MenuItem key={key} value={key}>
            <Stack component="span" direction="row" spacing={1} sx={{ alignItems: "center" }}>
              <DashboardIcon name={key} fontSize="small" color="primary" /> <span>{value.label}</span>
            </Stack>
          </MenuItem>
        ))}
      </TextField>
      <FormControlLabel sx={{ m: 0 }} label={<Typography variant="body2">Heatmap</Typography>}
        control={<Switch checked={heatmapEnabled} onChange={(event) => setHeatmapEnabled(event.target.checked)} />} />
    </Stack>
  );
}

export default function ForecastTimeline({ metric, forecastHour, setForecastHour, heatmapEnabled, selectedTime, referenceTime, frame }) {
  const metricName = metric.label.toLowerCase();
  let note = "";
  if (frame.available === 0) {
    note = "No " + metricName + " data at this hour.";
  } else if (metric.neutralZero && !frame.hasPositive) {
    note = frame.available < frame.locationCount
      ? `No ${metricName} in the available readings. ${frame.available} of ${frame.locationCount} locations have ${metricName} data.`
      : `No ${metricName} is forecast at this hour.`;
  } else if (frame.available < frame.locationCount) {
    note = frame.available + " of " + frame.locationCount + " locations have " + metricName + " data.";
  } else if (metric.field === METRICS.wind.field && !frame.hasPositive) {
    note = "The corridor forecast shows calm winds at this hour.";
  } else if (frame.routes.every(({ maximum }) => weatherScore(maximum, metric) === 0)) {
    note = `Only low-intensity ${metricName} is forecast along the corridor at this hour.`;
  }

  return (
    <Box sx={{ p: { xs: 1.75, md: 2 }, bgcolor: "background.paper", borderTop: 1, borderColor: "divider", minWidth: 0 }}>
      <Stack direction="row" useFlexGap sx={{ flexWrap: "wrap", justifyContent: "space-between", gap: 0.5, alignItems: "baseline" }}>
        <Typography variant="h3">Forecast timeline</Typography>
        <Typography variant="body2" fontWeight={650} color="text.secondary" aria-live="polite">
          +{forecastHour} hr · {formatUtc(selectedTime)}
        </Typography>
      </Stack>
      <Box sx={{ mx: 1, mt: 0.5 }}>
        <Slider aria-label="Forecast hours from reference" min={0} max={48} step={1}
          size="small" value={forecastHour} onChange={(_, value) => setForecastHour(value)} marks={marks}
          valueLabelDisplay="auto" valueLabelFormat={(hour) => "+" + hour + "h"}
          getAriaValueText={(hour) => hour + " hours from the forecast reference"} />
      </Box>
      {note && <Typography component="p" variant="caption" color="text.secondary" role="status" sx={{ mb: 1 }}>{note}</Typography>}
      <Typography component="p" variant="caption" color="text.secondary" sx={{ mb: 1 }}>
        Forecast preview shows conditions at the selected hour. Route recommendations use each checkpoint’s estimated arrival time.
      </Typography>
      <Legend {...{ metric, heatmapEnabled, referenceTime }} hasArrows={frame.arrows.length > 0} />
    </Box>
  );
}
