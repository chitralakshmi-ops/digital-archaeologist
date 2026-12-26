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

function EvidenceRefs({ refs }) {
  const items = safeRefs(refs);
  if (items.length === 0) {
    return null;
  }
  return (
    <div className="assessment-refs-block">
      <span className="assessment-refs-label">Evidence references</span>
      <ul className="assessment-refs">
        {items.map((ref, index) => {
          const url = safeText(ref.source_api_url);
          return (
            <li key={`${ref.field_path}-${index}`}>
              <code>{ref.field_path}</code>
              {url ? (
                <>
                  <span className="assessment-refs-sep" aria-hidden="true"> · </span>
                  {isSafeSourceUrl(url) ? (
                    <a href={url} target="_blank" rel="noreferrer">
                      {url}
                    </a>
                  ) : (
                    <span className="mono">{url}</span>
                  )}
                </>
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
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
      <StatementList label="Alternative interpretations" items={item.alternative_interpretations} />
    </li>
  );
}

function AssessmentSection({ title, tagType, items }) {
  const validItems = safeList(items).filter((item) => item && typeof item === "object");
  return (
    <section className="assessment-section">
      <div className="assessment-section-head">
        <h3 className="assessment-section-title">{title}</h3>
        <span className="assessment-section-count">{validItems.length} emitted</span>
      </div>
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
      ) : null}
    </section>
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

  const facts = safeList(assessment.facts);
  const indicators = safeList(assessment.indicators);
  const assumptions = safeList(assessment.assumptions);
  const limitations = visibleLimitations(assessment.limitations, showPartialNotice);

  return (
    <div className="assessment">
      <div className="assessment-head">
        <p className="result-label">Evidence-backed assessment</p>
        {target.collectedAt ? (
          <span className="assessment-meta">
            Collected at: <code>{target.collectedAt}</code>
          </span>
        ) : null}
      </div>

      {targetName || target.url ? (
        <div className="assessment-target">
          <span className="assessment-target-label">Investigated repository</span>
          {targetName ? <code className="assessment-target-name">{targetName}</code> : null}
          {target.url ? (
            <>
              <span className="assessment-target-sep" aria-hidden="true"> · </span>
              {isSafeRepoUrl(target.url) ? (
                <a href={target.url} target="_blank" rel="noreferrer">
                  {target.url}
                </a>
              ) : (
                <span className="mono">{target.url}</span>
              )}
            </>
          ) : null}
        </div>
      ) : null}

      <div className="assessment-legend">
        <p className="assessment-legend-title">How to read this report</p>
        <ul>
          <li>
            <CategoryTag type="fact" /> Directly observed GitHub field.
          </li>
          <li>
            <CategoryTag type="indicator" /> One cautious interpretation, cited to exact fields.
          </li>
          <li>
            <CategoryTag type="assumption" /> <CategoryTag type="limitation" /> What this evidence
            cannot establish or could not cover.
          </li>
          <li>
            References show a field path (<code>[]</code> = items in a list) and link to the{" "}
            <code>api.github.com</code> response. Activity collection is bounded to 2 pages × 30
            items per section.
          </li>
        </ul>
      </div>

      {showPartialNotice && (
        <div className="assessment-notice">
          {notice.statement ? (
            <p className="assessment-notice-text">
              <span className="note-mark">Partial collection:</span>
              {notice.statement}
            </p>
          ) : null}
          {notice.sections.length > 0 ? (
            <>
              <p className="assessment-notice-label">
                <span className="note-mark">Unavailable sections:</span>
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

      {summaryStatement ? (
        <section className="assessment-section assessment-summary">
          <div className="assessment-section-head">
            <h3 className="assessment-section-title">Summary</h3>
          </div>
          <p className="assessment-item-text">{summaryStatement}</p>
          {indicatorIds.length > 0 ? (
            <div className="assessment-ids">
              <span className="assessment-sub-label">Emitted indicator IDs</span>
              <ul className="assessment-id-list">
                {indicatorIds.map((id, index) => (
                  <li key={`${id}-${index}`}>
                    <code>{id}</code>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>
      ) : null}

      <LineageView evidence={evidence} />

      <AssessmentSection title="Verified facts" tagType="fact" items={facts} />
      <AssessmentSection title="Indicators" tagType="indicator" items={indicators} />
      <AssessmentSection title="Assumptions" tagType="assumption" items={assumptions} />
      <AssessmentSection title="Limitations" tagType="limitation" items={limitations} />

      <details className="assessment-raw">
        <summary>Raw collected evidence (collapsed by default)</summary>
        <pre>{JSON.stringify(rawEvidence(evidence), null, 2)}</pre>
      </details>
    </div>
  );
}
