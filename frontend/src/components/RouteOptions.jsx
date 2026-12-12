
import { Card, CardActionArea, Chip, Stack, Typography } from "@mui/material";
import { RISK_STYLE, ROUTE_COLORS, checkpointCoverage, formatDuration, formatUtc, miles } from "../tripPresentation";

export function RiskChip({ level }) {
  const risk = RISK_STYLE[level];
  return <Chip size="small" label={risk.label} aria-label={risk.label + " risk"}
    sx={{ color: risk.color, bgcolor: risk.background, fontWeight: 750 }} />;
}

function RouteFlags({ recommended, fastest }) {
  return (
    <>
      {recommended && <Chip color="primary" size="small" label="Recommended" />}
      {fastest && <Chip size="small" variant="outlined" label="Fastest" />}
    </>
  );
}

export default function RouteOptions({ result, selectedId, onSelect }) {
  const { routes, recommendation } = result;
  return (
    <section className="route-options-area" aria-labelledby="route-options-title">
      <Stack spacing={1.25}>
        <Typography id="route-options-title" variant="h2">Route options</Typography>
        <Typography variant="body2" color="text.secondary">
          {routes.length} {routes.length === 1 ? "route" : "routes"} available. Select one to inspect it on the map.
        </Typography>
        {routes.map((route, index) => {
          const selected = route.id === selectedId;
          return (
            <Card key={route.id} variant="outlined" sx={{
              borderColor: selected ? "primary.main" : "divider", borderLeft: "4px solid",
              borderLeftColor: ROUTE_COLORS[index % ROUTE_COLORS.length], bgcolor: selected ? "#F5F9FF" : "background.paper",
            }}>
              <CardActionArea aria-pressed={selected} aria-label={`Highlight ${route.name} on the map`}
                onClick={() => onSelect(route.id)} sx={{ p: 1.5, textAlign: "start" }}>
                <Stack spacing={1}>
                  <Stack direction="row" useFlexGap sx={{ alignItems: "center", justifyContent: "space-between", gap: 0.75 }}>
                    <Typography variant="h3">{route.name}</Typography>
                    <RiskChip level={route.risk_summary.level} />
                  </Stack>
                  <Stack direction="row" useFlexGap sx={{ flexWrap: "wrap", gap: 0.5, "&:empty": { display: "none" } }}>
                    <RouteFlags recommended={route.id === recommendation.route_id}
                      fastest={recommendation.fastest_route_ids?.includes(route.id)} />
                  </Stack>
                  <Typography variant="body2" fontWeight={750} className="analytics-number">
                    {formatDuration(route.durationSeconds)} · {miles.format(route.distanceMiles)} mi
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    Arrives {formatUtc(route.arrivalTime)}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">Weather coverage {checkpointCoverage(route)}</Typography>
                </Stack>
              </CardActionArea>
            </Card>
          );
        })}
      </Stack>
    </section>
  );
}
