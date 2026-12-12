
import { useState } from "react";
import {
  Box, Button, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead,
  TablePagination, TableRow, TextField, Typography,
} from "@mui/material";
import { RISK_STYLE, checkpointPage, formatUtc, formatWeather, isHazardousRisk, miles } from "../tripPresentation";
import { crossesRoundedRiskBoundary } from "../forecastVisualization";
import { RiskChip } from "./RouteOptions";

const PAGE_SIZE = 10;

const checkpointColumns = [
  "Checkpoint", "Distance (mi)", "Estimated arrival (UTC)", "Wind (mph)",
  "Rainfall (in/hr)", "Snowfall (in/hr)", "Temperature (°F)", "Overall arrival risk",
];

function CheckpointRow({ route, checkpoint, index, onInspect }) {
  const { risk, weather } = checkpoint;
  const hazard = isHazardousRisk(risk.level);
  const inspect = () => onInspect(route.id, index, true);
  return (
    <TableRow hover onClick={inspect} sx={{
      cursor: "pointer", bgcolor: hazard ? RISK_STYLE[risk.level].background : "background.paper",
    }}>
      <TableCell component="th" scope="row">
        <Button size="small" onClick={(event) => { event.stopPropagation(); inspect(); }}
          aria-label={"Show checkpoint " + (index + 1) + " for " + route.name + " on the map"}
          sx={{ minWidth: 40, minHeight: 40 }}>
          {index + 1}
        </Button>
      </TableCell>
      <TableCell>{miles.format(checkpoint.distance_from_origin_miles)}</TableCell>
      <TableCell sx={{ whiteSpace: "nowrap" }}><time dateTime={checkpoint.estimated_arrival_time_utc}>{formatUtc(checkpoint.estimated_arrival_time_utc)}</time></TableCell>
      <TableCell>{formatWeather(weather?.wind_speed_mph, "mph")}</TableCell>
      <TableCell>{formatWeather(weather?.rain_inches_per_hour, "in/hr")}</TableCell>
      <TableCell>{formatWeather(weather?.snowfall_inches_per_hour, "in/hr")}</TableCell>
      <TableCell>{formatWeather(weather?.temperature_f, "°F")}</TableCell>
      <TableCell sx={{ minWidth: 215 }}>
        <RiskChip level={risk.level} />
        {risk.base_level && risk.base_level !== risk.level && (
          <Typography variant="caption" display="block" sx={{ mt: 0.5 }}>Base weather risk · {RISK_STYLE[risk.base_level].label}</Typography>
        )}
        <Typography variant="body2" sx={{ mt: 0.5 }}>{risk.explanation}</Typography>
        {crossesRoundedRiskBoundary(weather, risk) && (
          <Typography variant="caption" color="text.secondary">Risk uses the unrounded forecast reading.</Typography>
        )}
      </TableCell>
    </TableRow>
  );
}

export default function CheckpointAnalysis({ routes, selectedId, onSelect, onInspect }) {
  const [open, setOpen] = useState(false);
  const [riskFilter, setRiskFilter] = useState("all");
  const [pagination, setPagination] = useState(null);
  const route = routes.find(({ id }) => id === selectedId) || routes[0];
  const rawPage = pagination?.route === route ? pagination.page : 0;
  const { rows, total, page } = open ? checkpointPage(route.checkpoints, riskFilter, rawPage, PAGE_SIZE) : {};

  return (
    <Paper component="details" variant="outlined" className="checkpoint-analysis" onToggle={(event) => setOpen(event.currentTarget.open)}
      sx={{ p: { xs: 1.5, md: 2 }, minWidth: 0 }}>
      <Box component="summary" sx={{ p: 0.5 }}>
        <Typography component="h2" variant="h2" sx={{ display: "inline" }}>Checkpoint analysis</Typography>
        <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>{route.checkpoints.length} checkpoints on {route.name}</Typography>
      </Box>
      {open && (
        <Stack spacing={1.5} sx={{ pt: 1.25, minWidth: 0 }}>
          <Typography variant="body2" color="text.secondary">
            Weather and risk reflect the truck’s estimated arrival at each checkpoint. Select a checkpoint to inspect it on the map.
          </Typography>
          <Typography variant="caption" color="text.secondary" sx={{ display: { xs: "block", lg: "none" } }}>
            Scroll the table horizontally for more measurements.
          </Typography>
          <Stack direction="row" useFlexGap sx={{ flexWrap: "wrap", gap: 1 }}>
            <TextField select label="Route" id="checkpoint-route" size="small" value={route.id}
              onChange={(event) => { setPagination(null); onSelect(event.target.value); }} sx={{ minWidth: 128 }}>
              {routes.map((option) => <MenuItem key={option.id} value={option.id}>{option.name}</MenuItem>)}
            </TextField>
            <TextField select label="Risk level" id="checkpoint-risk" size="small" value={riskFilter}
              onChange={(event) => { setPagination(null); setRiskFilter(event.target.value); }} sx={{ minWidth: 145 }}>
              <MenuItem value="all">All risk levels</MenuItem>
              {Object.entries(RISK_STYLE).map(([level, { label }]) => <MenuItem key={level} value={level}>{label}</MenuItem>)}
            </TextField>
          </Stack>
          <Typography variant="body2" color="text.secondary" role="status">{total} of {route.checkpoints.length} checkpoints</Typography>
          {total > 0 ? (
            <TableContainer tabIndex={0} role="region" aria-label={route.name + " checkpoint table"} sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
              <Table size="small" aria-label={route.name + " checkpoint weather at arrival"} sx={{ minWidth: 905 }}>
                <TableHead>
                  <TableRow sx={{ bgcolor: "background.default" }}>
                    {checkpointColumns.map((column) => <TableCell key={column} scope="col" sx={{ fontWeight: 700 }}>{column}</TableCell>)}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {rows.map(({ index, checkpoint }) => (
                    <CheckpointRow key={checkpoint.checkpoint_id} {...{ route, checkpoint, index, onInspect }} />
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          ) : <Typography variant="body2">No checkpoints match this risk level.</Typography>}
          {total > PAGE_SIZE && (
            <TablePagination component="div" count={total} page={page} rowsPerPage={PAGE_SIZE} rowsPerPageOptions={[]}
              onPageChange={(_, nextPage) => setPagination({ route, page: nextPage })}
              sx={{ "& .MuiTablePagination-toolbar": { px: 0 }, "& .MuiTablePagination-actions": { ml: 1 } }} />
          )}
        </Stack>
      )}
    </Paper>
  );
}
