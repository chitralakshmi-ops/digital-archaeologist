# Digital Archaeologist

Evidence-backed investigation of inactive public GitHub repositories.

Digital Archaeologist helps developers, students, maintainers, and indie builders investigate inactive public GitHub repositories through bounded, observable evidence so they can assess revival feasibility themselves. It separates **verified facts**, **indicators**, **assumptions**, and **limitations**, and never fabricates repository history, intent, or issues — it does not issue a final recommendation, an abandonment verdict, or a revival score.

## Current status (Milestones 4A-4C complete; Milestone 5 fork lineage evidence + UI in progress)

Local React + Flask application with bounded GitHub evidence collection, qualitative assessment, and a frontend investigation view.

- Frontend: React (Vite) + CSS with health check, URL validation, an "Investigate repository" action, and a view of the evidence-backed assessment including a compact direct-fork lineage section
- Backend: Python Flask REST API with a secure stdlib GitHub REST client
- Implemented: health endpoint, URL validation endpoint, and `POST /api/investigations` returning bounded raw observable evidence (repository metadata, README, languages, commits, issues, pull requests, contributors, releases, tags, bounded direct forks, rate-limit snapshot) plus an additive qualitative `assessment` with verified facts, indicators, assumptions, limitations, and exact field-level evidence references (rules in `docs/assessment-rules.md`)
- Fork lineage scope (bounded): direct forks only (`/forks`, `per_page=30`, `sort=newest`, max 2 pages), no recursive traversal, no extra per-fork API calls, and no scoring/ranking/successor/revival recommendation claims
- Not implemented yet: database history, AWS deployment

## Local development

### Prerequisites

- Python 3.11+
- Node.js 20+ and npm

### 1) Backend (Flask)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy ..\.env.example ..\.env   # optional; defaults work for local dev
python run.py
```

Backend runs at `http://127.0.0.1:5000`.

### 2) Frontend (React)

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Frontend runs at `http://localhost:5173`.

## Verify connectivity

1. Open `http://localhost:5173`.
2. The "Local connection" panel should show the backend health status.
3. Enter a public GitHub repository URL (for example `https://github.com/psf/requests`) and click **Check URL**.
4. The backend validates/normalizes the URL and returns the parsed owner/repo. This check makes no GitHub API calls.
5. Click **Investigate repository** to collect bounded public GitHub evidence through `POST /api/investigations` and display the separated facts, indicators, assumptions, limitations, and source references (raw evidence stays collapsed), including a compact direct-fork lineage section when fork evidence is present.

You can also verify the backend directly:

```powershell
curl http://127.0.0.1:5000/api/health
curl -X POST http://127.0.0.1:5000/api/investigations/validate -H "Content-Type: application/json" -d "{\"url\":\"https://github.com/psf/requests\"}"
curl -X POST http://127.0.0.1:5000/api/investigations -H "Content-Type: application/json" -d "{\"url\":\"https://github.com/psf/requests\"}"
```

`POST /api/investigations` returns bounded raw GitHub evidence (including bounded direct-fork records when available) plus an additive `assessment` object derived only from that evidence (facts, indicators, assumptions, limitations, summary, and field-level `evidence_refs`). It produces no scores, rankings, verdicts, successor claims, or claims about why work stopped. Flask debug mode is disabled by default; set `FLASK_DEBUG=1` only for local debugging.

## Production deployment (single EC2 + RDS MySQL)

Recommended layout on one EC2 instance: HTTPS web server (nginx) serves the built React files and forwards `/api/` requests to Gunicorn on `127.0.0.1:5000`. Gunicorn connects to your existing RDS MySQL database over TLS. Because the browser only talks to one HTTPS origin, no CORS entry or public backend URL is needed.

### 1) Environment variables

Store real values in a root-owned `0600` `EnvironmentFile` for your systemd service (or AWS Secrets Manager / SSM Parameter Store), never in source control. Use `.env.example` as a checklist.

| Variable | Production value | Notes |
| --- | --- | --- |
| `FLASK_DEBUG` | `0` | Never enable debug on EC2. |
| `FLASK_HOST` | `127.0.0.1` | Gunicorn binds locally behind nginx; use `0.0.0.0` only if a TLS load balancer terminates traffic directly at Gunicorn. |
| `FLASK_PORT` | `5000` | Local port Gunicorn listens on. |
| `CORS_ORIGINS` | Leave unset with same-origin proxy, or `https://your-domain.example` | Needed only if the frontend is served from a different origin. Wildcards are rejected. |
| `VITE_API_BASE_URL` | Leave unset with same-origin proxy, or `https://your-domain.example` | Set **before** building the frontend. Unset defaults to same-origin in production builds; plain `http://` to another host is ignored for safety. Vite embeds this value in public JS — never put secrets in `VITE_*` variables. |
| `GITHUB_TOKEN` | Optional GitHub PAT | Backend only; raises GitHub's API rate limit. Restart the backend after changing it. |
| `DB_HOST`, `DB_PORT` | Your RDS endpoint, usually `3306` | Allow inbound `3306` from the EC2 security group only. |
| `DB_USER`, `DB_PASSWORD`, `DB_NAME` | Your dedicated RDS credentials | Never log or commit these. |
| `DB_SSL_CA` | Absolute path to AWS `global-bundle.pem` | Enables verified TLS to RDS. Download the CA bundle from AWS and store it on the instance. |
| `DB_REQUIRE_SSL` | `1` | Fails DB requests if `DB_SSL_CA` is missing, so TLS cannot be silently skipped. |
| `DB_CONNECT_TIMEOUT` | `10` | Seconds before a DB connection attempt fails. |
| `DB_READ_TIMEOUT`, `DB_WRITE_TIMEOUT` | `30` | Seconds before a DB read/write times out. |
| `SECRET_KEY` | Strong random secret (e.g. `python -c "import secrets; print(secrets.token_hex(32))"`) | Required in production; signs the HttpOnly session cookie. Never commit it or rotate it casually (rotation signs users out). |
| `SESSION_COOKIE_SECURE` | `1` | Sends the session cookie only over HTTPS in production. |
| `ENABLE_INVESTIGATION_HISTORY` | Leave unset (`0`) | Legacy flag, now ignored: saved history requires login and is scoped to the signed-in user's `owner_user_id`, so setting it to `1` cannot expose shared reports. |

### 2) Build the frontend

```bash
cd frontend
npm ci
# Leave VITE_API_BASE_URL unset for same-origin /api proxying:
npm run build
```
Deploy the generated `frontend/dist` directory (for example to `/var/www/digital-archaeologist/dist`). If your frontend and backend use different origins, run `VITE_API_BASE_URL=https://your-domain.example npm run build` instead and set `CORS_ORIGINS` to that exact origin.

### 3) Set up the backend and apply the migrations once

Take an RDS snapshot first. Then:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# With DB_* and DB_SSL_CA exported (or provided by the service EnvironmentFile):
python -c "from app.db import init_db_migrations; init_db_migrations()"
```
Migrations 001 and 002 create the snapshot table, add the `users` table, and add a nullable `owner_user_id` column plus an index. They never delete or rewrite existing report JSON.

Create the admin account (`chitra_admin`) and assign all existing ownerless reports to it:

```bash
# Prefer the secure prompt (no password in shell history or source code):
python scripts/create_admin.py
# Or provide it via environment for automation:
# ADMIN_PASSWORD='<your-strong-password>' python scripts/create_admin.py
```
The script hashes the password with scrypt and updates only `owner_user_id IS NULL` rows, so all existing reports are preserved.

### 4) Start Flask with Gunicorn

Run from `backend/` with the production environment loaded (for example via a systemd `EnvironmentFile`):

```bash
gunicorn --bind 127.0.0.1:5000 --workers 2 --timeout 60 --access-logfile - --error-logfile - "run:app"
```
`run:app` is the Flask app created in `backend/run.py`; the `app.run(...)` development server block is skipped when Gunicorn imports it. Use a systemd service to restart on failure and boot. Do not use `python run.py` in production.

### 5) Serve both behind HTTPS (nginx example)

```nginx
server {
    listen 443 ssl;
    server_name your-domain.example;
    # ssl_certificate / ssl_certificate_key from Let's Encrypt or ACM

    root /var/www/digital-archaeologist/dist;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

Verify with `curl https://your-domain.example/api/health` (expect `"status": "ok"`), then open the site and run an investigation to confirm results are returned while saved history stays unavailable.

## Project structure

```text
digital-archaeologist/
  backend/    # Flask REST API
  frontend/   # React UI
  docs/       # Assessment rules
  .env.example
```

## Principles

- Evidence over vanity metrics.
- No fabricated history, intent, or issue claims.
- Facts, indicators, and assumptions are kept distinct.
- Real functionality over static prototypes.
- Meaningful milestones; each phase independently testable.
