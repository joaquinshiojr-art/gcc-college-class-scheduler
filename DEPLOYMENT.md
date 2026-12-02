# GCC College Class Scheduler — deployment

This prepared copy preserves the React/Vite frontend, Flask API, OR-Tools engine,
and the existing eight-file JSON database architecture.

## GitHub privacy

- Do not commit `.env` files or credentials.
- `backend/data/*.json` is ignored. On first backend startup, Flask creates the
  eight empty JSON database files in `SCHEDULER_DATA_DIR`.
- Legacy imported timetable outputs and legacy JSON snapshots were excluded
  because they contain historical user, student, or faculty data.
- Production JSON data belongs on the Render Persistent Disk, not in GitHub.

## Render

A `render.yaml` Blueprint is included. It configures:
- Backend root directory: `backend`
- Build: `pip install -r requirements.txt`
- Start: Gunicorn with one worker (the current app keeps sessions in memory
  and uses an in-process lock for JSON writes)
- Health check: `/api/v1/health`
- Persistent disk: `/var/data`
- `SCHEDULER_DATA_DIR=/var/data`

Set `ALLOWED_ORIGINS` in Render to the exact deployed Vercel origin, for example
`https://your-project.vercel.app` (no trailing slash). If you later add a custom
frontend domain, add it as a comma-separated second origin.

The persistent disk in the Blueprint uses the Render Starter service plan.
A persistent disk is necessary for retaining JSON records across redeploys and
restarts. Do not deploy production data on an ephemeral filesystem.

## Vercel

- Import the same GitHub repository.
- Set Root Directory to `frontend`.
- Framework preset: Vite.
- Build command: `npm run build`.
- Output directory: `dist`.
- Set `VITE_API_BASE` to `https://YOUR-BACKEND.onrender.com/api/v1`.

The included `frontend/vercel.json` provides SPA fallback routing.

## Local development

Backend:
```bash
cd backend
python -m venv .venv
# Activate the virtual environment, then:
pip install -r requirements.txt
python flask_route.py
```

Frontend (separate terminal):
```bash
cd frontend
npm ci
npm run dev
```

Leave `VITE_API_BASE` unset locally so Vite uses the existing `/api` proxy.

## Operational limitation

The existing API keeps bearer-token sessions in process memory. The Render
service is configured with one Gunicorn worker to preserve current behavior.
A backend restart invalidates active sessions; users can sign in again. JSON
writes are protected by an in-process lock and atomic replacement, not a
cross-process lock. Do not increase Gunicorn worker count without changing
those concurrency mechanisms.
