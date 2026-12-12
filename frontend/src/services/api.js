const API_URL = import.meta.env.VITE_API_URL?.replace(/\/+$/, "");

const unavailable = "Route planning is unavailable right now. Please try again in a few minutes.";
const tripInputErrors = new Set(["invalid_trip", "invalid_location", "ambiguous_location", "same_location"]);

export async function checkBackend(signal) {
  if (!API_URL) return false;
  try {
    const response = await fetch(`${API_URL}/health/`, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(5000)]),
      headers: { Accept: "application/json" },
    });
    return response.ok && (await response.json()).status === "success";
  } catch {
    return false;
  }
}

export class RouteRequestError extends Error {
  constructor(message, fields = {}, code) {
    super(message);
    this.fields = fields;
    this.code = code;
  }
}

export async function findRoutes(trip) {
  if (!API_URL) {
    throw new RouteRequestError(unavailable);
  }

  let response;
  try {
    response = await fetch(`${API_URL}/routes/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(trip),
    });
  } catch {
    throw new RouteRequestError("Couldn’t connect to route planning. Check your connection and try again.");
  }

  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const code = data?.code;
    if (tripInputErrors.has(code)) throw new RouteRequestError(data.message || "Review the trip details and try again.", data.fields, code);
    if (code === "no_routes") throw new RouteRequestError("No truck routes were found. Try a nearby city or an address on a truck-accessible road.", {}, code);
    if (response.status === 504 || code === "provider_timeout") throw new RouteRequestError("The route search took too long. Try Find Routes again.");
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
