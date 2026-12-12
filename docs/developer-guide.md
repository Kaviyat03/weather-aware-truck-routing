
# WeatherRoute developer guide

## Trace a route request

1. `TripForm` submits the locations, departure in UTC, cargo pounds, and checkpoint interval. Django validates the inputs and the provider forecast window.
2. `TomTomClient` geocodes the endpoints and requests commercial truck routes. It checks geometry and removes repeat routes. The timed-route cache stores geocoding and routing data for two minutes.
3. `generate_checkpoints` samples the provider geometry at the requested mileage. Travel-time anchors give the elapsed time where available. The fallback allocates time proportionally between known points.
4. `attach_weather` deduplicates checkpoint coordinates, fetches forecasts in bounded batches, and matches each checkpoint ETA to its hourly forecast. Missing readings remain unavailable.
5. `assess_route` classifies checkpoints and attributes segment mileage to the worse endpoint risk. `recommend_route` filters ineligible routes and compares the remaining routes by Severe miles, High miles, average risk, then travel time.
6. React uses the returned trip for route and checkpoint popups, ETA risk, and the recommendation. The weather selector and slider read the same local hourly forecast array.

## Technical choices

- **Cache scope.** The route cache key includes both locations and departure. Changing cargo or spacing may reuse road geometry. Forecast retrieval, risk, and recommendation run again after every successful route request.
- **Forecast preview.** The slider shows one common forecast hour for the corridor. Actual arrival risk uses a different timestamp at each checkpoint.
- **Heat visibility.** Each halo uses the sample’s weather band for hue and fades with distance. At each pixel, overlapping halos contribute only the strongest tint. Popups keep each checkpoint’s own readings.
- **Errors.** A routing error returns a sanitized response. Weather failures can preserve routes and show coverage warnings. A failed update labels the last successful plan as previous.
- **Testing.** Provider boundary responses are tested locally with controlled inputs. The [verification report](assessment-report.md) records independent live journeys.

## Application walkthrough

1. Submit a future truck trip. Show its alternatives, resolved locations, and the departure time zone.
2. Compare the route metrics and risk mileage. Explain how the deciding criterion follows the ranking in the methodology page.
3. Open a route summary and a checkpoint popup on the map. Switch weather types and move the slider to contrast arrival risk with forecast preview.
4. Change the interval and re-run the trip. Show how a failed update or unavailable forecast is presented.
5. Trace the flow through `views.py`, `checkpoints.py`, `weather.py`, `risk.py`, and `recommendation.py`.
