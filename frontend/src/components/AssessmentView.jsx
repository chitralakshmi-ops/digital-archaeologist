import {
  investigationTarget,
  isSafeRepoUrl,
  isSafeSourceUrl,
  partialNotice,
  rawEvidence,
  safeList,
  safeRefs,
  safeText,
  visibleLimitations,
} from "./assessmentData.js";
import LineageView from "./LineageView.jsx";

const TAG_LABELS = {
  fact: "Verified fact",
  indicator: "Indicator",
  assumption: "Assumption",
  limitation: "Limitation",
};

function CategoryTag({ type }) {
  return <span className={`etag etag-${type}`}>{TAG_LABELS[type] || type}</span>;
}

function formatDisplayDate(value) {
  const text = safeText(value).trim();
  if (!text) return "";
  const date = new Date(text);
  if (Number.isNaN(date.getTime())) return text;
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

function buildPlainObservations(evidence, notice) {
  const repo = evidence && typeof evidence.repository === "object" && evidence.repository !== null ? evidence.repository : {};
  const readme = evidence && typeof evidence.readme === "object" && evidence.readme !== null ? evidence.readme : null;
  const languages = evidence && typeof evidence.languages === "object" && evidence.languages !== null ? evidence.languages : null;
  const activity = evidence && typeof evidence.activity === "object" && evidence.activity !== null ? evidence.activity : {};
  const forks = evidence && typeof evidence.forks === "object" && evidence.forks !== null ? evidence.forks : null;

  const observations = [];

  const owner = safeText(repo.owner).trim();
  const name = safeText(repo.repo).trim();
  if (owner && name) {
    observations.push(`This report is based on public GitHub information collected for ${owner}/${name}.`);
  } else {
    observations.push("This report is based on public GitHub information collected for the repository you investigated.");
  }

  if (repo.archived === true) {
    observations.push("GitHub's public record shows this repository is marked as archived.");
  } else if (repo.archived === false) {
    observations.push("GitHub's public record does not show this repository as archived.");
  }
  if (repo.disabled === true) {
    observations.push("GitHub's public record shows this repository is marked as disabled.");
  } else if (repo.disabled === false) {
    observations.push("GitHub's public record does not show this repository as disabled.");
  }

  if (readme) {
    if (readme.present === true) {
      observations.push("A README file was found in the public repository information that was collected.");
    } else if (readme.present === false) {
      observations.push("No README file was found in the public repository information that was collected.");
    }
  }

  if (languages && languages.available === true && languages.bytes_by_language && typeof languages.bytes_by_language === "object" && !Array.isArray(languages.bytes_by_language)) {
    const names = Object.keys(languages.bytes_by_language).filter((k) => typeof k === "string" && k.trim());
    if (names.length > 0) {
      const shown = names.slice(0, 3);
      const extra = names.length - shown.length;
      observations.push(`GitHub listed programming languages for this repository${extra > 0 ? ` (including ${shown.join(", ")} and ${extra} more)` : ` (${shown.join(", ")})`}.`);
    }
  }

  const activitySpecs = [
    ["commits", "commit record", "commit records"],
    ["issues", "issue record", "issue records"],
    ["pull_requests", "pull request record", "pull request records"],
    ["releases", "release record", "release records"],
    ["tags", "tag record", "tag records"],
    ["contributors", "contributor record", "contributor records"],
  ];
  for (const [key, singular, pluralWord] of activitySpecs) {
    const section = activity[key];
    if (!section || typeof section !== "object" || !Array.isArray(section.items)) continue;
    const n = section.items.length;
    if (n > 0) {
      observations.push(`The collected sample includes ${n} ${n === 1 ? singular : pluralWord}; this is only the sample that was collected, not a full history.`);
      break;
    }
  }

  if (forks) {
    if (forks.status === "ok" && Array.isArray(forks.items)) {
      const n = forks.items.length;
      observations.push(n > 0
        ? `The collected sample includes ${n} public fork ${n === 1 ? "record" : "records"}${forks.truncated ? " (more may exist beyond the collected pages)" : ""}.`
        : "No public fork records were found in the collected sample.");
    } else if (forks.status === "unavailable") {
      observations.push("Public fork information could not be collected for this report.");
    }
  }

  if (notice && (notice.partial || (Array.isArray(notice.sections) && notice.sections.length > 0))) {
    observations.push("Some information could not be collected, so this report may be incomplete. See the limits section for details.");
  }

  return observations.slice(0, 6);
}

function EvidenceRefs({ refs }) {
  const items = safeRefs(refs);
  if (items.length === 0) {
    return null;
  }
  return (
    <details className="assessment-refs-block assessment-refs-details">
      <summary className="assessment-refs-label">Technical evidence ({items.length} source{items.length === 1 ? "" : "s"})</summary>
      <ul className="assessment-refs">
        {items.map((ref, index) => {
          const url = safeText(ref.source_api_url);
          return (
            <li key={`${ref.field_path}-${index}`}>
              <code className="assessment-ref-field">{ref.field_path}</code>
              {url ? (
                <span className="assessment-ref-source">
                  <span className="assessment-refs-sep">GitHub source: </span>
                  {isSafeSourceUrl(url) ? (
                    <a href={url} target="_blank" rel="noreferrer">
                      {url}
                    </a>
                  ) : (
                    <span className="mono">{url}</span>
                  )}
                </span>
              ) : null}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

function StatementList({ label, items }) {
  const values = safeList(items).map(safeText).filter(Boolean);
  if (values.length === 0) {
    return null;
  }
  return (
    <div className="assessment-sub">
      <span className="assessment-sub-label">{label}</span>
      <ul className="assessment-sub-list">
        {values.map((value, index) => (
          <li key={index}>{value}</li>
        ))}
      </ul>
    </div>
  );
}

function AssessmentItem({ type, item }) {
  if (!item || typeof item !== "object") {
    return null;
  }
  const id = safeText(item.id);
  return (
    <li className="assessment-item">
      <div className="assessment-item-head">
        <CategoryTag type={type} />
        {id ? <code className="assessment-item-id">{id}</code> : null}
      </div>
      <p className="assessment-item-text">{safeText(item.statement)}</p>
      {safeText(item.uncertainty) ? (
        <p className="assessment-uncertainty">{safeText(item.uncertainty)}</p>
      ) : null}
      <EvidenceRefs refs={item.evidence_refs} />
      <StatementList label="Limitations" items={item.limitations} />
      <StatementList label="Other possible explanations" items={item.alternative_interpretations} />
    </li>
  );
}

function AssessmentSection({ title, tagType, items }) {
  const validItems = safeList(items).filter((item) => item && typeof item === "object");
  return (
    <details className="assessment-section assessment-section-collapsible">
      <summary className="assessment-section-head assessment-section-summary-head">
        <div className="assessment-section-head-main">
          <h3 className="assessment-section-title">{title}</h3>
          <span className="assessment-section-count">{validItems.length} item{validItems.length === 1 ? "" : "s"}</span>
        </div>
        <span className="assessment-section-toggle" aria-hidden="true"></span>
      </summary>
      {validItems.length > 0 ? (
        <ul className="assessment-items">
          {validItems.map((item, index) => (
            <AssessmentItem
              key={`${safeText(item.id)}-${index}`}
              type={tagType}
              item={item}
            />
          ))}
        </ul>
      ) : (
        <p className="assessment-empty">No items were recorded in this section.</p>
      )}
    </details>
  );
}

/** Faithful presentation of the backend's qualitative assessment.
 *
 * Renders only the statements, references, IDs, and notices supplied by the
 * backend. It does not compute scores, verdicts, rankings, or new conclusions.
 */
export default function AssessmentView({ evidence }) {
  const assessment =
    evidence && typeof evidence.assessment === "object" && evidence.assessment !== null
      ? evidence.assessment
      : {};
  const summary = assessment.summary && typeof assessment.summary === "object" ? assessment.summary : {};
  const summaryStatement = safeText(summary.statement);
  const indicatorIds = safeList(summary.indicator_ids).map(safeText).filter(Boolean);
  const target = investigationTarget(evidence);
  const targetName = target.owner && target.repo ? `${target.owner}/${target.repo}` : "";
  const notice = partialNotice(evidence);
  const showPartialNotice = notice.partial || notice.sections.length > 0;

  const facts = safeList(assessment.facts).filter((item) => item && typeof item === "object");
  const indicators = safeList(assessment.indicators).filter((item) => item && typeof item === "object");
  const assumptions = safeList(assessment.assumptions).filter((item) => item && typeof item === "object");
  const limitations = visibleLimitations(assessment.limitations, showPartialNotice);
  const collectedAtDisplay = formatDisplayDate(target.collectedAt);

  const plainObservations = buildPlainObservations(evidence, notice);

  return (
    <div className="assessment">
      <div className="assessment-head">
        <p className="result-label">What we found</p>
        {target.collectedAt ? (
          <span className="assessment-meta">
            Information collected on <span title={target.collectedAt}>{collectedAtDisplay || target.collectedAt}</span>
          </span>
        ) : null}
      </div>

      {targetName || target.url ? (
        <div className="assessment-target">
          <span className="assessment-target-label">Repository checked</span>
          {targetName ? <code className="assessment-target-name">{targetName}</code> : null}
          {target.url ? (
            isSafeRepoUrl(target.url) ? (
              <a href={target.url} target="_blank" rel="noreferrer">
                {target.url}
              </a>
            ) : (
              <span className="mono">{target.url}</span>
            )
          ) : null}
        </div>
      ) : null}

      <section className="assessment-quick-summary" aria-label="Quick summary">
        <p className="assessment-legend-title">Quick summary</p>
        <p className="assessment-quick-lead">
          In plain English, here is what the collected public information shows. This is only what was observed, not a judgement about the project or its maintainers.
        </p>
        {plainObservations.length > 0 ? (
          <div className="assessment-quick-findings">
            <p className="assessment-sub-label">What we can see from this report</p>
            <ul className="assessment-sub-list assessment-quick-list">
              {plainObservations.map((finding, index) => (
                <li key={index}>{finding}</li>
              ))}
            </ul>
          </div>
        ) : (
          <p className="assessment-item-text assessment-quick-summary-text">
            No readable summary could be built from the collected information in this report.
          </p>
        )}
        <p className="assessment-quick-note assessment-quick-uncertainty">
          <span className="note-mark">Uncertainty:</span> This report cannot tell you why work happened or stopped, and it cannot confirm a project&apos;s status or anyone&apos;s intent. Missing sections mean some information was not available.
        </p>
        <details className="assessment-ids assessment-ids-details">
          <summary className="assessment-sub-label">Technical report details</summary>
          {summaryStatement ? (
            <div className="assessment-quick-technical-block">
              <p className="assessment-sub-label">Summary statement (from report data)</p>
              <p className="assessment-item-text assessment-quick-summary-text">{summaryStatement}</p>
            </div>
          ) : null}
          {indicatorIds.length > 0 ? (
            <div className="assessment-quick-technical-block">
              <p className="assessment-sub-label">Indicators included in this report ({indicatorIds.length})</p>
              <ul className="assessment-id-list">
                {indicatorIds.map((id, index) => (
                  <li key={`${id}-${index}`}>
                    <code>{id}</code>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {!summaryStatement && indicatorIds.length === 0 ? (
            <p className="assessment-empty">No extra technical summary details were recorded.</p>
          ) : null}
        </details>
      </section>

      {showPartialNotice && (
        <div className="assessment-notice">
          {notice.statement ? (
            <p className="assessment-notice-text">
              <span className="note-mark">Some information is missing:</span>{" "}
              {notice.statement}
            </p>
          ) : null}
          {notice.sections.length > 0 ? (
            <>
              <p className="assessment-notice-label">
                <span className="note-mark">Sections not available:</span>
              </p>
              <ul className="assessment-notice-list">
                {notice.sections.map((section, index) => (
                  <li key={`${section}-${index}`}>
                    <code>{section}</code>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
      )}

      <details className="assessment-legend assessment-legend-collapsible">
        <summary className="assessment-legend-title">How to read this report</summary>
        <ul>
          <li>
            <CategoryTag type="fact" /> Something we saw directly in GitHub&apos;s public information.
          </li>
          <li>
            <CategoryTag type="indicator" /> A careful observation based on that information. It is not a final answer.
          </li>
          <li>
            <CategoryTag type="assumption" /> <CategoryTag type="limitation" /> What this report cannot know or could not collect.
          </li>
          <li>
            &quot;Technical evidence&quot; shows the exact source field and a source link. Some activity lists are limited to the first 2 pages (up to 30 items each).
          </li>
        </ul>
      </details>

      <LineageView evidence={evidence} />

      <div className="assessment-details-group">
        <p className="assessment-details-group-title">More details (open when needed)</p>
        <AssessmentSection title="Verified facts" tagType="fact" items={facts} />
        <AssessmentSection title="Indicators" tagType="indicator" items={indicators} />
        <AssessmentSection title="Assumptions" tagType="assumption" items={assumptions} />
        <AssessmentSection title="Limitations" tagType="limitation" items={limitations} />
      </div>

      <details className="assessment-raw">
        <summary>Technical details (for advanced users)</summary>
        <pre>{JSON.stringify(rawEvidence(evidence), null, 2)}</pre>
      </details>
    </div>
  );
}
