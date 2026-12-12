# WeatherRoute developer guide

## Where to start

| File | Responsibility |
| --- | --- |
| `frontend/src/App.jsx` | Holds the last successful trip, current forecast hour and weather type, map selection, and request state |
| `frontend/src/components/TripForm.jsx` | Validates inputs and turns the browser-local date and time into an ISO UTC timestamp |
| `frontend/src/services/api.js` | Calls the API and turns field and provider errors into UI messages |
| `frontend/src/forecastVisualization.js` | Prepares route geometry for display and derives selected-hour readings, exposure miles and comparisons |
| `frontend/src/components/WeatherMap.jsx` | Contains Leaflet routes, checkpoint and endpoint markers, heat layer and popup |
| `frontend/src/components/WeatherForecastControls.jsx` | Owns the presentation of the weather selector, slider, legend and heatmap switch |
| `frontend/src/components/RouteSummaries.jsx` | Shows the ETA recommendation, risk distribution, selected-hour comparisons and checkpoint table |
| `frontend/src/components/RecommendationPanel.jsx` | Shows the primary ETA recommendation, fastest-alternative tradeoff or no-advisable-route warning |
| `backend/config/settings.py` | Reads provider keys and host, CORS, and production settings from the environment |
| `backend/routing/serializers.py` and `views.py` | Validate the trip and coordinate provider calls, analysis and the response |
| `backend/routing/tomtom.py` and `geocoding.py` | Resolve place names, check ambiguous candidates, request real truck routes, decode geometry and normalize timing |
| `backend/routing/checkpoints.py` | Interpolates checkpoint positions and ETAs over the provider’s polyline |
| `backend/routing/weather.py` | Deduplicates locations, fetches and converts hourly forecasts, matches ETAs and supplies the slider cache |
| `backend/routing/risk.py` and `recommendation.py` | Apply the assessment rules and rank eligible routes |
| `backend/routing/performance.py` | Measures route stages and provider calls when local timing is enabled |

## Trace one request

1. `TripForm` sends two places, the UTC departure, positive cargo pounds, and a checkpoint interval. The serializer checks those inputs, including the provider forecast window.
2. `TomTomClient.plan_trip` geocodes both endpoints. It rejects ambiguous matches and trips whose resolved endpoints coincide. It requests a standard commercial truck profile with up to two alternatives and decodes the returned polylines. The route cache can reuse that result when the timed trip is identical.
3. `generate_checkpoints` walks the road’s vertices, finds each target mileage and interpolates between neighbouring vertices along a great circle. It uses TomTom’s cumulative progress for distance and elapsed travel time where available. A checkpoint ETA is the departure plus that elapsed time. The final ETA equals the route’s total duration added to departure.
4. `attach_weather` groups checkpoints that share a coordinate. Open-Meteo receives batches of up to 50 locations and at most three batches run at once per trip. The backend matches each ETA to its containing hourly interval, converts weather units, and keeps an hour-by-hour array for each location. Missing readings stay empty and produce coverage warnings.
5. `classify_weather` uses the highest applicable score across wind, rain, snow, and the cargo-adjusted wind rule. It records the base weather risk and any cargo escalation alongside the final score. `assess_route` weights each segment by its real mileage. `recommend_route` excludes incomplete and No Travel routes, then compares the remaining routes by Severe miles, High miles, average score, and duration. The response names the first deciding criterion or exclusion for each alternative and identifies the fastest by estimated duration.
6. React stores the trip returned by Django. The selected weather type and slider hour produce a new display frame from the same response. Neither those controls nor map interactions call the providers. If a new trip fails, the last successful trip stays visible with its own endpoints and a previous-trip label.

## How to explain the important trade-offs

- **Timing precision.** Provider progress points govern elapsed time where possible. With no interior timing anchors, elapsed time is proportional to provider route mileage. The weather hour uses an interval ending at or after the ETA because rain and snow are preceding-hour totals. ETAs stay in UTC and omit rest stops.
- **Truck profile.** Cargo pounds are needed for wind rules. Without tare and axle information, the app cannot infer the truck’s gross weight or restricted-bridge eligibility. TomTom uses a commercial truck profile.
- **Incomplete weather.** A missing precipitation value is different from zero accumulation. A missing essential value makes a route ineligible. A known No Travel condition still appears if another reading is missing.
- **Two comparisons.** The ETA recommendation answers which eligible itinerary to prefer under the assessment rules. The forecast comparison holds one hour fixed and compares only the selected factor so the driver can inspect corridor conditions. It reports equal exposure and excludes incomplete coverage.
- **Map layers.** Each route has an identity outline and a forecast-coloured inner line. The checkpoint centre represents truck-ETA risk and its ring represents the preview hour. Leaflet reuses the existing map when the slider changes. The heatmap blends observations around the sampled locations.
- **Caching and errors.** The server’s two-minute cache holds TomTom geometry and timing. React retains the hourly weather snapshot for the current trip. Provider request timeouts and quota failures are translated into simple messages. Weather failures preserve routes and suppress unsupported recommendations.

## Testing strategy

Backend tests cover exact weather boundaries, strict load comparisons, forecast-unit conversion, missing data, ETA interpolation, recommendation priorities, invalid inputs and provider failure handling. Frontend tests cover all-route forecast frames, weighted statistics, zero versus unknown, exposure ties and original data immutability. Live tests use the same API path as the form. The [assessment report](assessment-report.md) lists the trips, times and coverage checked.

## Loom walkthrough — about 8 minutes

| Time | Show and explain |
| --- | --- |
| 0:00–0:40 | Introduce the routing problem and the distinction between checkpoint ETA risk and corridor preview |
| 0:40–2:00 | Enter Dallas to Atlanta, choose a valid departure, 45,000 lb and 25 miles, then show the truck routes available in that response |
| 2:00–3:00 | Inspect a checkpoint, its UTC ETA and base and final risks. Demonstrate the 40 mph and 40,000/40,001 lb rule using a real forecast or a clearly labelled automated test case |
| 3:00–4:15 | Show the fastest alternative, time and risk-mile tradeoff. Explain lexicographic ranking, excluded routes and the no-advisable-route warning |
| 4:15–5:30 | Switch Wind, Rainfall and Snowfall, toggle heat, and drag the hour slider. Explain any zero readings in the live forecast |
| 5:30–6:40 | Follow the request in the code from React through Django, TomTom, checkpoint generation and Open-Meteo |
| 6:40–7:30 | Show unit tests and network evidence that preview interactions generate zero route or weather requests |
| 7:30–8:00 | Explain hourly model limits, general commercial truck routing and provider-dependent alternatives. Close with the GitHub and hosted URLs once available |

## Interview questions and answers

**How do checkpoints follow bends in the road?** Each sample falls between neighbouring provider polyline vertices. A cumulative distance search locates the enclosing interval, and the calculation interpolates on that segment.

**Why can a slower route beat a faster one?** Travel duration is the final comparison. Any advantage in Severe miles, then High miles, then average risk takes priority. The API measures the fastest route separately and reports its first deciding criterion or exclusion.

**What happens at 1.00 in/hr rainfall and at 40 mph with exactly 40,000 lb?** The rain reading is Severe. The wind case is High if other weather factors are Low. The special load rule starts above 40,000 lb.

**Why can the preview change while the recommendation stays fixed?** The preview reads one hour for the entire route. The recommendation is calculated once using each checkpoint’s own ETA plus all factors and load rules.

**How do partial provider responses remain useful?** Available data stays visible, missing readings show as unavailable, routes with incomplete essential coverage are excluded from the ETA recommendation, and the original truck geometry remains inspectable.

**Where are provider secrets stored?** The backend gets them from its environment. The Vite bundle only receives the public API base URL. Failure messages are sanitized before Django returns them.
