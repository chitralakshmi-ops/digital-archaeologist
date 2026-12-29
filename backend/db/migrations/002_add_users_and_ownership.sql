-- Milestone 7: user accounts and per-user snapshot ownership (additive;
-- apply once after 001_create_investigation_snapshots.sql).
-- No existing snapshot rows are deleted or rewritten; their report contents
-- (snapshot_json) remain untouched. Existing rows are assigned to the admin
-- account by backend/scripts/create_admin.py after the admin user is created.

CREATE TABLE IF NOT EXISTS users (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    username VARCHAR(32) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    is_admin TINYINT(1) NOT NULL DEFAULT 0,
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    UNIQUE KEY uq_users_username (username)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE investigation_snapshots
    ADD COLUMN owner_user_id BIGINT UNSIGNED NULL AFTER id;

ALTER TABLE investigation_snapshots
    ADD INDEX idx_owner_created (owner_user_id, created_at DESC, id DESC);
