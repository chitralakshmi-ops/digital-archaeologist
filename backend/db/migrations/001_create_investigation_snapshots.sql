-- Milestone 6A: immutable investigation snapshots (MySQL)
-- Apply explicitly (e.g. via python -c "from app.db import init_db; init_db()")
-- after configuring DB_* environment variables.
--
-- Immutable by convention: application code only INSERTs and SELECTs.
-- Do not add UPDATE/DELETE paths for snapshot rows.

CREATE TABLE IF NOT EXISTS investigation_snapshots (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),

    -- Normalized identity keys used for same-repo history/comparison (case-insensitive).
    repo_owner VARCHAR(100) NOT NULL,
    repo_name VARCHAR(100) NOT NULL,
    repo_url VARCHAR(255) NOT NULL,

    -- Traceability metadata copied from the report (not the source of truth).
    target_owner VARCHAR(100) NULL,
    target_repo VARCHAR(100) NULL,
    default_branch VARCHAR(255) NULL,
    repository_archived TINYINT(1) NULL,
    repository_disabled TINYINT(1) NULL,
    repository_pushed_at VARCHAR(64) NULL,
    source_collected_at VARCHAR(64) NULL,

    partial TINYINT(1) NOT NULL DEFAULT 0,
    schema_version SMALLINT UNSIGNED NOT NULL DEFAULT 1,

    -- Complete investigation report payload (immutable snapshot).
    snapshot_json JSON NOT NULL,

    PRIMARY KEY (id),
    INDEX idx_repo_created (repo_owner, repo_name, created_at DESC, id DESC),
    INDEX idx_created (created_at DESC, id DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;