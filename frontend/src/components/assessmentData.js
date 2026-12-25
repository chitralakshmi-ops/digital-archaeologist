/** Pure, read-only helpers for displaying an evidence-backed assessment.
 *
 * These functions never derive claims: they only normalize the shape of data
 * returned by the backend and check that source links point at api.github.com.
 */

export function safeList(value) {
  return Array.isArray(value) ? value : [];
}

export function safeText(value) {
  return typeof value === "string" ? value : "";
}

export function isSafeSourceUrl(value) {
  if (typeof value !== "string" || !value.startsWith("https://api.github.com/")) {
    return false;
  }
  try {
    const parsed = new URL(value);
    return parsed.protocol === "https:" && parsed.hostname === "api.github.com";
  } catch {
    return false;
  }
}

export function safeRefs(value) {
  return safeList(value)
    .filter((ref) => ref && typeof ref === "object" && safeText(ref.field_path))
    .map((ref) => ({
      field_path: safeText(ref.field_path),
      source_api_url: safeText(ref.source_api_url),
    }));
}

export function partialNotice(evidence) {
  const assessment =
    evidence && typeof evidence.assessment === "object" && evidence.assessment !== null
      ? evidence.assessment
      : {};
  const statement = safeList(assessment.limitations).find(
    (item) => item && item.id === "partial_investigation"
  );
  return {
    partial: Boolean(evidence && evidence.partial === true),
    sections: safeList(evidence && evidence.unavailable_sections).filter((s) => safeText(s)),
    statement: safeText(statement && statement.statement),
  };
}

export function rawEvidence(evidence) {
  if (!evidence || typeof evidence !== "object") {
    return {};
  }
  const { assessment, ...rest } = evidence;
  return rest;
}
