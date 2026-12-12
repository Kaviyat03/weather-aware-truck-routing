# Deployment and submission

The project can use a static Vercel frontend and a Render Python web service. Replace example hostnames with the domains assigned to your projects.

## Prepare GitHub

Use the intended repository or initialize one if this is your first local copy. Review the staged filenames with `git status --short` before committing. The root ignore rules cover live environment files, virtual environments, dependencies, SQLite and build outputs. Check that both `.env.example` files are available in the repo.

The TomTom key previously included in an archive has been rotated. Share the GitHub repository or a Git-tracked archive after reviewing its contents. Keep the replacement key in the Render environment.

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
| `TOMTOM_API_KEY` | Replacement server-side key with Geocoding and Routing access |
| `OPEN_METEO_API_KEY` | Optional customer API key |
| `DJANGO_TRUST_HTTPS_PROXY` | `0` for the start command above |
| `ROUTE_API_TIMING` | `0` normally, or `1` for operational diagnostics |

Trip planning uses no database tables. The SQLite file is local. A persistent database would be needed if database-backed features were added later.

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
