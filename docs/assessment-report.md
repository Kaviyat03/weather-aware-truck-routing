
# WeatherRoute local verification

This report records verification before the alternative-route fallback and corridor heatmap pass. See the [latest corridor verification](corridor-verification.md) for the follow-up audit.

Verified on 12 December 2026 against the two-page Spotter assessment brief. Provider responses vary with location, departure time and forecast availability.

## Live routes and arrival forecasts

Each route cell lists mileage, travel duration, and complete ETA forecasts over total checkpoints. Alternatives appear in provider order.

| Journey | Spacing / cargo | Options | Route detail (mi / hh:mm:ss / coverage) | Response | Recommendation |
| --- | --- | ---: | --- | ---: | --- |
| Dallas → Atlanta | 25 mi / 40,001 lb | 3 | 783.8 / 10:47:32 / 33/33<br>834.1 / 11:36:04 / 35/35<br>965.8 / 13:09:16 / 40/40 | 13.02 s | Route 1 has a lower distance-weighted risk score than Route 3. |
| Dallas → Atlanta (same departure) | 50 mi / 45,000 lb | 3 | 783.8 / 10:47:32 / 17/17<br>834.1 / 11:36:04 / 18/18<br>965.8 / 13:09:16 / 21/21 | 1.83 s | Route 1 has a lower distance-weighted risk score than Route 3. |
| Chicago → New York | 25 mi / 30,001 lb | 3 | 799.2 / 11:42:20 / 33/33<br>870.0 / 13:18:27 / 36/36<br>946.2 / 13:59:47 / 39/39 | 9.08 s | Route 1 has a shorter travel time than Route 2. |
| Houston → Dallas | 25 mi / 10,000 lb | 3 | 238.6 / 03:15:45 / 11/11<br>273.9 / 04:17:59 / 12/12<br>293.0 / 05:04:03 / 13/13 | 6.75 s | Route 1 has a shorter travel time than Route 2. |
| Los Angeles → Las Vegas | 50 mi / 30,000 lb | 3 | 270.5 / 04:29:39 / 7/7<br>399.4 / 06:53:42 / 9/9<br>456.0 / 07:48:04 / 11/11 | 10.85 s | Route 1 has a shorter travel time than Route 2. |
| Denver → Kansas City | 10 mi / 40,000 lb | 3 | 605.7 / 08:02:32 / 62/62<br>681.9 / 09:23:49 / 70/70<br>640.5 / 10:39:16 / 66/66 | 13.08 s | Route 1 has a shorter travel time than Route 2. |

All six API submissions returned HTTP 200 with complete essential forecasts. The first Dallas request retried one routing call after a transient transport failure. The same-departure Dallas request reused TomTom geometry, recalculated checkpoints, and ran two weather batches. Live checks compared checkpoint arrival times with departure plus provider elapsed time and verified that weather matched the ending hour at or after each ETA.

A separate Dallas–Atlanta browser submission at a later departure returned one genuine option, 33 of 33 covered checkpoints, and HTTP 200 in 8.84 seconds. A provider-only check with a higher alternatives limit still returned one. The app displays the available count. TomTom's available alternatives depend on the specific request. [TomTom Calculate Route](https://docs.tomtom.com/routing-api/documentation/tomtom-maps/v1/calculate-route)

The 10-mile Denver run returned 198 checkpoints. It used two geocoding calls, one routing call, and four weather batches. The response was about 193 kB over gzip. The longest recorded weather stage was 4.42 seconds for this trip.

## Automated checks

- Django system check and 60 backend tests passed.
- Lockfile-based frontend installation, 24 frontend tests, lint, and Vite production build passed.
- Controlled cases for the exact wind, precipitation, and cargo boundaries, no travel, missing forecasts, provider errors, duplicate geometry, departure changes, and heat-intensity overlap.

## Browser checks

The browser used the local Django endpoint for a live submission and recorded provider responses for repeatable map verification. Error and timeout cases used controlled responses. Wind, rainfall and snowfall produced visible heat from recorded forecast readings. Each integer preview hour from 0 through 48 updated without sending another trip request. Zero snowfall produced a clear status message and no heat.

The Dallas–Atlanta Wind comparison masked the roads with a 28 px-wide stroke and measured the remaining map pixels. At the same zoom and with the same forecast, the old renderer changed zero pixels outside that mask when toggled. The updated renderer changed 30,622 outside pixels by at least 15 of 255 levels in one RGB channel. A fresh browser trip returned complete weather at all 108 checkpoints and reproduced the visible halo. Recorded provider responses also exercised zoom levels 5–7 and the 10-, 25-, and 50-mile checkpoint spacing.

The planner, trip results and methodology pages were checked at 1920×1080, 1366×768, 1280×720, 768×1024, 390×844 and 375×812. The production build opened `/methodology` directly. The 375 px map kept all three route labels readable without overlap in the tested trip.

The checkpoint popup stayed within the map at the top, bottom, left, right and centre at zoom levels 6–8, including mobile. Its close control was reachable. Clicking a checkpoint in the table opened the popup and moved keyboard focus to its close control. Resizing retained the zoom. An open checkpoint's preview reading updated with the slider while its arrival risk stayed fixed.

The browser showed the previous-plan label and re-enabled submission after a failed request. Controlled checks covered duplicate submissions, a deadline during connection or response body loading, network interruption, routing timeout, rate limiting, ambiguity, and zero, one, or two route options. All-No-Travel and incomplete forecasts were checked through the browser and automated tests.

## Production configuration

A temporary production configuration passed the Django deployment checks apart from the domain-level HSTS subdomain and preload warnings. Those settings depend on the deployed domain. The local health endpoint remains available for hosting checks. See [deployment](deployment.md) for frontend rewriting, CORS, HTTPS and the smoke test.

Public app behavior depends on the configured hosting environment and provider account. Verify the hosted endpoints and complete a public browser trip before sharing the deployment.

## Assessment checklist

| Requirement | Status | Evidence |
| --- | --- | --- |
| Locations, timestamp, and cargo inputs | Verified pass | Browser form validation and real trips with different endpoints, departures and cargo weights |
| Three genuine truck alternatives | Verified pass with provider limitation | Three on all five primary live journeys. One at a later Dallas departure, confirmed directly by TomTom |
| 10/25/50 mi sample spacing and checkpoint ETA weather | Verified pass | Live route geometry and forecast timestamps checked at all three intervals |
| Weather tiers, load escalation, and recommendation order | Verified pass | Boundary, unit, missing-weather, mileage, eligibility and ranking tests |
| Interactive map, route summaries and checkpoint popups | Fixed and retested | Route controls, five popup positions, three zoom levels, and responsive layouts |
| Weather heatmap and 0–48 hour preview | Fixed and retested | Positive wind, rain, and snow rendered from recorded forecasts. All 49 hours checked in the browser |
| GitHub evaluator access, hosted deployment, and 5–10 minute Loom | Unverified | These require the submission links and a hosted smoke test |
