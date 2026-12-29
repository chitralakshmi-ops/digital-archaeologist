import { useEffect, useRef, useState } from "react";
import AssessmentView from "./components/AssessmentView.jsx";
import AuthPanel from "./components/AuthPanel.jsx";
import { investigationTarget, isSameInvestigationTarget, normalizeGithubRepoIdentity, safeText } from "./components/assessmentData.js";
import {
  ApiError,
  compareInvestigationSnapshots,
  createInvestigation,
  getHealth,
  getInvestigationSnapshot,
  getMe,
  listInvestigations,
  logout,
  setCsrfToken,
  validateRepoUrl,
} from "./services/api.js";

const EXAMPLE_URL = "https://github.com/psf/requests";

function EvidenceTag({ type }) {
  const labels = {
    fact: "Verified fact",
    indicator: "Indicator",
    assumption: "Assumption",
  };
  return <span className={`etag etag-${type}`}>{labels[type] || type}</span>;
}

function displayRepoName(item) {
  const owner = safeText(item?.target_owner) || safeText(item?.repo_owner);
  const repo = safeText(item?.target_repo) || safeText(item?.repo_name);
  if (owner && repo) return `${owner}/${repo}`;
  return safeText(item?.repo_url) || "Unknown repository";
}

function formatSavedDate(value) {
  const raw = safeText(value);
  if (!raw) return "Not available";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return raw;
  return date.toLocaleString();
}

function snapshotRepoKey(item) {
  const owner = safeText(item?.repo_owner).trim().toLowerCase();
  const repo = safeText(item?.repo_name).trim().toLowerCase();
  if (owner && repo) return `${owner}/${repo}`;
  return "";
}

function normalizedInvestigationKey(rawUrl) {
  return normalizeGithubRepoIdentity(rawUrl) || String(rawUrl || "").trim().toLowerCase();
}

function formatCompareValue(value) {
  if (value === null) return "null";
  if (value === undefined) return "Not available";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "number" || typeof value === "string") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function scrollToSection(id) {
  if (typeof document === "undefined") return;
  const target = document.getElementById(id);
  if (target && typeof target.scrollIntoView === "function") {
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function CompareValue({ side }) {
  const state = safeText(side?.state);
  const refs = Array.isArray(side?.evidence_refs) ? side.evidence_refs : [];
  if (state !== "recorded") {
    return (
      <div className="compare-value">
        <p className="compare-value-main">
          <span className="compare-state compare-state-missing">Not available</span>
          {side?.reason ? <span className="compare-reason"> ({safeText(side.reason)})</span> : null}
        </p>
      </div>
    );
  }
  return (
    <div className="compare-value">
      <p className="compare-value-main"><code>{formatCompareValue(side?.value)}</code></p>
      {safeText(side?.note) ? <p className="compare-note">{safeText(side.note)}</p> : null}
      {refs.length > 0 && (
        <ul className="compare-refs">
          {refs.map((ref, idx) => {
            const url = safeText(ref?.source_api_url);
            const fieldPath = safeText(ref?.field_path);
            if (!fieldPath && !url) return null;
            return (
              <li key={`${fieldPath}-${idx}`}>
                {fieldPath ? <code>{fieldPath}</code> : <span>field</span>}
                {url ? <span className="compare-ref-url"><span className="compare-ref-url-label">Source: </span><span className="mono">{url}</span></span> : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export default function App() {
  const [health, setHealth] = useState({ status: "checking", data: null, error: null });
  const [url, setUrl] = useState("");
  const [validation, setValidation] = useState({ status: "idle", data: null, error: null });
  const [investigation, setInvestigation] = useState({ status: "idle", data: null, error: null });
  const [history, setHistory] = useState({ status: "loading", items: [], error: null });
  const [openedSnapshot, setOpenedSnapshot] = useState({
    status: "idle",
    data: null,
    error: null,
    snapshotId: null,
  });
  const [compareSelection, setCompareSelection] = useState({ leftId: "", rightId: "" });
  const [comparison, setComparison] = useState({ status: "idle", data: null, error: null });
  const [view, setView] = useState("landing");
  // Session state is loaded from /api/auth/me on mount; never stored in localStorage.
  const [auth, setAuth] = useState({ status: "loading", user: null, csrf_token: "" });
  // Tracks normalized repository identities with an in-progress investigation
  // and ensures only the latest request updates the visible report state.
  const inFlightInvestigationsRef = useRef({ keys: new Set(), latestRequestId: 0 });
  const duplicateInFlight =
    investigation.status === "loading" &&
    inFlightInvestigationsRef.current.keys.has(normalizedInvestigationKey(url));

  function handleSessionExpired() {
    setCsrfToken("");
    setAuth({ status: "ok", user: null, csrf_token: "" });
  }

  async function loadHistory(isAuthenticated = Boolean(auth.user)) {
    if (!isAuthenticated) {
      setHistory({ status: "idle", items: [], error: null });
      return;
    }
    setHistory((prev) => ({ ...prev, status: "loading", error: null }));
    try {
      const data = await listInvestigations({ limit: 20 });
      const items = Array.isArray(data?.items) ? data.items : [];
      setHistory({ status: "ok", items, error: null });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleSessionExpired();
      }
      // Keep the real error for internal/debug state, but show a friendly message in the UI.
      const internalMessage = err instanceof ApiError ? err.message : "Could not load saved investigations.";
      setHistory({
        status: "error",
        items: [],
        error: "Saved investigation history is temporarily unavailable. Your current report is still viewable.",
        internalError: internalMessage,
      });
    }
  }

  useEffect(() => {
    let active = true;
    // Internal health check only (no system-status UI).
    getHealth()
      .then((data) => {
        if (active) setHealth({ status: "ok", data, error: null });
      })
      .catch((err) => {
        if (active) setHealth({ status: "error", data: null, error: err.message });
      });
    getMe()
      .then((data) => {
        if (!active) return;
        const signedIn = Boolean(data?.authenticated && data?.user);
        setCsrfToken(data?.csrf_token || "");
        setAuth({ status: "ok", user: signedIn ? data.user : null, csrf_token: data?.csrf_token || "" });
        loadHistory(signedIn);
      })
      .catch(() => {
        if (active) {
          setAuth({ status: "ok", user: null, csrf_token: "" });
          setHistory({ status: "idle", items: [], error: null });
        }
      });
    return () => {
      active = false;
    };
  }, []);

  function handleAuthenticated(data) {
    setCsrfToken(data?.csrf_token || "");
    setAuth({ status: "ok", user: data?.user || null, csrf_token: data?.csrf_token || "" });
    setOpenedSnapshot({ status: "idle", data: null, error: null, snapshotId: null });
    setComparison({ status: "idle", data: null, error: null });
    loadHistory(true);
  }

  async function handleLogout() {
    try {
      await logout();
    } catch {
      // Even if the request fails, clear local session state.
    }
    handleSessionExpired();
    setHistory({ status: "idle", items: [], error: null });
    setOpenedSnapshot({ status: "idle", data: null, error: null, snapshotId: null });
    setComparison({ status: "idle", data: null, error: null });
    setCompareSelection({ leftId: "", rightId: "" });
  }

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
    const normalizedKey = normalizedInvestigationKey(url);
    const inFlight = inFlightInvestigationsRef.current;
    // Block only duplicate in-progress requests for the same repository.
    if (inFlight.keys.has(normalizedKey)) {
      return;
    }
    const requestId = inFlight.latestRequestId + 1;
    inFlight.latestRequestId = requestId;
    inFlight.keys.add(normalizedKey);
    setView("workspace");
    // Opening a new case should start at the top of the workspace so the new
    // investigation is visible instead of the previous landing-page scroll position.
    if (typeof window !== "undefined" && typeof window.scrollTo === "function") {
      window.scrollTo(0, 0);
    }
    setInvestigation({ status: "loading", data: null, error: null });
    try {
      const data = await createInvestigation(url);
      if (inFlightInvestigationsRef.current.latestRequestId === requestId) {
        setInvestigation({ status: "ok", data, error: null });
      }
      // Refresh history after a completed investigation (saved or save-warning).
      loadHistory();
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "Could not investigate the repository.";
      if (inFlightInvestigationsRef.current.latestRequestId === requestId) {
        setInvestigation({ status: "error", data: null, error: message });
      }
    } finally {
      // Re-enable this repository after its request finishes so later snapshots can be created.
      inFlightInvestigationsRef.current.keys.delete(normalizedKey);
    }
  }

  async function handleOpenSnapshot(snapshotId) {
    if (openedSnapshot.status === "loading") {
      return;
    }
    setView("workspace");
    setOpenedSnapshot({ status: "loading", data: null, error: null, snapshotId });
    try {
      const data = await getInvestigationSnapshot(snapshotId);
      setOpenedSnapshot({ status: "ok", data, error: null, snapshotId });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleSessionExpired();
      }
      const message =
        err instanceof ApiError ? err.message : "Could not load the saved investigation.";
      setOpenedSnapshot({ status: "error", data: null, error: message, snapshotId });
    }
  }

  function handleCompareSelectionChange(side, value) {
    setCompareSelection((prev) => {
      const next = { ...prev, [side]: value };
      if (side === "leftId" && value && next.rightId) {
        const left = history.items.find((item) => String(item?.snapshot_id) === String(value));
        const right = history.items.find((item) => String(item?.snapshot_id) === String(next.rightId));
        if (left && right && snapshotRepoKey(left) !== snapshotRepoKey(right)) {
          next.rightId = "";
        }
      }
      return next;
    });
    setComparison((prev) => (prev.status === "idle" ? prev : { status: "idle", data: null, error: null }));
  }

  async function handleCompareSnapshots(event) {
    event.preventDefault();
    if (comparison.status === "loading") return;
    const left = history.items.find((item) => String(item?.snapshot_id) === String(compareSelection.leftId));
    const right = history.items.find((item) => String(item?.snapshot_id) === String(compareSelection.rightId));

    if (!compareSelection.leftId || !compareSelection.rightId) {
      setComparison({ status: "error", data: null, error: "Choose two saved snapshots to compare." });
      return;
    }
    if (String(compareSelection.leftId) === String(compareSelection.rightId)) {
      setComparison({ status: "error", data: null, error: "Choose two different snapshots to compare." });
      return;
    }
    if (!left || !right) {
      setComparison({ status: "error", data: null, error: "Selected snapshots could not be found in the loaded history." });
      return;
    }
    if (snapshotRepoKey(left) !== snapshotRepoKey(right)) {
      setComparison({ status: "error", data: null, error: "Snapshots must belong to the same repository." });
      return;
    }

    setComparison({ status: "loading", data: null, error: null });
    try {
      const data = await compareInvestigationSnapshots(compareSelection.leftId, compareSelection.rightId);
      setComparison({ status: "ok", data, error: null });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleSessionExpired();
      }
      const message = err instanceof ApiError ? err.message : "Could not compare the selected snapshots.";
      setComparison({ status: "error", data: null, error: message });
    }
  }

  const reportTarget = investigation.status === "ok" ? investigationTarget(investigation.data) : null;
  const reportTargetName =
    reportTarget && reportTarget.owner && reportTarget.repo
      ? `${reportTarget.owner}/${reportTarget.repo}`
      : "";
  const showsDifferentTarget =
    investigation.status === "ok" &&
      investigation.data &&
      url.trim() !== "" &&
      !isSameInvestigationTarget(url, investigation.data);

  const openedSnapshotOk = openedSnapshot.status === "ok";
  const openedReportRaw = openedSnapshotOk ? openedSnapshot.data?.report : null;
  const openedReport =
    openedReportRaw && typeof openedReportRaw === "object" && !Array.isArray(openedReportRaw)
      ? openedReportRaw
      : null;
  const openedSavedAt = openedSnapshotOk ? safeText(openedSnapshot.data?.saved_at) : "";
  const openedReportInvalid = openedSnapshotOk && !openedReport;
  const selectedLeftSnapshot = history.items.find((item) => String(item?.snapshot_id) === String(compareSelection.leftId)) || null;
  const selectedRightOptions = selectedLeftSnapshot
    ? history.items.filter((item) => snapshotRepoKey(item) === snapshotRepoKey(selectedLeftSnapshot))
    : history.items;
  const canCompareSnapshots = history.items.length >= 2;

  return (
    <div className="app">
      <div className="frame">
        <header className={`masthead ${view === "landing" ? "masthead-landing" : "masthead-workspace"}`}>
          <p className="kicker">Field kit / Public GitHub repositories</p>
          <div className="masthead-row">
            <div className="masthead-copy">
              <h1 className="wordmark">
                <span className="wordmark-the">The</span> Digital Archaeologist
              </h1>
              <p className="lede">
                A quiet investigation desk for inactive repositories. Read what can still be
                observed, keep evidence separate from assumptions, and avoid guessing why work stopped.
              </p>
              <div className="auth-status">
                {auth.user ? (
                  <>
                    <span>Signed in as <code>{safeText(auth.user.username)}</code></span>
                    <button type="button" className="auth-link" onClick={handleLogout} disabled={auth.status === "loading"}>
                      Sign out
                    </button>
                  </>
                ) : (
                  <span>Sign in to save and view your own investigations.</span>
                )}
              </div>
            </div>
            {view === "workspace" ? (
              <button type="button" className="btn-primary btn-secondary workspace-back" onClick={() => setView("landing")}>
                Back to investigation
              </button>
            ) : (
              <p className="masthead-folio" aria-hidden="true">Evidence journal</p>
            )}
          </div>
        </header>

        <main className={`grid ${view === "landing" ? "grid-landing" : "grid-workspace"}`}>
          {view === "landing" ? (
            <>
              <section className="panel panel-primary panel-landing case-file">
                <div className="panel-head case-file-head">
                  <p className="panel-index">01 / Open a case</p>
                  <h2>Start a repository investigation</h2>
                  <p className="panel-note">
                    Place a public GitHub repository on the desk. We will check the link, then gather the public evidence that is still visible.
                  </p>
                </div>

                <form className="url-form case-form" onSubmit={handleSubmit} noValidate>
                  <label className="field-label" htmlFor="repo-url">
                    Repository link
                  </label>
                  <div className="case-input-wrap">
                    <span className="case-input-mark" aria-hidden="true">Case file</span>
                    <div className="input-row case-input-row">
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
                        {validation.status === "loading" ? "Checking..." : "Check link"}
                      </button>
                    </div>
                  </div>
                  <p id="url-help" className="help case-help">
                    Public GitHub repositories only. Example: <code>{EXAMPLE_URL}</code>
                  </p>
                </form>

                <div className="result-area landing-result-area" aria-live="polite">
                  {validation.status === "idle" && (
                    <div className="placeholder case-placeholder">
                      <p className="placeholder-label">New case</p>
                      <p>
                        Check the link first if you want. When you are ready, open the investigation to see the evidence in a separate workspace.
                      </p>
                    </div>
                  )}

                  {validation.status === "loading" && (
                    <div className="placeholder case-placeholder">
                      <p className="placeholder-label">Checking link</p>
                      <p>Making sure this looks like a public GitHub repository link...</p>
                    </div>
                  )}

                  {validation.status === "error" && (
                    <div className="result result-error">
                      <p className="result-label">Link problem</p>
                      <p className="result-message">{validation.error}</p>
                    </div>
                  )}

                  {validation.status === "ok" && validation.data && (
                    <div className="result result-ok">
                      <div className="result-head">
                        <p className="result-label">Link ready for investigation</p>
                        <EvidenceTag type="fact" />
                      </div>
                      <dl className="evidence-list">
                        <div>
                          <dt>Repository link</dt>
                          <dd>
                            <a href={validation.data.normalized_url} target="_blank" rel="noreferrer">
                              {validation.data.normalized_url}
                            </a>
                          </dd>
                        </div>
                        <div>
                          <dt>Owner</dt>
                          <dd><code>{validation.data.owner}</code></dd>
                        </div>
                        <div>
                          <dt>Repository</dt>
                          <dd><code>{validation.data.repo}</code></dd>
                        </div>
                      </dl>
                      <p className="result-note">
                        <span className="note-mark">What this means:</span> The link format is valid. No repository
                        data has been collected yet.
                      </p>
                    </div>
                  )}
                </div>

                <div className="landing-run">
                  <div className="landing-actions">
                    <div className="case-actions">
                      <button
                        type="button"
                        className="btn-primary case-open-btn"
                        onClick={handleInvestigate}
                        disabled={duplicateInFlight}
                      >
                        {duplicateInFlight ? "Opening case..." : "Open investigation"}
                      </button>
                      <p className="help landing-help">
                        Opens a separate workspace for the report. Your saved investigations stay available.
                      </p>
                    </div>
                  </div>
                </div>
              </section>

              <aside className="panel panel-secondary landing-archive">
                <div className="panel-head compact-panel-head">
                  <p className="panel-index">02 / Case archive</p>
                  <h2>Return to saved investigations</h2>
                  <p className="panel-note">
                    Open a saved report or compare two saved reports in the workspace. No new GitHub data is collected when you open an archive copy.
                  </p>
                </div>

                <div className="archive-actions">
                  <button type="button" className="btn-primary btn-secondary" onClick={() => setView("workspace")}>
                    Open case archive
                  </button>
                  <p className="archive-meta">
                    {!auth.user && auth.status !== "loading"
                      ? "Sign in to save reports and open your archive."
                      : history.status === "ok"
                        ? `${history.items.length} saved report${history.items.length === 1 ? "" : "s"} available`
                        : history.status === "loading"
                          ? "Loading saved reports..."
                          : "Saved reports can be opened from the workspace."}
                  </p>
                </div>

                {!auth.user && auth.status !== "loading" && <AuthPanel onAuthenticated={handleAuthenticated} />}

                <div className="archive-preview">
                  <p className="archive-preview-label">Recent saved reports</p>
                  {auth.user && history.status === "ok" && history.items.length > 0 ? (
                    <ul className="archive-preview-list">
                      {history.items.slice(0, 3).map((item) => (
                        <li key={String(item?.snapshot_id)} className="archive-preview-item">
                          <span className="archive-preview-name">{displayRepoName(item)}</span>
                          <span className="archive-preview-date">Saved {formatSavedDate(item?.created_at || item?.saved_at)}</span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="archive-preview-empty">
                      {!auth.user && auth.status !== "loading"
                        ? "Sign in to see your saved reports."
                        : history.status === "loading"
                          ? "Checking the archive..."
                          : "No saved reports yet. Your first investigation can create one."}
                    </p>
                  )}
                </div>
              </aside>
            </>
          ) : (
            <>
              <section className="panel panel-primary panel-workspace">
                <div className="workspace-topbar">
                  <div>
                    <p className="panel-index">Case workspace</p>
                    <p className="workspace-topbar-note">
                      Current investigation, saved reports, and comparisons stay available while you move around.
                    </p>
                  </div>
                  <p className="workspace-target-note">
                    {reportTargetName ? <>Current case: <code>{reportTargetName}</code></> : "No active repository case yet"}
                  </p>
                </div>

                <nav className="chapter-nav" aria-label="Workspace sections">
                  <button type="button" className="chapter-link" onClick={() => scrollToSection("findings-section")}>
                    01 / Findings
                  </button>
                  <button type="button" className="chapter-link" onClick={() => scrollToSection("saved-section")}>
                    02 / Saved reports
                  </button>
                  <button type="button" className="chapter-link" onClick={() => scrollToSection("comparison-section")}>
                    03 / Comparison
                  </button>
                </nav>

                <div className="workspace-section" id="findings-section">
                  <div className="workspace-spread">
                    <div className="workspace-lead">
                      <div className="panel-head workspace-head">
                        <p className="panel-index">01 / Investigation findings</p>
                        <h2>Evidence on the desk</h2>
                        <p className="panel-note">
                          Start with the plain-English summary, then open the sections that matter. Technical evidence stays available, but it does not lead.
                        </p>
                      </div>
                    </div>

                    <div className="workspace-evidence">
                      <div className="result-area" aria-live="polite">
                    {investigation.status === "idle" && (
                      <div className="placeholder">
                        <p className="placeholder-label">No investigation yet</p>
                        <p>
                          Start from the investigation screen to collect public information from GitHub.
                          You can still open saved reports and comparisons below.
                        </p>
                      </div>
                    )}

                    {investigation.status === "loading" && (
                      <div className="placeholder">
                        <p className="placeholder-label">Collecting information</p>
                        <p>Gathering public information from GitHub. This may take a moment...</p>
                      </div>
                    )}

                    {investigation.status === "error" && (
                      <div className="result result-error">
                        <p className="result-label">Could not investigate</p>
                        <p className="result-message">{investigation.error}</p>
                      </div>
                    )}

                    {investigation.status === "ok" && investigation.data && (
                      <>
                        {showsDifferentTarget && (
                          <p className="result-note assessment-stale-note">
                            <span className="note-mark">Different link:</span> The link on the investigation screen is different from
                            the repository shown below
                            {reportTargetName ? ` (${reportTargetName})` : ""}. Go back and choose "Open investigation" if you want to check the new link.
                          </p>
                        )}
                        {investigation.data.saved === false && (
                          <p className="result-note assessment-stale-note">
                            <span className="note-mark">Not saved:</span>{" "}
                            {safeText(investigation.data.save_warning) || "This report is shown below, but it was not saved to history."}
                          </p>
                        )}
                        {investigation.data.saved === true && (
                          <p className="result-note">
                            <span className="note-mark">Saved:</span> This report was saved to history (saved copy #
                            {safeText(String(investigation.data.snapshot_id ?? "")) || "?"}).
                          </p>
                        )}
                        <p className="report-mode-label">
                          <span className="etag etag-indicator">Latest check</span>
                          <span className="report-mode-text">This report was just collected from GitHub for the link above.</span>
                        </p>
                        <AssessmentView evidence={investigation.data} />
                      </>
                    )}
                      </div>
                    </div>
                  </div>
                </div>

                <div className="assessment-run workspace-saved" id="saved-section">
                  <div className="panel-head saved-head">
                    <div>
                      <p className="panel-index">02 / Saved reports</p>
                      <h2>Open a saved report</h2>
                      <p className="panel-note">
                        Saved reports are kept so you can review them later. Opening one shows the saved
                        report exactly as it was stored. It does not collect new information from GitHub.
                      </p>
                    </div>
                    <div className="history-actions">
                    {auth.user && (
                      <button
                        type="button"
                        className="btn-primary btn-secondary"
                        onClick={() => loadHistory(true)}
                        disabled={history.status === "loading"}
                      >
                        {history.status === "loading" ? "Refreshing..." : "Refresh history"}
                      </button>
                    )}
                    </div>
                  </div>

                  <div className="result-area" aria-live="polite">
                    {!auth.user ? (
                      <div className="auth-gate">
                        <p className="panel-note">
                          Sign in to save investigations, open your own saved reports, and compare them.
                          Anonymous investigations still work without an account.
                        </p>
                        {auth.status !== "loading" && <AuthPanel onAuthenticated={handleAuthenticated} />}
                      </div>
                    ) : (
                      <>
                    {history.status === "loading" && (
                      <div className="placeholder">
                        <p className="placeholder-label">Loading saved reports</p>
                        <p>Loading your saved reports...</p>
                      </div>
                    )}

                    {history.status === "error" && (
                      <div className="result result-error">
                        <p className="result-label">Could not load saved reports</p>
                        <p className="result-message">{history.error}</p>
                      </div>
                    )}

                    {history.status === "ok" && history.items.length === 0 && (
                      <div className="placeholder">
                        <p className="placeholder-label">No saved reports yet</p>
                        <p>Investigate a repository to save your first report.</p>
                      </div>
                    )}

                    {history.status === "ok" && history.items.length > 0 && (
                      <>
                        <div className="compare-block" id="comparison-section">
                          <p className="panel-index">Compare saved reports</p>
                          <p className="help compare-help">
                            Choose two saved reports for the same repository to see what changed between them.
                            This comparison uses only the saved reports.
                          </p>
                          <form className="compare-form" onSubmit={handleCompareSnapshots}>
                            <label className="compare-field">
                              <span className="field-label">First saved report</span>
                              <select
                                className="compare-select"
                                value={compareSelection.leftId}
                                onChange={(e) => handleCompareSelectionChange("leftId", e.target.value)}
                                disabled={comparison.status === "loading" || !canCompareSnapshots}
                              >
                                <option value="">Choose a saved report</option>
                                {history.items.map((item) => {
                                  const id = String(item?.snapshot_id ?? "");
                                  return (
                                    <option key={`left-${id}`} value={id}>
                                      {displayRepoName(item)} — {formatSavedDate(item?.created_at || item?.saved_at)} (Snapshot #{id})
                                    </option>
                                  );
                                })}
                              </select>
                            </label>
                            <label className="compare-field">
                              <span className="field-label">Second saved report</span>
                              <select
                                className="compare-select"
                                value={compareSelection.rightId}
                                onChange={(e) => handleCompareSelectionChange("rightId", e.target.value)}
                                disabled={comparison.status === "loading" || !canCompareSnapshots}
                              >
                                <option value="">Choose a saved report</option>
                                {selectedRightOptions.map((item) => {
                                  const id = String(item?.snapshot_id ?? "");
                                  return (
                                    <option key={`right-${id}`} value={id}>
                                      {displayRepoName(item)} — {formatSavedDate(item?.created_at || item?.saved_at)} (Snapshot #{id})
                                    </option>
                                  );
                                })}
                              </select>
                            </label>
                            <div className="compare-actions">
                              <button
                                type="submit"
                                className="btn-primary"
                                disabled={comparison.status === "loading" || !canCompareSnapshots}
                              >
                                {comparison.status === "loading" ? "Comparing..." : "Compare reports"}
                              </button>
                            </div>
                          </form>
                          {!canCompareSnapshots && (
                            <p className="result-note">Save at least two reports before comparing.</p>
                          )}
                          {selectedLeftSnapshot && (
                            <p className="result-note">
                              The second list shows saved reports for the same repository ({safeText(selectedLeftSnapshot.repo_owner)}/{safeText(selectedLeftSnapshot.repo_name)}).
                            </p>
                          )}
                        </div>

                        <div className="archive-register">
                          <div className="archive-register-head" aria-hidden="true">
                            <span>Repository</span>
                            <span>Saved copy</span>
                            <span>Saved on</span>
                            <span>Repository link</span>
                            <span>Action</span>
                          </div>
                          <ul className="history-list">
                          {history.items.map((item) => {
                            const id = item?.snapshot_id;
                            const isOpen = openedSnapshot.status === "ok" && Number(openedSnapshot.snapshotId) === Number(id);
                            const isOpening = openedSnapshot.status === "loading" && Number(openedSnapshot.snapshotId) === Number(id);
                            return (
                              <li key={String(id)} className="history-item">
                                <div className="history-item-main">
                                  <p className="history-repo">{displayRepoName(item)}</p>
                                  <dl className="history-meta">
                                    <div>
                                      <dt>Saved copy</dt>
                                      <dd>#{String(id)}</dd>
                                    </div>
                                    <div>
                                      <dt>Saved on</dt>
                                      <dd>{formatSavedDate(item?.created_at || item?.saved_at)}</dd>
                                    </div>
                                    <div>
                                      <dt>Repository link</dt>
                                      <dd className="mono">{safeText(item?.repo_url) || "Not available"}</dd>
                                    </div>
                                  </dl>
                                </div>
                                <div className="history-item-actions">
                                  <button
                                    type="button"
                                    className="btn-primary btn-secondary"
                                    onClick={() => handleOpenSnapshot(id)}
                                    disabled={isOpening}
                                  >
                                    {isOpening ? "Opening..." : isOpen ? "Opened" : "Open report"}
                                  </button>
                                </div>
                              </li>
                            );
                          })}
                          </ul>
                        </div>
                      </>
                    )}

                    {openedSnapshot.status === "loading" && (
                      <div className="placeholder">
                        <p className="placeholder-label">Opening saved report</p>
                        <p>Loading the saved report...</p>
                      </div>
                    )}

                    {openedSnapshot.status === "error" && (
                      <div className="result result-error">
                        <p className="result-label">Could not open saved report</p>
                        <p className="result-message">{openedSnapshot.error}</p>
                      </div>
                    )}

                    {openedSnapshot.status === "ok" && openedReport && (
                      <div className="history-opened">
                        <p className="report-mode-label">
                          <span className="etag etag-fact">Saved report</span>
                          <span className="report-mode-text">
                            Showing saved report <code>#{String(openedSnapshot.data?.snapshot_id ?? openedSnapshot.snapshotId ?? "?")}</code>
                            {openedSavedAt ? ` (saved ${formatSavedDate(openedSavedAt)})` : ""}. This is a saved copy, not a new check.
                          </span>
                        </p>
                        <AssessmentView evidence={openedReport} />
                      </div>
                    )}
                    {openedReportInvalid && (
                      <div className="result result-error">
                        <p className="result-label">Saved report unavailable</p>
                        <p className="result-message">
                          This saved report could not be shown because its saved data is missing or invalid.
                        </p>
                      </div>
                    )}

                    {comparison.status === "loading" && (
                      <div className="placeholder">
                        <p className="placeholder-label">Comparing saved reports</p>
                        <p>Comparing the two saved reports...</p>
                      </div>
                    )}

                    {comparison.status === "error" && (
                      <div className="result result-error">
                        <p className="result-label">Could not compare reports</p>
                        <p className="result-message">{comparison.error}</p>
                      </div>
                    )}

                    {comparison.status === "ok" && comparison.data && (
                      <div className="compare-result">
                        <p className="report-mode-label">
                          <span className="etag etag-assumption">Report comparison</span>
                          <span className="report-mode-text">
                            Comparing saved reports for <code>{safeText(comparison.data?.repository?.identity) || "selected repository"}</code>. This shows what changed in the saved information only.
                          </span>
                        </p>
                        <div className="compare-summary">
                          <div><dt>Changed</dt><dd>{comparison.data?.summary?.changed ?? 0}</dd></div>
                          <div><dt>No change</dt><dd>{comparison.data?.summary?.unchanged ?? 0}</dd></div>
                          <div><dt>Not available</dt><dd>{comparison.data?.summary?.not_recorded ?? 0}</dd></div>
                        </div>
                        <p className="result-note">
                          <span className="note-mark">First report:</span> #{String(comparison.data?.left_snapshot?.snapshot_id ?? "?")}{" "}
                          <span className="note-mark">Second report:</span> #{String(comparison.data?.right_snapshot?.snapshot_id ?? "?")}
                        </p>
                        <div className="compare-column-head" aria-hidden="true">
                          <span className="compare-column-status">Status</span>
                          <span className="compare-column-field">Field</span>
                          <span>First report (#{String(comparison.data?.left_snapshot?.snapshot_id ?? "?")})</span>
                          <span>Second report (#{String(comparison.data?.right_snapshot?.snapshot_id ?? "?")})</span>
                        </div>
                        <ul className="compare-list">
                          {Array.isArray(comparison.data?.comparisons) && comparison.data.comparisons.map((row) => {
                            const status = safeText(row?.status) || "not_recorded";
                            const statusLabel = status === "changed" ? "Changed" : status === "unchanged" ? "No change" : "Not available";
                            return (
                              <li key={safeText(row?.field_id) || `${safeText(row?.label)}-${statusLabel}`} className={`compare-row compare-row-${status}`}>
                                <div className="compare-row-head">
                                  <p className="compare-field-label">{safeText(row?.label) || safeText(row?.field_id) || "Field"}</p>
                                  <span className={`compare-status compare-status-${status}`}>{statusLabel}</span>
                                </div>
                                <div className="compare-row-grid">
                                  <div>
                                    <p className="compare-side-label">First report (#{String(comparison.data?.left_snapshot?.snapshot_id ?? "?")})</p>
                                    <CompareValue side={row?.left} />
                                  </div>
                                  <div>
                                    <p className="compare-side-label">Second report (#{String(comparison.data?.right_snapshot?.snapshot_id ?? "?")})</p>
                                    <CompareValue side={row?.right} />
                                  </div>
                                </div>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    )}
                      </>
                    )}
                  </div>
                </div>
              </section>

              <aside className="panel panel-secondary workspace-aside">
                <div className="panel-head compact-panel-head">
                  <p className="panel-index">03 / Reading guide</p>
                  <h2>How to read this case</h2>
                  <p className="panel-note">
                    Use the summary first. Open technical details only when you need the underlying evidence.
                  </p>
                </div>

                <div className="workspace-guide">
                  <p className="guide-step"><span className="guide-step-mark">1</span><span><strong>Start with the summary.</strong> It uses the evidence already collected for this case.</span></p>
                  <p className="guide-step"><span className="guide-step-mark">2</span><span><strong>Open the detail sections.</strong> Facts, signs, assumptions, and limits are kept separate.</span></p>
                  <p className="guide-step"><span className="guide-step-mark">3</span><span><strong>Use saved reports for comparison.</strong> Comparisons only show what changed between saved copies.</span></p>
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
                    This tool does not claim to know why maintainers stopped work. It reports what can be observed.
                  </p>
                </div>
              </aside>
            </>
          )}
        </main>

        <footer className="footer">
          <span>Digital Archaeologist</span>
          <span className="footer-sep" aria-hidden="true">/</span>
          <span className="footer-note">Evidence only. No scores, no rankings, no conclusions.</span>
        </footer>
      </div>
    </div>
  );
}
