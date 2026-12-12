# WeatherRoute

WeatherRoute is a truck trip planner for the Spotter full-stack assessment. It compares real truck routes by matching weather forecasts to the truck’s estimated arrival at checkpoints. Drivers can inspect the ETA-based recommendation and preview how one weather factor changes over the next 48 hours.

![WeatherRoute dashboard on a live Dallas-to-Atlanta trip](docs/weatherroute-dashboard.png)

The **Route Planner** at `/` contains the trip form, ETA-based verdict, interactive corridor map, route comparison, and checkpoint analysis. **Risk Methodology** at `/methodology` explains weather thresholds, cargo rules, route ranking, and forecast limitations. Navigation keeps the current trip and form draft in memory. A full reload starts a new session.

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

