export const RISK_STYLE = {
  low: { label: "Low", color: "#166534", background: "#DCFCE7", markerColor: "#16A34A" },
  moderate: { label: "Moderate", color: "#854D0E", background: "#FEF3C7", markerColor: "#EAB308" },
  high: { label: "High", color: "#9A3412", background: "#FFEDD5", markerColor: "#F97316" },
  severe: { label: "Severe", color: "#B91C1C", background: "#FEE2E2", markerColor: "#DC2626" },
  no_travel: { label: "No Travel", color: "#7F1D1D", background: "#FECACA" },
  unknown: { label: "Unknown", color: "#475569", background: "#E2E8F0", markerColor: "#64748B" },
};

export const ROUTE_COLORS = ["#2563EB", "#0D9488", "#7C3AED"];
const HAZARDOUS_LEVELS = new Set(["high", "severe", "no_travel"]);
export const isHazardousRisk = (level) => HAZARDOUS_LEVELS.has(level);
export const checkpointCoverage = (route) =>
  `${route.checkpoints.filter(({ risk }) => risk.complete).length}/${route.checkpoints.length} checkpoints`;

export function checkpointPage(checkpoints, level, page, pageSize) {
  const matching = checkpoints
    .map((checkpoint, index) => ({ checkpoint, index }))
    .filter(({ checkpoint }) => level === "all" || checkpoint.risk.level === level);
  const lastPage = Math.max(0, Math.ceil(matching.length / pageSize) - 1);
  const activePage = Math.min(page, lastPage);
  return { total: matching.length, page: activePage, rows: matching.slice(activePage * pageSize, (activePage + 1) * pageSize) };
}
export const miles = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const measurement = new Intl.NumberFormat(undefined, { maximumFractionDigits: 3 });
const utcDate = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });

export function formatUtc(timestamp) {
  return timestamp ? `${utcDate.format(new Date(timestamp))} UTC` : "Unavailable";
}

export function formatWeather(value, unit) {
  return Number.isFinite(value) ? `${measurement.format(value)} ${unit}` : "Unavailable";
}

export function formatDuration(seconds) {
  if (seconds < 60) return `${seconds} sec`;
  const totalMinutes = Math.floor(seconds / 60);
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return hours ? `${hours} hr ${minutes} min` : `${minutes} min`;
}

function difference(value, format, higher, lower, equal) {
  if (value === 0) return equal;
  return `${format(Math.abs(value))} ${value > 0 ? higher : lower}`;
}

function formatMilesDifference(value) {
  return value < 0.1 ? "Less than 0.1" : miles.format(value);
}

export function formatTripDelta(seconds, distance) {
  const signed = (value, format) => `${value > 0 ? "+" : "−"}${format(Math.abs(value))}`;
  const time = seconds === 0 ? null : signed(seconds, formatDuration);
  const length = Math.abs(distance) < 0.05 ? null : signed(distance, (value) => `${miles.format(value)} mi`);
  return [time, length].filter(Boolean).join(", ") || "Same time and distance";
}

export function formatHazardTradeoff({ high_miles_avoided: high, severe_miles_avoided: severe }, fromWinner = false) {
  return [["High", high], ["Severe", severe]].map(([label, value]) => value === null
    ? `${label} miles unavailable`
    : difference(fromWinner ? -value : value, (amount) => `${formatMilesDifference(amount)} ${label} mi`, "more", "fewer", `Same ${label} miles`))
    .join(" · ");
}

export function formatRouteTradeoff(comparison) {
  const time = difference(comparison.extra_seconds, formatDuration, "slower", "faster", "Same travel time");
  const length = difference(comparison.extra_miles, (value) => `${formatMilesDifference(value)} mi`, "longer", "shorter", "Same distance");
  return [time, length, formatHazardTradeoff(comparison)].join(" · ");
}
