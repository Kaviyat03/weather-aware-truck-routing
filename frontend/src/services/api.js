const API_URL = import.meta.env.VITE_API_URL?.replace(/\/+$/, "");

const unavailable = "Route planning is unavailable right now. Please try again in a few minutes.";
const timeoutMessage = "The route search took too long. Try Find Routes again.";
const routeTimeoutMs = 60_000;
const tripInputErrors = new Set(["invalid_trip", "invalid_location", "ambiguous_location", "same_location"]);

export class RouteRequestError extends Error {
  constructor(message, fields = {}, code) {
    super(message);
    this.fields = fields;
    this.code = code;
  }
}

export async function findRoutes(trip, signal) {
  if (!API_URL) {
    throw new RouteRequestError(unavailable);
  }

  const deadline = AbortSignal.timeout(routeTimeoutMs);
  const requestSignal = signal ? AbortSignal.any([signal, deadline]) : deadline;
  let response, data;
  try {
    response = await fetch(`${API_URL}/routes/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(trip),
      signal: requestSignal,
    });
    data = await response.json().catch(() => null);
    requestSignal.throwIfAborted();
  } catch {
    signal?.throwIfAborted();
    if (deadline.aborted) throw new RouteRequestError(timeoutMessage, {}, "provider_timeout");
    throw new RouteRequestError("Couldn’t connect to route planning. Check your connection and try again.");
  }

  if (!response.ok) {
    const code = data?.code;
    if (tripInputErrors.has(code)) throw new RouteRequestError(data.message || "Review the trip details and try again.", data.fields, code);
    if (code === "no_routes") throw new RouteRequestError("No truck routes were found. Try a nearby city or an address on a truck-accessible road.", {}, code);
    if (response.status === 504 || code === "provider_timeout") throw new RouteRequestError(timeoutMessage, {}, "provider_timeout");
    if (response.status === 429 || code === "provider_quota") throw new RouteRequestError("Route planning is busy. Wait a moment before trying again.");
    throw new RouteRequestError(unavailable);
  }
  if (Array.isArray(data?.routes) && data.routes.length === 0) {
    throw new RouteRequestError("No truck routes were found for this trip. Try a different origin or destination.", {}, "no_routes");
  }
  if (!Array.isArray(data?.routes) || !data.recommendation || !Array.isArray(data.weather?.locations)) {
    throw new RouteRequestError(unavailable);
  }
  return data;
}
