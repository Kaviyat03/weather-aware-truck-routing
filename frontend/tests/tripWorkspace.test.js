
import assert from "node:assert/strict";
import { test } from "node:test";
import { initialTripValues, sampleDeparture, swapTripLocations } from "../src/tripDraft.js";
import { checkpointCoverage, checkpointPage, formatHazardTradeoff } from "../src/tripPresentation.js";

const checkpoints = ["low", "severe", "high", "unknown", "severe", "no_travel"].map((level, index) => ({
  checkpoint_id: "point-" + index,
  risk: { level, complete: level !== "unknown" },
}));

test("checkpoint filters retain original indices for opening the correct map popup", () => {
  const firstPage = checkpointPage(checkpoints, "severe", 0, 1);
  assert.equal(firstPage.total, 2);
  assert.equal(firstPage.rows[0].index, 1);
  const secondPage = checkpointPage(checkpoints, "severe", 1, 1);
  assert.equal(secondPage.rows[0].index, 4);
  assert.strictEqual(secondPage.rows[0].checkpoint, checkpoints[4]);
});

test("checkpoint pagination clamps to the last available page and supports no matches", () => {
  assert.deepEqual(checkpointPage(checkpoints, "all", 9, 4), {
    total: 6, page: 1, rows: [
      { checkpoint: checkpoints[4], index: 4 },
      { checkpoint: checkpoints[5], index: 5 },
    ],
  });
  assert.deepEqual(checkpointPage(checkpoints, "moderate", 3, 10), { total: 0, page: 0, rows: [] });
});

test("checkpoint coverage counts only points with complete arrival weather", () => {
  assert.equal(checkpointCoverage({ checkpoints }), "5/6 checkpoints");
});

test("swapping the trip locations keeps the rest of the draft intact", () => {
  const draft = Object.freeze({ ...initialTripValues, origin: "Dallas", departureTime: "2026-12-13T08:00", interval: 50, loadWeight: "45000" });
  assert.deepEqual(swapTripLocations(draft), { ...draft, origin: "", destination: "Dallas" });
  assert.equal(initialTripValues.interval, 25);
});

test("verdict expresses risk mileage from the recommended route's perspective", () => {
  const comparison = { high_miles_avoided: 12, severe_miles_avoided: -4 };
  assert.match(formatHazardTradeoff(comparison, true), /12 High mi fewer · 4 Severe mi more/);
  assert.match(formatHazardTradeoff({ ...comparison, severe_miles_avoided: null }, true), /Severe miles unavailable/);
});

test("sample departure adds two hours and rounds forward to a five-minute boundary", () => {
  const now = Date.parse("2026-12-12T21:59:01Z");
  assert.equal(sampleDeparture(now).toISOString(), "2026-12-13T00:00:00.000Z");
  assert.equal(sampleDeparture(Date.parse("2026-12-12T21:55:01Z")).toISOString(), "2026-12-13T00:00:00.000Z");
  assert.equal(sampleDeparture(Date.parse("2026-12-12T20:35:00Z")).toISOString(), "2026-12-12T22:35:00.000Z");
});
