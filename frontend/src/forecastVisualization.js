export const METRICS = {
  wind: { label: "Wind", field: "wind_speed_mph", unit: "mph", bands: [25, 35, 45], limit: 55, inclusive: true,
    colors: ["#7DD3FC", "#16A34A", "#EAB308", "#F97316", "#DC2626"],
    heatColors: ["#147BAA", "#13854A", "#A66D00", "#C2410C", "#B91C1C"] },
  rain: { label: "Rainfall", field: "rain_inches_per_hour", unit: "in/hr", bands: [0.1, 0.25, 0.5], limit: 1, inclusive: false,
    colors: ["#7DD3FC", "#2563EB", "#1E3A8A", "#7E22CE", "#7F1D1D"],
    heatColors: ["#216DAD", "#1D4ED8", "#1E3A8A", "#7E22CE", "#7F1D1D"], neutralZero: true },
  snow: { label: "Snowfall", field: "snowfall_inches_per_hour", unit: "in/hr", bands: [0.5, 1, 2], limit: 3, inclusive: false,
    colors: ["#C4B5FD", "#8B5CF6", "#5B21B6", "#BE185D", "#7F1D1D"],
    heatColors: ["#7453B0", "#6D28D9", "#5B21B6", "#A81955", "#7F1D1D"], neutralZero: true },
};

const LEVELS = ["low", "moderate", "high", "severe", "no_travel"];
const HOUR_MS = 3600000;
const MILE_TOLERANCE = 1e-6;
export const NEUTRAL_FORECAST_COLOR = "#CBD5E1";
export const MISSING_FORECAST_COLOR = "#64748B";

export function forecastColor(metric, score, zero) {
  if (score === null) return MISSING_FORECAST_COLOR;
  return zero && metric.neutralZero ? NEUTRAL_FORECAST_COLOR : metric.colors[score];
}

export function forecastTimestamp(weather, hour) {
  return weather ? new Date(Date.parse(weather.reference_time_utc) + hour * HOUR_MS).toISOString() : null;
}

export function riskLevel(score) {
  return LEVELS[score] ?? "unknown";
}

export function weatherScore(value, metric) {
  if (!Number.isFinite(value) || value < 0) return null;
  if (metric.inclusive ? value >= metric.limit : value > metric.limit) return 4;
  return metric.bands.filter((threshold) => value >= threshold).length;
}

export function crossesRoundedRiskBoundary(weather, risk) {
  return Object.entries(METRICS).some(([key, metric]) => {
    const reading = weather?.[metric.field];
    const score = risk.factors?.[key]?.score;
    return Number.isFinite(reading) && Number.isInteger(score)
      && weatherScore(Number(reading.toFixed(key === "wind" ? 1 : 3)), metric) !== score;
  });
}

export function severityBands(metric) {
  const [moderate, high, severe] = metric.bands;
  return [
    `${metric.neutralZero ? ">0–" : ""}<${moderate}`,
    `${moderate}–<${high}`,
    `${high}–<${severe}`,
    `${severe}–${metric.inclusive ? "<" : ""}${metric.limit}`,
    `${metric.inclusive ? "≥" : ">"}${metric.limit}`,
  ];
}

function routePoint({ latitude, longitude }) {
  return [latitude, longitude];
}

function coordinateKey({ latitude, longitude }) {
  return `${latitude.toFixed(5)},${longitude.toFixed(5)}`;
}

function roadSection(positions, previousIndex, nextIndex, previous, next) {
  if (!Number.isInteger(previousIndex) || !Number.isInteger(nextIndex)
      || previousIndex < 0 || nextIndex < previousIndex || nextIndex >= positions.length) return null;

  const startVertex = positions[previousIndex];
  const startsOnVertex = startVertex[0] === previous[0] && startVertex[1] === previous[1];
  return [previous, ...positions.slice(previousIndex + Number(startsOnVertex), nextIndex), next];
}

function segmentScore(previous, next, inRange) {
  if (previous === 4 || next === 4) return 4;
  if (!inRange || previous == null || next == null) return null;
  return Math.max(previous, next);
}

export function prepareRoutes(routes, locations, interval) {
  const fallbackLocations = new Map(locations.map((location, index) => [coordinateKey(location), index]));

  return routes.map((route) => {
    const positions = route.coordinates.map(routePoint);
    const checkpoints = route.checkpoints.map((checkpoint) => ({
      checkpoint,
      position: routePoint(checkpoint),
      locationIndex: checkpoint.forecast_location_index ?? fallbackLocations.get(coordinateKey(checkpoint)),
    }));
    const segments = [];
    for (let index = 1; index < checkpoints.length; index += 1) {
      const previous = checkpoints[index - 1];
      const next = checkpoints[index];
      const miles = next.checkpoint.distance_from_origin_miles - previous.checkpoint.distance_from_origin_miles;
      const inRange = !Number.isFinite(interval) || miles <= interval + MILE_TOLERANCE;
      segments.push({
        miles,
        inRange,
        etaScore: segmentScore(previous.checkpoint.risk.score, next.checkpoint.risk.score, inRange),
        positions: roadSection(positions, previous.checkpoint.geometry_vertex_index, next.checkpoint.geometry_vertex_index,
          previous.position, next.position),
      });
    }
    return { route, positions, checkpoints, segments };
  });
}

function summarizeRoute(shape, readings) {
  const samples = shape.checkpoints.map(({ locationIndex }) => readings[locationIndex] ?? { value: null, score: null });
  let available = 0;
  let maximum = null;
  for (const { value } of samples) {
    if (value !== null) {
      available += 1;
      maximum = maximum === null ? value : Math.max(maximum, value);
    }
  }

  const riskMiles = [0, 0, 0, 0, 0];
  let coveredMiles = 0;
  let totalMiles = 0;
  let weighted = 0;
  let weightedRisk = 0;
  const segments = shape.segments.map(({ miles, inRange }, index) => {
    const previous = samples[index];
    const next = samples[index + 1];
    const covered = inRange && previous.score !== null && next.score !== null;
    const score = covered ? Math.max(previous.score, next.score) : null;
    totalMiles += miles;
    if (score !== null) riskMiles[score] += miles;
    // The mean of the endpoints estimates the average over a covered interval.
    if (covered) {
      coveredMiles += miles;
      weighted += miles * (previous.value + next.value) / 2;
      weightedRisk += miles * score;
    }
    return { score, zero: inRange && previous.value === 0 && next.value === 0 };
  });

  return {
    samples, segments, maximum, available, checkpointCount: samples.length, coveredMiles, totalMiles, riskMiles,
    average: coveredMiles > 0 ? weighted / coveredMiles : null,
    averageRisk: coveredMiles > 0 ? weightedRisk / coveredMiles : null,
    complete: samples.length >= 2 && available === samples.length && totalMiles > 0 && Math.abs(coveredMiles - totalMiles) <= MILE_TOLERANCE,
  };
}

export function buildForecastFrame(shapes, weather, metric, hour) {
  const readings = [];
  const points = [];
  const arrows = [];
  let available = 0;
  let hasPositive = false;
  if (weather) {
    const field = weather.hourly_fields.indexOf(metric.field);
    const directionField = metric.field === METRICS.wind.field
      ? weather.hourly_fields.findIndex((name) => name === "wind_direction_degrees" || name === "wind_direction_10m")
      : -1;

    for (const location of weather.locations) {
      const hourly = location.hourly[hour];
      const value = hourly?.[field];
      const score = weatherScore(value, metric);
      const direction = hourly?.[directionField];
      readings.push({ value: score === null ? null : value, score });
      if (score === null) continue;

      available += 1;
      if (value > 0) {
        hasPositive = true;
        points.push([location.latitude, location.longitude, value]);
        if (Number.isFinite(direction) && direction >= 0 && direction <= 360) {
          // Meteorological bearings report where wind comes from.
          arrows.push({ position: routePoint(location), bearing: (direction + 180) % 360 });
        }
      }
    }
  }

  return {
    points, arrows, available, hasPositive, locationCount: weather?.locations.length ?? 0,
    routes: shapes.map((shape) => summarizeRoute(shape, readings)),
  };
}

function compareValues(first, second) {
  for (let index = 0; index < first.length; index += 1) {
    const difference = first[index] - second[index];
    if (difference !== 0) return difference;
  }
  return 0;
}

export function compareExposure(routes, forecast) {
  const eligible = [];
  for (const [index, route] of routes.entries()) {
    const stats = forecast.routes[index];
    if (stats.complete) {
      const exposure = [stats.riskMiles[4], stats.riskMiles[3], stats.riskMiles[2], stats.averageRisk]
        .map((value) => Number(value.toFixed(6)));
      eligible.push({ route, exposure, rank: [...exposure, route.durationSeconds] });
    }
  }
  eligible.sort((first, second) => compareValues(first.rank, second.rank));
  const first = eligible[0];
  const equalExposure = eligible.length > 1 && eligible.every(({ exposure }) => compareValues(exposure, first.exposure) === 0);
  const topExposure = first ? eligible.filter(({ exposure }) => compareValues(exposure, first.exposure) === 0) : [];
  const leaders = eligible.length > 1 ? topExposure.filter(({ rank }) => compareValues(rank, first.rank) === 0).map(({ route }) => route) : [];
  return { eligibleCount: eligible.length, equalExposure, leaders, tiedOnExposure: topExposure.length > 1 ? topExposure.map(({ route }) => route) : [],
    durationTiebreak: leaders.length > 0 && leaders.length < topExposure.length };
}
