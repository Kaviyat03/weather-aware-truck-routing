# WeatherRoute

WeatherRoute is a truck trip planner for the Spotter full-stack assessment. It compares real truck routes by matching weather forecasts to the truck’s estimated arrival at checkpoints. Drivers can inspect the ETA-based recommendation and preview how one weather factor changes over the next 48 hours.

![WeatherRoute dashboard on a live Dallas-to-Atlanta trip](docs/weatherroute-dashboard.png)

The **Route Planner** at `/` contains the trip form, arrival-based recommendation, interactive corridor map, route comparison, and checkpoint analysis. **How risk works** at `/methodology` explains weather thresholds, cargo rules, route ranking, and forecast limitations. Navigation keeps the current trip and form draft in memory. A full reload starts a new session.

![Risk Methodology page](docs/weatherroute-methodology.png)

## Stack and architecture

React, Vite, Material UI and Leaflet make up the dashboard. Django REST Framework validates trips and coordinates TomTom geocoding and truck routing, checkpoint sampling, Open-Meteo forecasts, risk scoring and route ranking.

```mermaid
flowchart LR
    UI["React dashboard"] -->|"POST /api/routes/"| API["Django REST Framework"]
    API --> T["TomTom geocoding and truck routes"]
    API --> C["Geometry checkpoints and UTC ETAs"]
    C --> W["Open-Meteo hourly forecasts"]
    W --> R["Checkpoint risk and route ranking"]
    R -->|"Trip and cached hourly forecasts"| UI
```

## Local setup

Use Python 3.11 or newer and Node 22.12 or newer. The submission checks used Python 3.14 and Node 24. Run each terminal from the indicated directory.

**Backend**

```powershell
cd backend
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set `TOMTOM_API_KEY` in `backend/.env`, then start Django with `.\venv\Scripts\python.exe manage.py runserver`. The key needs Geocoding and Routing access. `OPEN_METEO_API_KEY` is optional and selects the customer endpoint when set. Both credentials belong in the backend environment. [TomTom key management](https://docs.tomtom.com/platform/documentation/my-tomtom/api-key-management) · [Open-Meteo plans](https://open-meteo.com/en/pricing)

**Frontend**

```powershell
cd frontend
if (!(Test-Path .env)) { Copy-Item .env.example .env }
npm.cmd ci
npm.cmd run dev
```

Open `http://localhost:5173`. The frontend’s `VITE_API_URL` is the public backend base URL ending in `/api`. It defaults to `http://localhost:8000/api` in the example file. **Use sample trip** prefills the form. **Find Routes** requests real routing and forecast data. The form shows the browser time zone and the UTC instant it will submit. Arrival times use UTC.

| Environment variable | Purpose |
| --- | --- |
| `TOMTOM_API_KEY` | Server-side geocoding and truck routing credential |
| `OPEN_METEO_API_KEY` | Optional server-side credential for the Open-Meteo customer API |
| `OPEN_METEO_BATCH_SIZE` | Locations per forecast request, default 50 |
| `OPEN_METEO_CACHE_SECONDS` | Forecast cache lifetime, default 600 seconds |
| `DJANGO_ENV`, `DJANGO_DEBUG` | Django environment and development debug settings |
| `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_CORS_ORIGINS` | Production signing secret, backend hosts, and permitted frontend origins |
| `DJANGO_TRUST_HTTPS_PROXY` | Trust the forwarded HTTPS scheme only behind a configured, trusted proxy |
| `ROUTE_API_TIMING` | Optional backend stage timings and upstream request counts |

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health/` | Check backend connectivity |
| `POST /api/routes/` | Submit `origin`, `destination`, an offset-aware `departureTime`, `loadWeight` in lb and an `interval` of 10, 25 or 50 miles |

A successful trip includes resolved locations, actual route counts, truck geometry, distance, duration, checkpoint ETAs and risk, 49 cached hourly previews per location, and the recommendation explanation. Validation errors return a field map. Weather provider failures can return a successful trip with unavailable forecasts and warnings. Routes missing essential weather are ineligible for the ETA recommendation. The browser stops waiting after 60 seconds and keeps the last successful plan clearly labelled when an update fails.

The recommendation includes the fastest route IDs, the fastest alternative to the winner, and comparisons for every other route. In each comparison, extra time and distance describe the alternative relative to the winner. Positive High or Severe miles avoided mean the recommended route has fewer miles at that risk level. Risk-mile differences are unavailable when the alternative has incomplete coverage.

## Geometry, ETAs and forecasts

TomTom requests one primary commercial truck route and up to two alternatives. If fewer than three practical routes remain, the backend makes up to three additional commercial truck requests through circular areas on either side of the primary route. It filters duplicate corridors, significant backtracking and excessive detours. The dashboard shows the available count and offers a fresh search when it falls short. [TomTom Calculate Route](https://docs.tomtom.com/routing-api/documentation/tomtom-maps/v1/calculate-route)

Checkpoints follow the provider polyline, include both endpoints, and use the selected spacing with a final partial segment when needed. TomTom’s cumulative distance and travel-time anchors take precedence. When interior anchors are unavailable, the application scales measured polyline distances to the provider total and allocates elapsed time proportionally to distance.

For each checkpoint ETA, Open-Meteo values come from the UTC hour ending at or immediately after arrival. The backend requests wind in mph and temperature in °F. It sums hourly rain and showers and converts millimetres to inches. It converts new snowfall depth from centimetres to inches. Missing inputs remain missing. The backend rejects departures and trips whose expected arrival weather falls entirely beyond the provider window. A later alternative can still appear with incomplete coverage when another route falls within the window. [Open-Meteo Forecast API](https://open-meteo.com/en/docs)

## Risk rules

| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | <25 | 25–<35 | 35–<45 | 45–<55 | ≥55 |
| Rainfall (in/hr) | <0.10 | 0.10–<0.25 | 0.25–<0.50 | 0.50–1.00 | >1.00 |
| Snowfall (in/hr) | <0.5 | 0.5–<1.0 | 1.0–<2.0 | 2.0–3.0 | >3.0 |

The higher class wins at overlapping internal boundaries. The upper rain and snow limits remain Severe at exact equality. Thresholds use the forecast values before display formatting.

Wind ≥55 mph is No Travel at every load. Wind from 45 to below 55 mph becomes No Travel when cargo exceeds 30,000 lb. Wind from 35 to below 45 mph becomes Severe when cargo exceeds 40,000 lb. The highest applicable condition governs checkpoint risk. Missing essential weather yields Unknown unless available weather establishes No Travel.

Segment miles use the actual distance and inherit the worse endpoint risk. The average weights known segment scores by mileage using Low 0, Moderate 1, High 2, Severe 3 and No Travel 4. The recommendation excludes routes with No Travel or incomplete essential coverage, then compares Severe miles, High miles, average risk and travel duration in that order. A complete tie retains TomTom’s order.

The recommendation panel explains why the fastest alternative ranked lower or was excluded. The other cards show their own reasons, hazards and applicable load rules. When every route is ineligible, the dashboard shows **No advisable route available** and lets you edit the departure and request a new analysis.

## Map and performance

All routes stay visible. Route outlines identify the alternatives, coloured inner lines show the selected weather, checkpoint centres show risk at actual truck ETAs, and rings show preview intensity. The Wind, Rainfall and Snowfall selector shares the slider’s forecast hour. The recommendation remains tied to checkpoint ETAs. Weather-only comparison excludes incomplete coverage and reports tied exposure.

The browser reuses the trip’s cached forecast for every visualization change. Measured zero precipitation adds no heat. Grey dashed rings show unavailable previews. Heat blends adjacent known readings by distance along each road and fades outwards. Overlapping corridors use the strongest contribution at each pixel. The display interpolation leaves checkpoint weather and arrival risk untouched. Route labels and the selected route’s summary button open a compact map popup. Expand **Checkpoint analysis** to filter by route and ETA risk, page through checkpoints, and open a checkpoint popup from the table. The weather exposure comparison is available below the ETA-based comparison.

Django deduplicates checkpoint coordinates to five decimal places and sends one Open-Meteo batch at a time per process. A short-lived cache shares hourly forecasts between trips. Rate-limited requests pause upstream weather calls while leaving valid cached forecasts available. A separate two-minute cache reuses TomTom geometry requests that found three distinct routes. Set `ROUTE_API_TIMING=1` to get stage timing, upstream counters and route-search counts without logging provider URLs or credentials.

## Testing

```powershell
# backend
.\venv\Scripts\python.exe manage.py check
.\venv\Scripts\python.exe manage.py test

# frontend
node --test
npm.cmd run lint
npm.cmd run build
```

See the [latest corridor verification](docs/corridor-verification.md) for the eight-trip live audit and heatmap results. The [earlier assessment report](docs/assessment-report.md) records prior checks, and the [developer guide](docs/developer-guide.md) describes the request flow and walkthrough.

## Deployment

The [Vercel and Render deployment guide](docs/deployment.md) provides dashboard fields, exact commands, environment names and the public smoke test.

Use a static frontend host and a Python service behind a TLS-terminating reverse proxy. Set `VITE_API_URL` at build time, run `npm ci` and `npm run build`, then serve `frontend/dist`. Serve `index.html` for direct requests to `/methodology` so React Router can resolve the page. On the backend, install `requirements.txt` and set `DJANGO_ENV=production`, a random `DJANGO_SECRET_KEY`, explicit comma-separated `DJANGO_ALLOWED_HOSTS`, the exact hosted origin in `DJANGO_CORS_ORIGINS` and the provider keys. Production disables debug and enables HTTPS redirect and secure cookies. [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/)

Behind a proxy with a known IP, start Waitress from `backend/`, replacing the example address with that proxy’s actual address. Only expose the listener to the proxy. Configure the proxy to strip incoming forwarding headers and set the trusted header itself.

```bash
waitress-serve --listen=0.0.0.0:8080 --trusted-proxy=192.0.2.1 --trusted-proxy-headers=x-forwarded-proto config.wsgi:application
```

Run `python manage.py check --deploy` with production settings. Verify HTTPS health, browser CORS and a real trip from the deployed host before submitting its URL. [Waitress reverse-proxy configuration](https://docs.pylonsproject.org/projects/waitress/en/latest/reverse-proxy.html)

## Assumptions and limitations

Travel times and checkpoint ETAs use TomTom’s truck route estimate for continuous driving, without rest periods or a custom speed cap.
WeatherRoute uses cargo weight only for wind load rules. The routing provider receives no cargo weight.
Winds from 45 to below 55 mph mean No Travel above 30,000 lb, and winds from 35 to below 45 mph mean Severe above 40,000 lb.
Gross vehicle weight, axle limits and a fleet-specific speed cap require additional inputs. [TomTom route parameters](https://docs.tomtom.com/routing-api/documentation/tomtom-maps/v1/calculate-route)

Weather is hourly and sampled at checkpoints. Map heat depicts estimated conditions near those points. The forecast model may have gaps within its published maximum window. Route alternatives depend on TomTom availability.
