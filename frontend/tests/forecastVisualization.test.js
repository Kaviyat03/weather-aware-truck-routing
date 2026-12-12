import assert from "node:assert/strict";
import { test } from "node:test";
import { formatRouteTradeoff, isHazardousRisk } from "../src/tripPresentation.js";
import { blendCorridor, createHeatKernel, heatAppearance, paintHeat } from "../src/forecastHeat.js";
import {
  buildForecastFrame, compareExposure, crossesRoundedRiskBoundary, forecastColor, forecastTimestamp, METRICS, MISSING_FORECAST_COLOR,
  NEUTRAL_FORECAST_COLOR, prepareRoutes, weatherScore,
} from "../src/forecastVisualization.js";

const coordinates = [
  { latitude: 0, longitude: 0 }, { latitude: 0, longitude: 1 },
  { latitude: 1, longitude: 1 }, { latitude: 1, longitude: 2 },
];

test("corridor blending follows road bends and weights measured values by travelled distance", () => {
  const path = [{ x: 0, y: 0, meters: 0 }, { x: 10, y: 0, meters: 200 }, { x: 10, y: 10, meters: 300 }];
  const bounds = { left: 4, top: 0, right: 16, bottom: 6 };
  assert.deepEqual(blendCorridor(path, 10, 40, 5, bounds), [
    { x: 5, y: 0, value: 20 }, { x: 10, y: 0, value: 30 }, { x: 10, y: 5, value: 35 },
  ]);
  assert.deepEqual(blendCorridor(path, 10, null, 5, bounds), []);
  assert.deepEqual(blendCorridor(path, 0, 0, 5, bounds), []);
  assert.equal(blendCorridor(path, 0, 30, 5, bounds)[0].value, 10);
});

test("heat footprints never stack overlapping readings and clear when samples disappear", () => {
  const image = { width: 25, height: 25, data: new Uint8ClampedArray(25 * 25 * 4) };
  const kernel = createHeatKernel(9);
  const peak = { x: 12, y: 12, value: 40 };
  paintHeat(image, [peak], METRICS.wind, kernel);
  const once = image.data.slice();
  paintHeat(image, [peak, peak, { ...peak, value: 4 }], METRICS.wind, kernel);
  assert.deepEqual(image.data, once);
  paintHeat(image, [{ ...peak, value: 0 }, { ...peak, value: null }], METRICS.wind, kernel);
  assert.ok(image.data.every((channel) => channel === 0));
});

test("low wind paints a visible halo beyond the roads and fades toward the edge", () => {
  const image = { width: 41, height: 41, data: new Uint8ClampedArray(41 * 41 * 4) };
  const sample = { x: 20, y: 20, value: 5 };
  paintHeat(image, [sample], METRICS.wind, createHeatKernel(18));
  const alpha = (x) => image.data[(20 * image.width + x) * 4 + 3];
  assert.ok(alpha(30) >= 25); // 20 CSS pixels from the sample at half-resolution.
  assert.ok(alpha(20) > alpha(30) && alpha(30) > alpha(37));
  assert.equal(alpha(38), 0);
});

test("heat hue follows the raw weather band independently of opacity", () => {
  const light = heatAppearance(5, METRICS.wind);
  const high = heatAppearance(40, METRICS.wind);
  assert.equal(light.color, METRICS.wind.heatColors[0]);
  assert.equal(high.color, METRICS.wind.heatColors[2]);
  assert.ok(high.alpha > light.alpha && high.alpha < 1);
  assert.equal(heatAppearance(1, METRICS.rain).color, METRICS.rain.heatColors[3]);
  assert.equal(heatAppearance(1.001, METRICS.rain).color, METRICS.rain.heatColors[4]);
  assert.equal(heatAppearance(3, METRICS.snow).color, METRICS.snow.heatColors[3]);
  assert.equal(heatAppearance(3.001, METRICS.snow).color, METRICS.snow.heatColors[4]);
});

test("checks whether displayed precision crosses a risk boundary", () => {
  const risk = { factors: { rain: { score: 1 }, snow: { score: 0 }, wind: { score: 0 } } };
  assert.equal(crossesRoundedRiskBoundary({ rain_inches_per_hour: 0.2499 }, risk), true);
  assert.equal(crossesRoundedRiskBoundary({ wind_speed_mph: 24.97 }, risk), true);
  assert.equal(crossesRoundedRiskBoundary({ rain_inches_per_hour: 0.241, wind_speed_mph: 24.94 }, risk), false);
  assert.equal(crossesRoundedRiskBoundary(null, risk), false);
});

test("route differences consistently describe the alternative relative to the winner", () => {
  const summary = formatRouteTradeoff({
    extra_seconds: -300, extra_miles: 0, high_miles_avoided: null, severe_miles_avoided: 25,
  });
  assert.match(summary, /5 min faster/);
  assert.match(summary, /Same distance/);
  assert.match(summary, /High miles unavailable/);
  assert.match(summary, /25 Severe mi more/);
});

test("only known High, Severe and No Travel checkpoints count as hazardous", () => {
  assert.deepEqual(["low", "moderate", "high", "severe", "no_travel", "unknown"].filter(isHazardousRisk),
    ["high", "severe", "no_travel"]);
});
const checkpoints = [coordinates[0], { latitude: 0.5, longitude: 1 }, coordinates[3]].map((point, index) => ({
  ...point, geometry_vertex_index: [0, 2, 3][index], forecast_location_index: index,
  distance_from_origin_miles: [0, 10, 15][index], risk: { score: [0, 4, 2][index] },
}));
const weather = {
  reference_time_utc: "2030-01-01T12:00:00Z",
  hourly_fields: [METRICS.wind.field, METRICS.rain.field, METRICS.snow.field],
  locations: checkpoints.map(({ latitude, longitude }, index) => ({
    latitude, longitude,
    hourly: [[[10, 0.1, 0], [35, 0.5, 0], [48, 1.1, 0]][index], [[30, 0.1, 0], [40, 0.3, 0], [null, null, null]][index]],
  })),
};

function shapes() {
  return prepareRoutes([{ id: "route-1", coordinates, checkpoints }], weather.locations, 10);
}

test("weather bands respect the wind and precipitation boundary rules", () => {
  assert.deepEqual([0, 25, 35, 45, 55].map((value) => weatherScore(value, METRICS.wind)), [0, 1, 2, 3, 4]);
  assert.deepEqual([0.1, 0.25, 0.5, 1, 1.01].map((value) => weatherScore(value, METRICS.rain)), [1, 2, 3, 3, 4]);
  assert.deepEqual([0.5, 1, 2, 3, 3.01].map((value) => weatherScore(value, METRICS.snow)), [1, 2, 3, 3, 4]);
  assert.equal(weatherScore(null, METRICS.wind), null);
});

test("route segments include the actual road vertices and preserve ETA risk", () => {
  const [shape] = shapes();
  assert.deepEqual(shape.segments.map(({ positions }) => positions), [
    [[0, 0], [0, 1], [0.5, 1]], [[0.5, 1], [1, 1], [1, 2]],
  ]);
  assert.deepEqual(shape.segments.map(({ etaScore }) => etaScore), [4, 4]);
  buildForecastFrame([shape], weather, METRICS.wind, 1);
  assert.deepEqual(shape.segments.map(({ etaScore }) => etaScore), [4, 4]);
});

test("switches factor risk and weights the final partial segment by its true length", () => {
  const [wind, rain] = [METRICS.wind, METRICS.rain].map((metric) => buildForecastFrame(shapes(), weather, metric, 0).routes[0]);
  assert.equal(wind.maximum, 48);
  assert.equal(wind.average, (10 * 22.5 + 5 * 41.5) / 15);
  assert.deepEqual(wind.riskMiles, [0, 0, 10, 5, 0]);
  assert.deepEqual(rain.riskMiles, [0, 0, 0, 10, 5]);
});

test("keeps zero snowfall distinct from a missing hour or sample", () => {
  const zero = buildForecastFrame(shapes(), weather, METRICS.snow, 0);
  const partial = buildForecastFrame(shapes(), weather, METRICS.snow, 1);
  const absent = buildForecastFrame(shapes(), weather, METRICS.snow, 48);
  assert.equal(zero.available, 3);
  assert.equal(zero.hasPositive, false);
  assert.equal(zero.points.length, 0);
  assert.equal(zero.routes[0].average, 0);
  assert.equal(partial.routes[0].coveredMiles, 10);
  assert.deepEqual(partial.routes[0].segments, [{ score: 0, zero: true }, { score: null, zero: false }]);
  assert.equal(absent.routes[0].average, null);
  assert.equal(absent.available, 0);
  assert.equal(forecastTimestamp(weather, 48), "2030-01-03T12:00:00.000Z");
});

test("all three heat layers have non-zero intensity and reflect changes at hours 0, 24 and 48", () => {
  const cached = { ...weather, locations: weather.locations.map((location) => {
    const hourly = Array(49).fill(null);
    hourly[0] = [20, 0.1, 0.5];
    hourly[24] = [45, 0.75, 2];
    hourly[48] = [null, 0, 0];
    return { ...location, hourly };
  }) };
  const metrics = Object.values(METRICS);
  for (const metric of metrics) {
    const [first, middle, last] = [0, 24, 48].map((hour) => buildForecastFrame(shapes(), cached, metric, hour));
    assert.equal(first.points.length, 3);
    assert.equal(middle.points.length, 3);
    const field = cached.hourly_fields.indexOf(metric.field);
    assert.equal(first.points[0][2], cached.locations[0].hourly[0][field]);
    assert.equal(middle.points[0][2], cached.locations[0].hourly[24][field]);
    assert.ok(heatAppearance(middle.points[0][2], metric).alpha > heatAppearance(first.points[0][2], metric).alpha);
    assert.equal(last.points.length, 0);
    assert.equal(last.available, metric.neutralZero ? 3 : 0);
  }
  assert.equal(new Set(metrics.map((metric) => JSON.stringify(metric.heatColors))).size, metrics.length);
});

test("wind arrows require actual direction values in the cached forecast", () => {
  const directed = { ...weather, hourly_fields: [...weather.hourly_fields, "wind_direction_degrees"],
    locations: weather.locations.map((location, index) => ({ ...location, hourly: [[...location.hourly[0], [0, null, 270][index]]] })) };
  assert.deepEqual(buildForecastFrame(shapes(), weather, METRICS.wind, 0).arrows, []);
  assert.deepEqual(buildForecastFrame(shapes(), directed, METRICS.wind, 0).arrows.map((arrow) => arrow.bearing), [180, 90]);
  assert.deepEqual(buildForecastFrame(shapes(), directed, METRICS.rain, 0).arrows, []);
});

test("switching weather types keeps every route and the original trip data", () => {
  const routes = [
    { id: "route-1", coordinates, checkpoints },
    { id: "route-2", coordinates, checkpoints: checkpoints.map((checkpoint, index) => ({
      ...checkpoint, forecast_location_index: index + 3,
    })) },
  ];
  const cached = { ...weather, locations: [...weather.locations, ...weather.locations] };
  const prepared = prepareRoutes(routes, cached.locations, 10);
  const original = structuredClone({ routes, cached, prepared });
  for (const metric of Object.values(METRICS)) {
    const frame = buildForecastFrame(prepared, cached, metric, 0);
    assert.equal(frame.locationCount, 6);
    assert.equal(frame.available, 6);
    assert.equal(frame.routes.length, 2);
    assert.deepEqual(frame.routes.map(({ checkpointCount }) => checkpointCount), [3, 3]);
  }
  assert.deepEqual({ routes, cached, prepared }, original);
});

test("forecast hours use the cached values and UTC timestamps, with measured zeros separate from unknown", () => {
  const hours = [0, 12, 24, 36, 48];
  const cached = { ...weather, locations: weather.locations.map((location) => ({
    ...location, hourly: Array.from({ length: 49 }, (_, hour) => [hour, 0, 0]),
  })) };
  for (const hour of hours) {
    const wind = buildForecastFrame(shapes(), cached, METRICS.wind, hour);
    assert.equal(wind.routes[0].average, hour);
    assert.equal(Date.parse(forecastTimestamp(cached, hour)) - Date.parse(cached.reference_time_utc), hour * 3600000);
  }
  for (const metric of [METRICS.rain, METRICS.snow]) {
    const { routes: [summary], points } = buildForecastFrame(shapes(), cached, metric, 48);
    assert.equal(summary.maximum, 0);
    assert.equal(summary.complete, true);
    assert.equal(points.length, 0);
    assert.equal(forecastColor(metric, 0, true), NEUTRAL_FORECAST_COLOR);
    assert.equal(forecastColor(metric, null, false), MISSING_FORECAST_COLOR);
    assert.notEqual(forecastColor(metric, 0, false), NEUTRAL_FORECAST_COLOR);
  }
});

test("a missing sample leaves its forecast segment unknown even next to an extreme reading", () => {
  const missing = { ...weather, locations: weather.locations.map((location, index) => ({
    ...location, hourly: [[[55, null, 15][index]]],
  })) };
  const [summary] = buildForecastFrame(shapes(), missing, METRICS.wind, 0).routes;
  assert.equal(summary.maximum, 55);
  assert.equal(summary.complete, false);
  assert.equal(summary.averageRisk, null);
  assert.deepEqual(summary.segments.map(({ score }) => score), [null, null]);
});

const comparisonRoutes = [900, 600, 400].map((durationSeconds, index) => ({ id: `route-${index}`, durationSeconds }));
const exposure = ([noTravel, severe, high, averageRisk], complete = true) =>
  ({ complete, riskMiles: [0, 0, high, severe, noTravel], averageRisk });

test("exposure ranks complete routes in the requested order", () => {
  const orderedPairs = [
    [[0, 7, 1, 2], [1, 0, 0, 0.1]],
    [[0, 0, 7, 2], [0, 1, 0, 0.1]],
    [[0, 0, 0, 2], [0, 0, 1, 0.1]],
    [[0, 0, 0, 0.1], [0, 0, 0, 0.2]],
  ];
  for (const [better, worse] of orderedPairs) {
    const frame = { routes: [exposure(better), exposure(worse), exposure([0, 0, 0, 0], false)] };
    const result = compareExposure(comparisonRoutes, frame);
    assert.deepEqual(result.leaders, [comparisonRoutes[0]]);
    assert.equal(result.eligibleCount, 2);
    assert.equal(result.equalExposure, false);
  }
  const incomplete = { routes: [exposure([0, 0, 0, 0]), exposure([0, 0, 0, 0], false), exposure([0, 0, 0, 0], false)] };
  assert.deepEqual(compareExposure(comparisonRoutes, incomplete).leaders, []);
});

test("equal weather exposure is reported even when duration breaks the tie", () => {
  const frame = { routes: comparisonRoutes.map(() => exposure([0, 0, 0, 0])) };
  assert.deepEqual(compareExposure(comparisonRoutes, frame), {
    eligibleCount: 3, equalExposure: true, leaders: [comparisonRoutes[2]], tiedOnExposure: [comparisonRoutes[2], comparisonRoutes[1], comparisonRoutes[0]], durationTiebreak: true,
  });
  const tiedDurations = comparisonRoutes.map((route) => ({ ...route, durationSeconds: 400 }));
  assert.deepEqual(compareExposure(tiedDurations, frame).leaders, tiedDurations);
  assert.equal(compareExposure(tiedDurations, frame).durationTiebreak, false);
});

test("a tie at the lowest weather exposure keeps both routes even when a third has higher exposure", () => {
  const frame = { routes: [exposure([0, 0, 0, 0]), exposure([0, 0, 0, 0]), exposure([0, 0, 3, 0.2])] };
  const comparison = compareExposure(comparisonRoutes, frame);
  assert.equal(comparison.equalExposure, false);
  assert.deepEqual(comparison.tiedOnExposure, [comparisonRoutes[1], comparisonRoutes[0]]);
  assert.equal(comparison.durationTiebreak, true);
});
