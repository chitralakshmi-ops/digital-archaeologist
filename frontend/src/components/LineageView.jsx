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

function formatIsoDate(value) {
  const text = safeText(value).trim();
  if (!isValidIsoTimestamp(text)) return "Not available";
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
  const hasTime = /T|\s\d{2}:/.test(text);
  if (!hasTime) {
    return date.toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric", timeZone: "UTC" });
  }
  return date.toLocaleString("en-US", {
    year: "numeric",
    month: "long",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "UTC",
    timeZoneName: "short",
  });
}

function archivedLabel(value) {
  if (value === true) return "Yes";
  if (value === false) return "No";
  return "Not available";
}

function SourceRef({ label, url }) {
  const safeUrl = safeText(url);
  if (!safeUrl) return null;
  return (
    <div className="assessment-refs-block">
      <span className="assessment-refs-label">GitHub source</span>
      <ul className="assessment-refs">
        <li>
          <code>{label}</code>
          <span className="assessment-ref-source">
            <span className="assessment-refs-sep">Link: </span>
            {isSafeSourceUrl(safeUrl) ? (
              <a href={safeUrl} target="_blank" rel="noreferrer">
                {safeUrl}
              </a>
            ) : (
              <span className="mono">{safeUrl}</span>
            )}
          </span>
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
    ? "Information not available"
    : hasUnrecognizedStatus
      ? "Status unclear"
      : `${items.length} found`;

  return (
    <section className="assessment-section lineage-section" aria-label="Fork lineage">
      <div className="assessment-section-head">
        <h3 className="assessment-section-title">Direct fork lineage</h3>
        <span className="assessment-section-count">{statusLabel}</span>
      </div>

      <p className="lineage-note">
        Public forks we found on GitHub (limited to the first 2 pages, up to 30 forks per page, newest first).
        This section only shows what was directly found.
      </p>

      {hasUnavailable ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">Fork information not available:</span>{" "}
            We could not collect fork information for this repository.
          </p>
          <p className="assessment-notice-label">
            <span className="note-mark">Why:</span> {reasonLabel(forks.reason)}
          </p>
        </div>
      ) : null}

      {hasUnrecognizedStatus ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">Fork information status unclear:</span>{" "}
            The fork information status was not recognized. Any records found are shown below.
          </p>
        </div>
      ) : null}

      {forks.truncated ? (
        <div className="assessment-notice lineage-notice">
          <p className="assessment-notice-text">
            <span className="note-mark">More forks may exist:</span>{" "}
            We only checked the first {forks.pagesFetched !== null ? forks.pagesFetched : "few"} page{forks.pagesFetched === 1 ? "" : "s"} of forks.
            Only the forks shown here were collected.
          </p>
        </div>
      ) : null}

      {forks.status === "ok" ? (
        <p className="lineage-summary">
          <span className="assessment-sub-label">Public forks found</span>
          <span className="lineage-summary-value">{items.length}</span>
        </p>
      ) : null}

      {items.length > 0 ? (
        (() => {
          const visibleCount = 3;
          const visibleItems = items.slice(0, visibleCount);
          const hiddenItems = items.slice(visibleCount);
          const renderForkItem = (rawItem, index) => {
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
                    <dt>Created on</dt>
                    {(() => {
                      const raw = safeText(item.created_at).trim();
                      const shown = formatIsoDate(item.created_at);
                      const title = shown !== "Not available" ? raw : "";
                      return <dd className="lineage-date" title={title || undefined}>{shown}</dd>;
                    })()}
                  </div>
                  <div className="lineage-field">
                    <dt>Last code update</dt>
                    {(() => {
                      const raw = safeText(item.pushed_at).trim();
                      const shown = formatIsoDate(item.pushed_at);
                      const title = shown !== "Not available" ? raw : "";
                      return <dd className="lineage-date" title={title || undefined}>{shown}</dd>;
                    })()}
                  </div>
                  <div className="lineage-field">
                    <dt>Archived</dt>
                    <dd>{archivedLabel(item.archived)}</dd>
                  </div>
                </dl>
                {sourceApiUrl ? (
                  <details className="lineage-item-source-details">
                    <summary className="assessment-sub-label">Technical source link</summary>
                    <p className="lineage-item-source">
                      {showSourceLink ? (
                        <a href={sourceApiUrl} target="_blank" rel="noreferrer">
                          {sourceApiUrl}
                        </a>
                      ) : (
                        <span className="mono">{sourceApiUrl}</span>
                      )}
                    </p>
                  </details>
                ) : null}
                {!showLink && url ? (
                  <p className="lineage-item-source">
                    <span className="assessment-sub-label">Repository link (not clickable)</span>
                    <span className="mono">{url}</span>
                  </p>
                ) : null}
              </li>
            );
          };

          return (
            <>
              <ul className="lineage-list">
                {visibleItems.map((item, index) => renderForkItem(item, index))}
              </ul>
              {hiddenItems.length > 0 ? (
                <details className="lineage-more">
                  <summary className="lineage-more-summary">Show {hiddenItems.length} more fork{hiddenItems.length === 1 ? "" : "s"}</summary>
                  <ul className="lineage-list lineage-list-more">
                    {hiddenItems.map((item, index) => renderForkItem(item, visibleCount + index))}
                  </ul>
                </details>
              ) : null}
            </>
          );
        })()
      ) : forks.status === "ok" ? (
        <p className="lineage-empty">No public forks were found in the information we collected.</p>
      ) : null}

      <SourceRef label="forks.source_api_url" url={forks.sourceApiUrl} />
    </section>
  );
}
