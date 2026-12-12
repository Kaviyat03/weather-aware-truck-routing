# WeatherRoute assessment report

Local verification on 12 December 2026. The reference documents were the original Spotter PDF and the evaluator’s 82/100 report. The evaluator confirmed the risk thresholds and official ranking order. The follow-up work focused on explanations, unavailable routes, forecast evidence, performance and submission readiness.

## Findings and fixes

| Evaluator finding | Change |
| --- | --- |
| Recommendation compared against the runner-up | The API identifies the fastest route, the fastest alternative and each alternative’s first deciding criterion or exclusion. Time, distance, High and Severe miles use explicit comparison directions. |
| All routes can be hazardous or lack data | The dashboard displays **No advisable route available**, retains the route details and focuses the departure field on request. A new analysis requires a valid submission. |
| The demo showed calm weather only | The frontend test suite exercises positive readings for wind, rain and snow at hours 0 and 24, plus measured zero precipitation and missing wind at hour 48. Simulated data is confined to tests. |
| The forecast preview competed with the recommendation | The ETA recommendation appears above the planner and map. Hourly comparisons and details have secondary placement, and the duplicate validated-input accordion is gone. |
| Dense controls and inconsistent wording | The map is taller, the ETA legend is expandable, and severity labels use Low, Moderate, High, Severe, No Travel and Unknown. |
| Initial form was blank and UTC conversion was implicit | The sample button prefills the real trip form. The departure field displays the browser time zone and resolved UTC time, and the load help gives both strict thresholds. |
| Large entry bundle | The 530.34 kB entry split into a 232.54 kB entry and a 298.71 kB Material UI chunk. This reduces the largest chunk and separates cacheable vendor code. Aggregate initial JavaScript remains roughly the same. |
| Optimistic truck ETA pace | Live timing checks reproduced the pace. The documented ETA remains the provider estimate for continuous driving. Vehicle dimensions, gross weight and fleet speed caps require their own inputs. |
| TomTom key in the shared ZIP | The user confirmed revocation and replacement, and the new key passed live routing. Git status and credential history still require verification in the intended repository. |

## Spotter compliance matrix

| Original requirement | Status | Evidence |
| --- | --- | --- |
| React and Django | PASS | Production Vite build and Django routing suite |
| Origin, destination, departure and load | PASS | Form and API validation plus live requests |
| Three routes from a routing API | PASS | Three real TomTom truck routes on each successful live trip, fewer routes covered in tests |
| 10-, 25- and 50-mile checkpoints | PASS | All three spacings verified against live geometry and fixture cases |
| Weather at each checkpoint ETA | PASS | All 239 live checkpoints had essential forecasts. UTC hour matching and final arrival were checked |
| Weather risk and load rules | PASS | Exact boundary regression suite preserved. Base and final risk are visible in checkpoint details |
| Official recommendation | PASS | Each ranking priority, complete ties, fastest-route tradeoffs and eligibility exclusions tested |
| Map, checkpoints, risk, ETA and summaries | PASS | Existing Leaflet geometry and checkpoint detail flow retained. Follow-up browser results below |
| Corridor heatmap and 0–48 hour slider | PASS | Controlled non-zero forecasts for every factor, distinct zero and missing readings; browser results below |
| GitHub repository | UNVERIFIED | Workspace has no Git metadata and a published repository link was not supplied |
| Hosted application | PARTIALLY VERIFIED | Vite build and Render-equivalent local production test passed. The public URL remains pending |
| 5–10 minute Loom | UNVERIFIED | Eight-minute plan attached in the developer guide. The previous 1:49 recording falls outside the required range |

## Automated and live verification

- **55 Django tests** passed, including new fastest-route, equality and unsafe-route scenarios. Existing tests cover input validation, geometry, forecast matching, thresholds, provider timeouts, quotas and invalid credentials.
- **13 frontend tests** passed. New cases verify the signs and wording of comparison deltas and positive heat intensity for all three factors.
- Django system checks, frontend lint and Vite production build passed. Production Django reported only two optional HSTS policy warnings, for subdomains and preload.

| Live trip | Spacing | Truck routes | ETA coverage | Response time | Upstream calls |
| --- | ---: | ---: | ---: | ---: | --- |
| Dallas → Atlanta | 25 mi | 3 | 108/108 | 8.19 s on retry | 2 geocoding, 1 routing, 3 weather |
| Minneapolis → Chicago | 50 mi | 3 | 34/34 | 7.69 s | 2 geocoding, 1 routing, 1 weather |
| Chicago → Detroit | 10 mi | 3 | 97/97 | 10.07 s | 2 geocoding, 1 routing, 2 weather |

The initial Dallas attempt returned a sanitized HTTP 504 after about 23 s. Django measured 19.31 s in TomTom route retrieval, with zero weather calls. A later trip submission succeeded. The successful runs all returned Low ETA risk and Route 1 as both fastest and recommended. Severe and No Travel behavior was verified with controlled tests.

The Minneapolis estimate that prompted the audit reproduced on Route 1 at about 408 miles in 5 h 46 min, or 70.8 mph overall. Its fastest checkpoint interval averaged 75.7 mph. Dallas individual interval averages reached 78.5 mph. These values came from TomTom cumulative timing anchors. The public endpoint uses commercial truck mode and an estimated departure time. Cargo is used for weather risk, and ETAs omit rest stops and fleet-specific speed caps. [TomTom Calculate Route](https://docs.tomtom.com/routing-api/documentation/tomtom-maps/v1/calculate-route)

### Browser

The production dashboard completed a separate real Dallas-to-Atlanta submission against the local Django API. The browser verified the CORS exchange, the recommendation panel and all three map routes.

In a separate controlled run, Chrome confirmed that wind, rainfall and snowfall each painted the heat canvas at hours 0 and 24. The higher hour-24 samples increased rendered intensity across all three layers. At hour 48, measured zero snowfall produced zero heat and unavailable wind showed a missing-data message. Forecast controls made zero additional route or forecast requests. All routes remained visible after selecting a route, and Fit All Routes restored the endpoint positions after keyboard panning.

The controlled run also checked keyboard route selection, the previous-plan label after a failed request, the no-advisable-route warning, and focus on the departure field when the user chose to edit it. Viewports of 1440, 1024, 768, 390 and 360 px passed without page overflow. Neither browser run reported a JavaScript error or React warning.

## Security and hosting

- Verified that real environment files, SQLite, virtual environments, dependencies and build outputs match Git ignore rules. Both sample environment files remain trackable. The production frontend assets were scanned for local backend credential values.
- Verified local Waitress startup using Render’s HTTPS scheme configuration, disabled Django debug, expected CORS allow and deny behavior, rejection of an unexpected host, and HSTS.
- [Deployment instructions](deployment.md) contain the exact Vercel and Render settings. Public access, production DNS and repository history need confirmation at submission time.

## Files changed

| Files | Purpose |
| --- | --- |
| `backend/routing/risk.py`, `backend/routing/recommendation.py`, `backend/routing/test_risk.py` | Add base and cargo risk evidence, compare alternatives and test ranking and eligibility |
| `frontend/src/App.jsx`, `frontend/src/components/RecommendationPanel.jsx`, `frontend/src/components/RouteSummaries.jsx` | Give the ETA recommendation priority and display actual route comparisons and warnings |
| `frontend/src/components/TripForm.jsx`, `frontend/src/services/api.js` | Sample inputs, UTC and horizon validation, threshold guidance, and actionable health errors |
| `frontend/src/components/WeatherMap.jsx`, `frontend/src/components/WeatherForecastControls.jsx`, `frontend/src/index.css` | Enlarge the map, expose keyboard route selection and clarify ETA and preview risk |
| `frontend/src/forecastVisualization.js`, `frontend/src/tripPresentation.js`, `frontend/tests/forecastVisualization.test.js`, `frontend/vite.config.js` | Consistent risk vocabulary, accurate delta formatting, forecast regressions and bundle splitting |
| `README.md`, `docs/assessment-report.md`, `docs/developer-guide.md`, `docs/deployment.md`, `docs/weatherroute-dashboard.png` | Document the findings, setup, submission checklist, live screenshot and interview preparation |

## Submission checklist

1. Verify the intended Git repository and inspect the staged files and available history for credentials before pushing. Confirm the published GitHub link.
2. Complete the [Render and Vercel setup](deployment.md). Submit a real trip in the public UI and confirm HTTPS, CORS, the map and actual forecasts.
3. Record the [eight-minute walkthrough](developer-guide.md#loom-walkthrough--about-8-minutes), including a risky case or clearly labelled test fixture. Submit the GitHub, hosted application and Loom links together.

The developer guide also contains technical interview questions and answers. Long-haul carrier-specific speeds, provider timeouts, weather model gaps and full assistive technology coverage remain limitations.

## Provisional rubric score

| Category | Score | Basis |
| --- | ---: | --- |
| Routes, weather, risk and recommendations | 38/40 | Verified real routing and ETA coverage, preserved ranking and added comparative evidence and unsafe handling. Timing and upstream availability remain provider-dependent. |
| UI, map, heatmap smoothness and performance | 36/40 | Production browser checks, five widths, keyboard controls, visible controlled heat and zero preview requests passed. Sustained load and screen-reader coverage remain unverified. |
| Code quality | 14/15 | Focused tests, stable API fields, modular code and a production smoke test. Repository history remains unverified. |
| Documentation and walkthrough | 3/5 | README, screenshot, setup, deployment and interview guide verified locally. Public links and the required-length recording remain pending. |
| **Total** | **91/100** | Provisional local assessment. The independent score of 82/100 applies to the prior version. |
