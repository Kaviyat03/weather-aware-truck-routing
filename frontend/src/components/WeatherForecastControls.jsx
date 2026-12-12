import { Box, FormControlLabel, MenuItem, Slider, Stack, Switch, TextField, Typography } from "@mui/material";
import { METRICS, MISSING_FORECAST_COLOR, NEUTRAL_FORECAST_COLOR, heatGradient, riskLevel, severityBands } from "../forecastVisualization";
import { RISK_STYLE, formatUtc } from "../tripPresentation";
import DashboardIcon from "./DashboardIcon";

const marks = [0, 12, 24, 36, 48].map((value) => ({ value, label: `${value}h` }));

function LegendItem({ color, hollow, children }) {
  return (
    <Stack component="span" direction="row" spacing={1} sx={{ alignItems: "center" }}>
      <Box component="span" aria-hidden="true" sx={{ width: 10, height: 10, borderRadius: "50%", flexShrink: 0,
        bgcolor: hollow ? "transparent" : color, border: hollow ? `2px dashed ${color}` : "1px solid #475569" }} />
      <Typography component="span" variant="caption">{children}</Typography>
    </Stack>
  );
}

function Legend({ metric, heatmapEnabled, referenceTime, hasArrows }) {
  const gradient = Object.entries(heatGradient(metric)).sort(([first], [second]) => Number(first) - Number(second))
    .map(([stop, color]) => `${color} ${Number(stop) * 100}%`).join(", ");
  return (
    <Box component="details" className="forecast-legend">
      <Typography component="summary" variant="body2" fontWeight={700}
        sx={{ cursor: "pointer", px: 1, py: 0.75, border: 1, borderColor: "divider", borderRadius: 1 }}>{metric.label} intensity legend</Typography>
      <Box sx={{ pt: 1.5 }}>
        <Stack spacing={1}>
          <Typography variant="subtitle2">{metric.label} at the preview hour ({metric.unit})</Typography>
          <Stack direction="row" useFlexGap spacing={1} sx={{ flexWrap: "wrap" }}>
            {severityBands(metric).map((band, index) => (
              <LegendItem key={band} color={metric.colors[index]}>{RISK_STYLE[riskLevel(index)].label} {band}</LegendItem>
            ))}
            {metric.neutralZero && <LegendItem color={NEUTRAL_FORECAST_COLOR}>Measured zero</LegendItem>}
            <LegendItem color={MISSING_FORECAST_COLOR} hollow>Unknown</LegendItem>
          </Stack>
          {heatmapEnabled && <Box>
            <Box aria-hidden="true" sx={{ height: 5, borderRadius: 2, background: `linear-gradient(90deg, ${gradient})` }} />
            <Stack direction="row" sx={{ justifyContent: "space-between", mt: 0.5 }}>
              <Typography variant="caption" color="text.secondary">{metric.label} heat intensity</Typography>
              <Typography variant="caption" color="text.secondary">{metric.limit}+ {metric.unit}</Typography>
            </Stack>
          </Box>}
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
  } else if (frame.available < frame.locationCount) {
    note = frame.available + " of " + frame.locationCount + " locations have " + metricName + " data.";
  } else if (metric.neutralZero && !frame.hasPositive) {
    note = "No " + metricName + " is forecast at this hour.";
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
      {note && <Typography variant="caption" color="text.secondary" role="status" display="block" sx={{ mb: 1 }}>{note}</Typography>}
      <Legend {...{ metric, heatmapEnabled, referenceTime }} hasArrows={frame.arrows.length > 0} />
    </Box>
  );
}
