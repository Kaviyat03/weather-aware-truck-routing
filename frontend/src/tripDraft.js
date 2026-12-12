
export const departureInputId = "trip-departure";

export const initialTripValues = {
  origin: "",
  destination: "",
  departureTime: "",
  loadWeight: "",
  interval: 25,
};

export function swapTripLocations(values) {
  return { ...values, origin: values.destination, destination: values.origin };
}

export function sampleDeparture(now = Date.now()) {
  const fiveMinutes = 5 * 60 * 1000;
  const twoHours = 2 * 60 * 60 * 1000;
  return new Date(Math.ceil((now + twoHours) / fiveMinutes) * fiveMinutes);
}
