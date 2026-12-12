# Deployment and submission

The project can use a static Vercel frontend and a Render Python web service. Replace example hostnames with the domains assigned to your projects.

## Prepare GitHub

Use the intended repository or initialize one if this is your first local copy. Review the staged filenames with `git status --short` before committing. The root ignore rules cover live environment files, virtual environments, dependencies, SQLite and build outputs. Check that both `.env.example` files are available in the repo.

Store provider credentials in the backend service environment. Vercel needs the public backend URL.

## Render

1. Create a Python **Web Service** from the GitHub repository.
2. Set **Root Directory** to `backend`.
3. Set **Build Command** to `python -m pip install -r requirements.txt`.
4. Set **Start Command** to `waitress-serve --listen=0.0.0.0:$PORT --url-scheme=https config.wsgi:application`.
5. Set **Health Check Path** to `/api/health/`.

The start command declares HTTPS to Django because Render's public load balancer redirects public HTTP and forwards TLS-terminated traffic to the app. Use this command for the Render web service. A separate reverse proxy needs a trusted HTTPS scheme configuration appropriate to that host. [Render web services](https://render.com/docs/web-services) · [Waitress reverse-proxy configuration](https://docs.pylonsproject.org/projects/waitress/en/latest/reverse-proxy.html)

| Variable | Value |
| --- | --- |
| `DJANGO_ENV` | `production` |
| `DJANGO_SECRET_KEY` | A new high-entropy signing key generated locally and added as a secret |
| `DJANGO_ALLOWED_HOSTS` | Backend hostname only, for example `your-api.onrender.com` |
| `DJANGO_CORS_ORIGINS` | Exact frontend origin including `https://`, with no trailing slash |
| `TOMTOM_API_KEY` | Server-side key with Geocoding and Routing access |
| `OPEN_METEO_API_KEY` | Optional customer API key |
| `OPEN_METEO_BATCH_SIZE` | `50` by default. Allowed range is `1`–`50` locations per HTTP request. |
| `OPEN_METEO_CACHE_SECONDS` | `600` by default. Allowed range is `1`–`3600` seconds. |
| `DJANGO_TRUST_HTTPS_PROXY` | `0` for the start command above |
| `ROUTE_API_TIMING` | `0` normally, or `1` for operational diagnostics |

Trip planning uses no database tables. The SQLite file is local. A persistent database would be needed if database-backed features were added later.

### Open-Meteo quotas and verification

The Waitress process sends one weather request at a time across trip submissions. Valid hourly data is cached by location and forecast window, so changed trip inputs can reuse overlapping forecasts. A 429 starts a cooldown for the configured endpoint or account. The backend follows `Retry-After` when provided and uses the quota category to choose a fallback. Trips can still use cached forecasts during cooldown. When essential arrival weather is missing, affected routes remain visible and ineligible for the recommendation. The cache and cooldown belong to a single backend process and reset on restart. Multiple instances would need shared storage and coordinated upstream access. [Django cache documentation](https://docs.djangoproject.com/en/5.2/topics/cache/) · [Retry-After HTTP header](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Retry-After)

A timed-out batch can get one retry after the untried batches. The weather scheduler caps its share of the remaining trip budget at 36 seconds, with socket timeout ceilings of 8 seconds for connection and 20 seconds for reading. A timeout log identifies the connection or response phase and the number of locations. At the INFO log level, the forecast client also reports when the budget prevents pending batches from starting.

Render's default outbound IP ranges are shared across services in a region. Open-Meteo's free limits include one running request per IP, and batching can still consume quota for multiple locations. Shared outbound traffic can contribute to a 429. An HTTP status alone cannot identify the quota reached. If sustained quota or shared-egress errors affect the deployed app, set a valid customer key as `OPEN_METEO_API_KEY` on Render to use Open-Meteo's dedicated customer endpoint. Subscription allowances still apply. [Render outbound IPs](https://render.com/docs/outbound-ip-addresses) · [Open-Meteo concurrency guidance](https://github.com/open-meteo/open-meteo/issues/1650) · [Open-Meteo plans and call weighting](https://open-meteo.com/en/pricing)

For the hosted smoke test, set `ROUTE_API_TIMING=1`, submit one normal trip, then repeat the same departure and checkpoint spacing. Check complete weather coverage, the heat layer and an eligible ETA recommendation. A fully cached response should report `open_meteo=0` in `X-Route-API-Requests`. If a 429 recurs, look for `endpoint`, `locations`, `quota_window` and `retry_after_seconds` in the Render logs. Those fields contain only the hostname, counts and fixed categories. Allow the cooldown to expire before probing the provider again.

## Vercel

1. Import the same GitHub repository as a **Vite** project with **Root Directory** set to `frontend`.
2. Set **Install Command** to `npm ci`, **Build Command** to `npm run build`, and **Output Directory** to `dist`.
3. Set the public build variable `VITE_API_URL` to `https://your-api.onrender.com/api`.
4. Deploy, enter the assigned frontend origin in Render's `DJANGO_CORS_ORIGINS`, and redeploy the backend. Add any separately approved preview origins explicitly. [Vite on Vercel](https://vercel.com/docs/frameworks/frontend/vite)

The rewrite in `frontend/vercel.json` serves the React entry point when someone opens or refreshes `/methodology` directly. On another static host, configure the same rewrite to `/index.html`. [Vercel rewrite configuration](https://vercel.com/docs/project-configuration/vercel-json#rewrites)

## Verify before submitting

- Open the public backend health endpoint over HTTPS. Run the deployment system checks from a production-configured backend shell with `python manage.py check --deploy`.
- Open the public frontend and submit Dallas to Atlanta using a valid future departure. Verify the routes and route comparison, forecast coverage, and a successful browser CORS request.
- Open the public `/methodology` URL directly and refresh it. In a trip-planning session, use the navigation to visit Risk Methodology and return. Confirm that the active trip is still displayed.
- Record a 5–10 minute Loom using the [developer guide](developer-guide.md). Include one real trip and a real risky forecast when available. You can use a clearly labelled local test case to illustrate a load rule.
- Verify the GitHub, public app and Loom links from a session with the same access as the evaluator, then submit them together.
