/** Pure, read-only helpers for displaying an evidence-backed assessment.
 *
 * These functions never derive claims: they only normalize the shape of data
 * returned by the backend and check that source links point at api.github.com
 * or github.com. URL identity comparison never uses the current input field.
 */

const GITHUB_NAME_RE = /^[A-Za-z0-9_.-]+$/;
const RESERVED_OWNERS = new Set(["orgs", "users", "settings", "login", "logout"]);

/** Return canonical lowercase "owner/repo" using the same rules as
 * backend/app/services/repo_url.py:parse_github_repo_url. Used only for
 * identity comparison, never to decide whether a URL may become a link.
 */
export function normalizeGithubRepoIdentity(rawUrl) {
  if (typeof rawUrl !== "string") {
    return null;
  }
  const value = rawUrl.trim().replace(/[\t\r\n]/g, ""); // urllib.parse strips these
  if (!/^https:\/\//i.test(value) || /[\s\u0000-\u001f\u007f]/.test(value)) {
    return null;
  }

  // Mirror urlparse: fragment first, then query; both must be empty.
  const afterScheme = value.slice("https://".length);
  const hashIndex = afterScheme.indexOf("#");
  const beforeHash = hashIndex === -1 ? afterScheme : afterScheme.slice(0, hashIndex);
  const fragment = hashIndex === -1 ? "" : afterScheme.slice(hashIndex + 1);
  const queryIndex = beforeHash.indexOf("?");
  const beforeQuery = queryIndex === -1 ? beforeHash : beforeHash.slice(0, queryIndex);
  const query = queryIndex === -1 ? "" : beforeHash.slice(queryIndex + 1);
  if (query || fragment) {
    return null;
  }

  const slash = beforeQuery.indexOf("/");
  const netloc = slash === -1 ? beforeQuery : beforeQuery.slice(0, slash);
  if (netloc.toLowerCase() !== "github.com" && netloc.toLowerCase() !== "www.github.com") {
    return null;
  }

  const path = slash === -1 ? "" : beforeQuery.slice(slash);
  const parts = path.split("/").filter((part) => part !== "");
  if (parts.length < 2 || parts.length > 2) {
    return null;
  }
  let [owner, repo] = parts;
  if (repo.toLowerCase().endsWith(".git")) {
    repo = repo.slice(0, -4);
  }
  if (!GITHUB_NAME_RE.test(owner) || !GITHUB_NAME_RE.test(repo)) {
    return null;
  }
  if (RESERVED_OWNERS.has(owner.toLowerCase())) {
    return null;
  }
  return `${owner.toLowerCase()}/${repo.toLowerCase()}`;
}

/** Strict, independent check for rendering a clickable repository link.
 * A URL can be accepted for identity comparison without being safe to link.
 */
export function isSafeRepoUrl(value) {
  if (typeof value !== "string" || value !== value.trim() || !value.startsWith("https://")) {
    return false;
  }
  if (/[?#@\s\u0000-\u001f\u007f]/.test(value)) {
    return false;
  }
  const rest = value.slice("https://".length);
  const slash = rest.indexOf("/");
  if (slash === -1) {
    return false;
  }
  const host = rest.slice(0, slash).toLowerCase();
  if (host !== "github.com" && host !== "www.github.com") {
    return false;
  }
  const parts = rest.slice(slash + 1).split("/");
  if (parts[parts.length - 1] === "") {
    parts.pop(); // allow one trailing slash only
  }
  if (parts.length !== 2) {
    return false;
  }
  const [owner, rawRepo] = parts;
  if (owner === "." || owner === ".." || rawRepo === "." || rawRepo === "..") {
    return false;
  }
  if (!GITHUB_NAME_RE.test(owner) || !GITHUB_NAME_RE.test(rawRepo)) {
    return false;
  }
  const repo = rawRepo.toLowerCase().endsWith(".git") ? rawRepo.slice(0, -4) : rawRepo;
  if (!GITHUB_NAME_RE.test(repo) || repo === "." || repo === "..") {
    return false;
  }
  return !RESERVED_OWNERS.has(owner.toLowerCase());
}

export function isSameInvestigationTarget(typedUrl, evidence) {
  const typed = normalizeGithubRepoIdentity(typedUrl);
  const target = normalizeGithubRepoIdentity(
    evidence && evidence.repository && evidence.repository.url
  );
  return typed !== null && target !== null && typed === target;
}

/** Read target identity exclusively from the backend response. */
export function investigationTarget(evidence) {
  const repository =
    evidence && typeof evidence.repository === "object" && evidence.repository !== null
      ? evidence.repository
      : {};
  const assessment =
    evidence && typeof evidence.assessment === "object" && evidence.assessment !== null
      ? evidence.assessment
      : {};
  return {
    owner: safeText(repository.owner),
    repo: safeText(repository.repo),
    url: safeText(repository.url),
    collectedAt: safeText(assessment.collected_at),
  };
}

/** Omit the duplicated partial statement when the top notice already shows it. */
export function visibleLimitations(limitations, showPartialNotice) {
  return safeList(limitations).filter(
    (item) => !(showPartialNotice && item && item.id === "partial_investigation")
  );
}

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
