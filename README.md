# Digital Archaeologist

Evidence-backed investigation of inactive public GitHub repositories.

Digital Archaeologist helps developers, students, maintainers, and indie builders assess whether an abandoned repository is worth reviving. It separates **verified facts**, **indicators**, and **assumptions**, and never fabricates repository history, intent, or issues.

## Current status (Phase 1A)

Phase 1A delivers a local React + Flask foundation with verified frontend-backend connectivity.

- Frontend: React (Vite) + CSS
- Backend: Python Flask REST API
- Scope in this phase: app skeleton, health endpoint, URL validation endpoint, connectivity check
- Not implemented yet: GitHub API ingestion (Phase 1B), analysis/reporting, database history, AWS deployment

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
2. The "API connection" panel should show the backend health status.
3. Enter a public GitHub repository URL (for example `https://github.com/owner/repo`) and click **Check URL**.
4. The backend validates/normalizes the URL and returns the parsed owner/repo. No GitHub API calls are made in Phase 1A.

You can also verify the backend directly:

```powershell
curl http://127.0.0.1:5000/api/health
curl -X POST http://127.0.0.1:5000/api/investigations/validate -H "Content-Type: application/json" -d "{\"url\":\"https://github.com/psf/requests\"}"
```

## Project structure

```text
digital-archaeologist/
  backend/    # Flask REST API
  frontend/   # React UI
  docs/       # Planning and (later) evidence/rule docs
  .env.example
```

## Principles

- Evidence over vanity metrics.
- No fabricated history, intent, or issue claims.
- Facts, indicators, and assumptions are kept distinct.
- Real functionality over static prototypes.
- Meaningful milestones; each phase independently testable.
