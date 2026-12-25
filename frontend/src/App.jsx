import { useEffect, useState } from "react";
import AssessmentView from "./components/AssessmentView.jsx";
import { investigationTarget, isSameInvestigationTarget } from "./components/assessmentData.js";
import { API_BASE_URL, ApiError, createInvestigation, getHealth, validateRepoUrl } from "./services/api.js";

const EXAMPLE_URL = "https://github.com/psf/requests";

function StatusPill({ status }) {
  const label =
    status === "ok" ? "Connected" : status === "checking" ? "Checking" : "Unavailable";
  return <span className={`pill pill-${status}`}>{label}</span>;
}

function EvidenceTag({ type }) {
  const labels = {
    fact: "Verified fact",
    indicator: "Indicator",
    assumption: "Assumption",
  };
  return <span className={`etag etag-${type}`}>{labels[type] || type}</span>;
}

export default function App() {
  const [health, setHealth] = useState({ status: "checking", data: null, error: null });
  const [url, setUrl] = useState("");
  const [validation, setValidation] = useState({ status: "idle", data: null, error: null });
  const [investigation, setInvestigation] = useState({ status: "idle", data: null, error: null });

  useEffect(() => {
    let active = true;
    getHealth()
      .then((data) => {
        if (active) setHealth({ status: "ok", data, error: null });
      })
      .catch((err) => {
        if (active) setHealth({ status: "error", data: null, error: err.message });
      });
    return () => {
      active = false;
    };
  }, []);

  async function handleSubmit(event) {
    event.preventDefault();
    setValidation({ status: "loading", data: null, error: null });
    try {
      const data = await validateRepoUrl(url);
      setValidation({ status: "ok", data, error: null });
    } catch (err) {
      setValidation({ status: "error", data: null, error: err.message });
    }
  }

  async function handleInvestigate(event) {
    event.preventDefault();
    if (investigation.status === "loading") {
      return;
    }
    setInvestigation({ status: "loading", data: null, error: null });
    try {
      const data = await createInvestigation(url);
      setInvestigation({ status: "ok", data, error: null });
    } catch (err) {
      const message =
        err instanceof ApiError ? err.message : "Could not reach the backend API.";
      setInvestigation({ status: "error", data: null, error: message });
    }
  }

  const reportTarget = investigation.status === "ok" ? investigationTarget(investigation.data) : null;
  const reportTargetName =
    reportTarget && reportTarget.owner && reportTarget.repo
      ? `${reportTarget.owner}/${reportTarget.repo}`
      : "";
  const showsDifferentTarget = Boolean(
    investigation.status === "ok" &&
      investigation.data &&
      url.trim() &&
      !isSameInvestigationTarget(url, investigation.data)
  );

  return (
    <div className="app">
      <div className="frame">
        <header className="masthead">
          <p className="kicker">Field kit / Public GitHub repositories</p>
          <div className="masthead-row">
            <div>
              <h1 className="wordmark">
                <span className="wordmark-the">The</span> Digital Archaeologist
              </h1>
              <p className="lede">
                Investigate inactive repositories using observable evidence. Findings separate{" "}
                <strong>verified facts</strong>, <strong>indicators</strong>, and{" "}
                <strong>assumptions</strong>. No fabricated history. No speculation about why work
                stopped.
              </p>
            </div>
            <div className="phase-stamp" aria-label="Current phase">
              <span className="phase-stamp-top">Milestone</span>
              <span className="phase-stamp-main">4B</span>
              <span className="phase-stamp-sub">UI integration</span>
            </div>
          </div>
        </header>

        <main className="grid">
          <section className="panel panel-primary">
            <div className="panel-head">
              <p className="panel-index">01 / Investigation target</p>
              <h2>Examine a repository</h2>
              <p className="panel-note">
                Enter a public GitHub repository URL. Check URL validates the format without
                contacting GitHub; Investigate repository collects bounded public GitHub evidence
                and displays the qualitative assessment.
              </p>
            </div>

            <form className="investigate-form" onSubmit={handleSubmit}>
              <label className="field-label" htmlFor="repo-url">
                Repository URL
              </label>
              <div className="input-row">
                <input
                  id="repo-url"
                  name="repo-url"
                  type="url"
                  inputMode="url"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck="false"
                  placeholder={EXAMPLE_URL}
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  aria-describedby="url-help"
                  required
                />
                <button type="submit" className="btn-primary" disabled={validation.status === "loading"}>
                  {validation.status === "loading" ? "Checking..." : "Check URL"}
                </button>
              </div>
              <p id="url-help" className="help">
                Format: <code>https://github.com/owner/repo</code>. Public repositories only.
              </p>
            </form>

            <div className="result-area" aria-live="polite">
              {validation.status === "idle" && (
                <div className="placeholder">
                  <p className="placeholder-label">Awaiting target</p>
                  <p>
                    The backend normalizes the URL and returns the parsed owner/repo. It does not
                    contact GitHub; use Investigate repository below to collect evidence.
                  </p>
                </div>
              )}

              {validation.status === "loading" && (
                <div className="placeholder">
                  <p className="placeholder-label">Validating</p>
                  <p>Checking URL format and reaching the local API...</p>
                </div>
              )}

              {validation.status === "error" && (
                <div className="result result-error">
                  <p className="result-label">Validation error</p>
                  <p className="result-message">{validation.error}</p>
                </div>
              )}

              {validation.status === "ok" && validation.data && (
                <div className="result result-ok">
                  <div className="result-head">
                    <p className="result-label">URL validated by backend</p>
                    <EvidenceTag type="fact" />
                  </div>
                  <dl className="evidence-list">
                    <div>
                      <dt>Normalized URL</dt>
                      <dd>
                        <a href={validation.data.normalized_url} target="_blank" rel="noreferrer">
                          {validation.data.normalized_url}
                        </a>
                      </dd>
                    </div>
                    <div>
                      <dt>Owner</dt>
                      <dd>
                        <code>{validation.data.owner}</code>
                      </dd>
                    </div>
                    <div>
                      <dt>Repository</dt>
                      <dd>
                        <code>{validation.data.repo}</code>
                      </dd>
                    </div>
                  </dl>
                  <p className="result-note">
                    <span className="note-mark">Note:</span> {validation.data.note}
                  </p>
                  <p className="result-next">{validation.data.next_phase}</p>
                </div>
              )}
            </div>

            <div className="assessment-run">
              <p className="panel-index">Evidence-backed investigation</p>
              <form className="investigate-form" onSubmit={handleInvestigate}>
                <div className="input-row">
                  <button
                    type="submit"
                    className="btn-primary"
                    disabled={investigation.status === "loading"}
                  >
                    {investigation.status === "loading" ? "Investigating..." : "Investigate repository"}
                  </button>
                </div>
                <p className="help">
                  Runs <code>POST /api/investigations</code> for the URL above, then displays the
                  evidence-backed assessment with its source references and limitations.
                </p>
              </form>

              <div className="result-area" aria-live="polite">
                {investigation.status === "idle" && (
                  <div className="placeholder">
                    <p className="placeholder-label">No investigation yet</p>
                    <p>
                      Enter a public repository URL above and choose "Investigate repository" to
                      collect bounded GitHub evidence and view the qualitative assessment.
                    </p>
                  </div>
                )}

                {investigation.status === "loading" && (
                  <div className="placeholder">
                    <p className="placeholder-label">Collecting evidence</p>
                    <p>Requesting bounded public GitHub data through the backend...</p>
                  </div>
                )}

                {investigation.status === "error" && (
                  <div className="result result-error">
                    <p className="result-label">Investigation error</p>
                    <p className="result-message">{investigation.error}</p>
                  </div>
                )}

                {investigation.status === "ok" && investigation.data && (
                  <>
                    {showsDifferentTarget && (
                      <p className="result-note assessment-stale-note">
                        <span className="note-mark">Different URL:</span> The URL above differs from
                        the investigated repository shown below
                        {reportTargetName ? ` (${reportTargetName})` : ""}. Run "Investigate
                        repository" to investigate the new URL.
                      </p>
                    )}
                    <AssessmentView evidence={investigation.data} />
                  </>
                )}
              </div>
            </div>
          </section>

          <aside className="panel panel-secondary">
            <div className="panel-head">
              <p className="panel-index">02 / System status</p>
              <h2>Local connection</h2>
            </div>

            <div className="status-block">
              <div className="status-row">
                <span className="status-name">Frontend</span>
                <span className="status-value">
                  <StatusPill status="ok" />
                </span>
              </div>
              <div className="status-row">
                <span className="status-name">Backend API</span>
                <span className="status-value">
                  <StatusPill status={health.status} />
                </span>
              </div>
              <div className="status-row">
                <span className="status-name">API base</span>
                <span className="status-value mono">{API_BASE_URL}</span>
              </div>
              {health.data && (
                <div className="status-row">
                  <span className="status-name">Service</span>
                  <span className="status-value mono">{health.data.service}</span>
                </div>
              )}
              {health.error && <p className="status-error">{health.error}</p>}
            </div>

            <div className="principles">
              <p className="panel-index">Evidence discipline</p>
              <ul>
                <li>
                  <EvidenceTag type="fact" /> <span>Directly observable from source data.</span>
                </li>
                <li>
                  <EvidenceTag type="indicator" /> <span>Signal derived from evidence, labelled as such.</span>
                </li>
                <li>
                  <EvidenceTag type="assumption" /> <span>Explicit planning assumption, never stated as fact.</span>
                </li>
              </ul>
              <p className="principles-foot">
                This tool does not claim to know why maintainers stopped work. It reports what can be
                observed.
              </p>
            </div>
          </aside>
        </main>

        <footer className="footer">
          <span>Digital Archaeologist</span>
          <span className="footer-sep" aria-hidden="true">/</span>
          <span className="mono">Milestone 4B: Evidence-backed assessment UI</span>
          <span className="footer-sep" aria-hidden="true">/</span>
          <span>Local development</span>
        </footer>
      </div>
    </div>
  );
}
