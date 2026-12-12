# Truck routing and weather corridor verification

Local verification on 12 December 2026. The main runs used 45,000 lb and 25-mile spacing. Departures were 18:06 or 18:11 UTC. All route and forecast data in this report came from TomTom and Open-Meteo. Browser replays used unedited responses from those runs.

## Live trip results

**Search** lists primary routes, fallback requests, duplicates removed, and accepted routes. **Route details** lists miles, travel time, and complete arrival forecasts over total checkpoints in route order. The preview is measured separately from arrival forecasts. Total time is wall-clock time for the trip request.

| Trip | HTTP | Search | Route details (mi / time / coverage) | ETA recommendation | Wind preview | Total |
| --- | ---: | --- | --- | --- | --- | ---: |
| Dallas → Atlanta | 200 | 3 / 0 / 0 / 3 | 783.82 / 10:46:23 / 33/33<br>834.26 / 11:35:21 / 19/35<br>967.54 / 13:07:03 / 6/40 | Route 1. Only route with complete essential weather. | Visible on covered portions | 21.14 s |
| Houston → Dallas | 200 | 3 / 0 / 0 / 3 | 238.70 / 03:18:35 / 11/11<br>273.79 / 04:18:01 / 12/12<br>293.12 / 05:06:07 / 13/13 | Route 1. Faster with equal risk. | Visible | 10.41 s |
| Chicago → New York | 200 | 3 / 0 / 0 / 3 | 799.22 / 11:41:19 / 33/33<br>869.95 / 13:21:21 / 36/36<br>944.06 / 13:59:47 / 39/39 | Route 1. Faster with equal risk. | Visible after retry | 13.16 s |
| Los Angeles → Las Vegas | 200 | 3 / 2 / 0 / 3 | 270.51 / 04:31:11 / 12/12<br>399.37 / 06:57:41 / 17/17<br>356.36 / 06:14:07 / 16/16 | Route 1. Faster with equal risk. | Visible | 16.63 s |
| Seattle → Portland | 200 | 3 / 1 / 0 / 3 | 173.14 / 02:52:29 / 8/8<br>187.18 / 04:17:39 / 9/9<br>186.22 / 03:44:17 / 9/9 | Route 1. Faster with equal risk. | Visible | 14.27 s |
| New York → Washington | 200 | 3 / 0 / 0 / 3 | 234.69 / 04:10:59 / 11/11<br>247.85 / 04:36:33 / 11/11<br>287.41 / 05:16:53 / 13/13 | Route 1. Faster with equal risk. | Visible after retry | 9.65 s |
| Miami → Orlando, FL | 422 | 0 / 0 / 0 / 0 | TomTom returned exact matches in Orange and Brevard counties. | — | — | 2.64 s |
| Miami → Orlando, FL 32801 | 200 | 3 / 0 / 0 / 3 | 233.51 / 03:25:39 / 11/11<br>244.59 / 03:36:14 / 11/11<br>262.31 / 05:03:33 / 12/12 | Route 1. Faster with equal risk. | Visible | 10.17 s |
| Denver → Kansas City | 200 | 3 / 0 / 0 / 3 | 605.87 / 08:02:37 / 26/26<br>682.04 / 09:24:10 / 29/29<br>640.50 / 10:43:53 / 27/27 | Route 1. Faster with equal risk. | Visible | 10.37 s |

Los Angeles rejected two detour or backtracking candidates, and Seattle rejected one. The practical limits are 155% of the primary route's distance and 170% of its duration. The filter also checks retraced edges and excess backward travel relative to the primary route. Earlier live runs against the in-progress implementation started with one primary Dallas route and one primary Denver route. Dallas finished with three after three fallback requests and removal of one duplicate in 14.90 seconds. Denver finished with three after two fallback requests in 9.41 seconds. These departures differed from the table above.

Chicago first received Open-Meteo HTTP 503 responses, and New York–Washington first experienced a weather timeout. Both API responses retained the three routes and withheld a recommendation at zero weather coverage. The retry runs in the table recovered full coverage. Another Dallas request with 10-mile spacing returned 263 of 263 covered checkpoints and excluded Route 3 for No Travel. The 50-mile retry returned 56 of 56 covered checkpoints. Live checks compared each checkpoint's ETA with departure plus cumulative travel time and checked the associated forecast hour.

The downtown Dallas-to-City-Hall check returned one route, 0.51 mi and 17:35, with both checkpoints covered. The fallback skips journeys shorter than 12 km, where a lateral waypoint would create a disproportionate detour. TomTom remains the source of all route geometry. [TomTom Calculate Route](https://docs.tomtom.com/routing-api/documentation/tomtom-maps/v1/calculate-route)

## Browser verification

An isolated Chromium session submitted Dallas–Atlanta through the running frontend and Django server. With Wind selected, the heat layer contributed 32,896 half-resolution canvas pixels outside the route strokes at the measured alpha cutoff. Toggling the layer off removed the contribution. The same session exercised all 49 slider positions, plus hours 0, 6, 12, 24, 36 and 48 for all three metrics. No forecast control submitted a new trip request.

The browser rendered the live-response replays in the table. It showed a stronger wind reading on Los Angeles–Las Vegas, visible rainfall on Dallas–Atlanta, and 6,001 snowfall canvas pixels outside the roads on the Chicago retry at hour 48. Houston's measured zero snowfall showed a zero forecast message and no heat. The failed Chicago and New York weather responses showed unavailable data and no heat. The Dallas 10-, 25- and 50-mile replays all showed weather outside the route strokes.

Route cards updated the highlighted map route and the checkpoint table. A route label opened its summary, and selecting a checkpoint in the table opened its map popup. Changing the preview hour kept the popup's arrival weather and risk fixed. The heat layer stayed aligned after zooming, panning, fitting all routes and resizing. Widths of 1440, 1024, 768 and 390 px showed no page overflow. The downtown Dallas replay showed one of three routes and its retry action submitted the trip again. Chromium reported no uncaught JavaScript errors.

## Automated checks

- `python manage.py check` passed and all 68 Django tests passed.
- `node --test` passed all 25 frontend tests. `npm run lint` and `npm run build` passed.
- Coverage includes one or two primary routes expanding to three, three primary routes requiring no fallback, duplicate and detour rejection, route timing across legs, retries, provider limits, incomplete route caching, exact ZIP matching, weather thresholds, and heat interpolation through road bends.

## Submission status

Only local verification is included here. Public hosting, evaluator access to the repository, and the 5–10 minute Loom still need verification before submission. Three options depend on available practical commercial truck corridors. Live forecast availability depends on the provider.
