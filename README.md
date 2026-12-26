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
