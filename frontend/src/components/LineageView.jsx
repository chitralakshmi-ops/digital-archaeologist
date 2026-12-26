import {
  isSafeRepoUrl,
  isSafeSourceUrl,
  safeList,
  safeText,
} from "./assessmentData.js";

/** Static, human-readable labels for recognized unavailable reason codes.
 * Unknown codes never appear in the UI; they get a neutral fallback instead.
 */
const REASON_LABELS = {
  computing: "GitHub was computing statistics at collection time",
  github_conflict: "GitHub returned a conflict response (HTTP 409)",
  not_found: "GitHub returned HTTP 404 for this resource",
  unexpected_response: "GitHub returned an unexpected response shape",
  invalid_response: "GitHub returned malformed data",
  github_timeout: "GitHub did not respond in time",
  github_unavailable: "GitHub could not be read for this section",
  github_rate_limit: "GitHub rate limiting prevented reading this section",
  unsupported_encoding: "The README encoding was not supported",
  invalid_content: "The README content could not be decoded",
};

const UNKNOWN_REASON_LABEL = "Direct fork evidence was unavailable";

function reasonLabel(value) {
  return Object.prototype.hasOwnProperty.call(REASON_LABELS, value)
    ? REASON_LABELS[value]
    : UNKNOWN_REASON_LABEL;
}

/** Validate ISO-8601 timestamps (date-only or date-time, with Z or ±HH /
 * ±HH:MM / ±HH:MM:SS / ±HHMM / ±HHMMSS offsets), mirroring the backend's
 * parsed timestamp convention without accepting arbitrary strings as dates.
 */
function isValidIsoTimestamp(value) {
  const text = safeText(value).trim();
  // Offset forms: Z/z, ±HH, ±HH:MM, ±HH:MM:SS, ±HHMM, ±HHMMSS.
  const match = /^(\d{4})-(\d{2})-(\d{2})(?:[Tt ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?(?:[Zz]|([+-])(\d{2})(?::(\d{2})(?::(\d{2}))?|(\d{2})(?:(\d{2}))?)?)?)?$/.exec(text);
  if (!match) {
    return false;
  }
  const [
    , yearText, monthText, dayText,
    hourText, minuteText, secondText, ,
    sign, offsetHourText,
    colonOffsetMinuteText, colonOffsetSecondText,
    compactOffsetMinuteText, compactOffsetSecondText,
  ] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  if (year < 1 || month < 1 || month > 12) {
    return false;
  }
  const daysProbe = new Date(0);
  daysProbe.setUTCFullYear(year, month, 0);
  if (day < 1 || day > daysProbe.getUTCDate()) {
    return false;
  }
  if (hourText !== undefined && (
    Number(hourText) > 23 ||
    Number(minuteText) > 59 ||
    (secondText !== undefined && Number(secondText) > 59)
  )) {
    return false;
  }
  const offsetMinuteText = colonOffsetMinuteText ?? compactOffsetMinuteText;
  const offsetSecondText = colonOffsetSecondText ?? compactOffsetSecondText;
  if (sign && (
    Number(offsetHourText) > 23 ||
    (offsetMinuteText !== undefined && Number(offsetMinuteText) > 59) ||
    (offsetSecondText !== undefined && Number(offsetSecondText) > 59)
  )) {
    return false;
  }
  return true;
}

function safeForkSection(evidence) {
  const forks =
    evidence && typeof evidence.forks === "object" && evidence.forks !== null
      ? evidence.forks
      : null;
  if (!forks) {
    return null;
  }
  return {
    status: safeText(forks.status),
    reason: safeText(forks.reason),
    truncated: forks.truncated === true,
    pagesFetched:
      typeof forks.pages_fetched === "number" && Number.isInteger(forks.pages_fetched) && forks.pages_fetched >= 0
        ? forks.pages_fetched
        : null,
    sourceApiUrl: safeText(forks.source_api_url),
    items: safeList(forks.items),
  };
}

function repoDisplayName(item) {
  const fullName = safeText(item.full_name).trim();
  if (fullName) return fullName;
  const owner = safeText(item.owner).trim();
  const repo = safeText(item.repo).trim();
  if (owner && repo) return `${owner}/${repo}`;
  if (repo) return repo;
  if (owner) return owner;
  return "Unnamed fork record";
}

function displayDate(value) {
  const text = safeText(value).trim();
  return isValidIsoTimestamp(text) ? text : "Not recorded";
}

function archivedLabel(value) {
  if (value === true) return "true";
  if (value === false) return "false";
  return "Not recorded";
}

function SourceRef({ label, url }) {
  const safeUrl = safeText(url);
  if (!safeUrl) return null;
  return (
    <div className="assessment-refs-block">
      <span className="assessment-refs-label">Evidence source</span>
      <ul className="assessment-refs">
        <li>
          <code>{label}</code>
          <span className="assessment-refs-sep" aria-hidden="true"> {"·"} </span>
          {isSafeSourceUrl(safeUrl) ? (
            <a href={safeUrl} target="_blank" rel="noreferrer">
              {safeUrl}
            </a>
          ) : (
            <span className="mono">{safeUrl}</span>
          )}
        </li>
      </ul>
    </div>
  );
}

/** Compact, evidence-only view of direct fork lineage records.
 *
 * Renders only collected fork fields and collection metadata. It does not
 * rank forks, infer activity, or describe forks as successors/candidates.
 */
export default function LineageView({ evidence }) {
  const forks = safeForkSection(evidence);
  if (!forks) {
    return null;
  }

  const items = forks.status === "ok"
    ? forks.items.filter((item) => item && typeof item === "object")
    : [];
  const hasUnavailable = forks.status === "unavailable";
  const hasUnrecognizedStatus = forks.status !== "ok" && forks.status !== "unavailable";
  const statusLabel = hasUnavailable
    ? "status unavailable"
    : hasUnrecognizedStatus
      ? "status not recognized"
      : `${items.length} collected`;

  return (
    <section className="assessment-section lineage-section" aria-label="Fork lineage">
      <div className="assessment-section-head">
        <h3 className="assessment-section-title">Direct fork lineage</h3>
        <span className="assessment-section-count">{statusLabel}</span>
      </div>

      <p className="lineage-note">
        Direct public forks collected from GitHub (bounded to 2 pages x 30 records, newest first).
        This section reports observable fork records only.
      </p>

      {hasUnavailable ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">Fork evidence unavailable:</span>{" "}
            Direct fork evidence could not be collected.
          </p>
          <p className="assessment-notice-label">
            <span className="note-mark">Reason:</span> <code>{reasonLabel(forks.reason)}</code>
          </p>
        </div>
      ) : null}

      {hasUnrecognizedStatus ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">Fork evidence status:</span>
            {" "}Direct fork evidence status is not recognized; records are shown only when present.
          </p>
        </div>
      ) : null}

      {forks.truncated ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">Truncated collection:</span>
            {" "}Direct fork collection was truncated
            {forks.pagesFetched !== null ? ` after ${forks.pagesFetched} page(s)` : ""}.
            Only collected records are shown.
          </p>
        </div>
      ) : null}

      {forks.status === "ok" ? (
        <p className="lineage-summary">
          <span className="assessment-sub-label">Direct forks collected</span>
          <span className="lineage-summary-value">{items.length}</span>
        </p>
      ) : null}

      {items.length > 0 ? (
        <ul className="lineage-list">
          {items.map((rawItem, index) => {
            const item = rawItem && typeof rawItem === "object" ? rawItem : {};
            const name = repoDisplayName(item);
            const url = safeText(item.url).trim();
            const showLink = isSafeRepoUrl(url);
            const sourceApiUrl = safeText(item.source_api_url).trim();
            const showSourceLink = isSafeSourceUrl(sourceApiUrl);
            return (
              <li className="lineage-item" key={`${safeText(item.full_name)}-${safeText(item.owner)}-${index}`}>
                <div className="lineage-item-head">
                  <span className="assessment-sub-label">Fork repository</span>
                  {showLink ? (
                    <a className="lineage-repo-link" href={url} target="_blank" rel="noreferrer">
                      {name}
                    </a>
                  ) : (
                    <span className="lineage-repo-name">{name}</span>
                  )}
                </div>
                <dl className="lineage-fields">
                  <div className="lineage-field">
                    <dt>Created</dt>
                    <dd>{displayDate(item.created_at)}</dd>
                  </div>
                  <div className="lineage-field">
                    <dt>Last pushed</dt>
                    <dd>{displayDate(item.pushed_at)}</dd>
                  </div>
                  <div className="lineage-field">
                    <dt>Archived</dt>
                    <dd>{archivedLabel(item.archived)}</dd>
                  </div>
                </dl>
                {sourceApiUrl ? (
                  <p className="lineage-item-source">
                    <span className="assessment-sub-label">Fork source</span>
                    {showSourceLink ? (
                      <a href={sourceApiUrl} target="_blank" rel="noreferrer">
                        {sourceApiUrl}
                      </a>
                    ) : (
                      <span className="mono">{sourceApiUrl}</span>
                    )}
                  </p>
                ) : null}
                {!showLink && url ? (
                  <p className="lineage-item-source">
                    <span className="assessment-sub-label">Repository URL (not linked)</span>
                    <span className="mono">{url}</span>
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : forks.status === "ok" ? (
        <p className="lineage-empty">No direct fork records were collected.</p>
      ) : null}

      <SourceRef label="forks.source_api_url" url={forks.sourceApiUrl} />
    </section>
  );
}
