-- Frozen schema of database version 2 (see migrations.py).
CREATE TABLE app_metadata (
	database_id CHAR(32) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (database_id)
);
CREATE TABLE groups (
	id CHAR(32) NOT NULL, 
	external_group_id VARCHAR(255) NOT NULL, 
	name VARCHAR(500) NOT NULL, 
	canonical_url VARCHAR(1000) NOT NULL, 
	first_seen_at DATETIME NOT NULL, 
	last_seen_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_groups_external_group_id ON groups (external_group_id);
CREATE TABLE worker_nodes (
	id CHAR(32) NOT NULL, 
	hostname VARCHAR(255) NOT NULL, 
	installation_label VARCHAR(255), 
	last_heartbeat_at DATETIME NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE profile_accounts (
	id CHAR(32) NOT NULL, 
	facebook_account_id VARCHAR(128) NOT NULL, 
	display_name VARCHAR(255), 
	status VARCHAR(64) DEFAULT 'ACTIVE' NOT NULL, 
	first_seen_at DATETIME NOT NULL, 
	last_verified_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (facebook_account_id)
);
CREATE TABLE actors (
	id CHAR(32) NOT NULL, 
	identity_key VARCHAR(255) NOT NULL, 
	external_actor_id VARCHAR(255), 
	canonical_profile_url VARCHAR(1000), 
	display_name VARCHAR(500), 
	first_seen_at DATETIME NOT NULL, 
	last_seen_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE UNIQUE INDEX ix_actors_identity_key ON actors (identity_key);
CREATE TABLE crawl_runs (
	id CHAR(32) NOT NULL, 
	installation_id VARCHAR(255) NOT NULL, 
	command VARCHAR(100) NOT NULL, 
	effective_config JSON NOT NULL, 
	runtime_status VARCHAR(50) NOT NULL, 
	started_at DATETIME NOT NULL, 
	finished_at DATETIME, 
	summary JSON NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_crawl_runs_installation_id ON crawl_runs (installation_id);
CREATE TABLE crawl_profiles (
	id CHAR(32) NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	limits JSON NOT NULL, 
	is_default BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
);
CREATE TABLE crawl_targets (
	id CHAR(32) NOT NULL, 
	group_id CHAR(32) NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	removed_at DATETIME, 
	priority INTEGER NOT NULL, 
	config JSON NOT NULL, 
	next_discovery_at DATETIME, 
	next_activity_at DATETIME, 
	checkpoint JSON NOT NULL, 
	last_success_at DATETIME, 
	PRIMARY KEY (id), 
	UNIQUE (group_id), 
	FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE
);
CREATE TABLE worker_profiles (
	id CHAR(32) NOT NULL, 
	worker_id CHAR(32) NOT NULL, 
	account_id CHAR(32) NOT NULL, 
	local_profile_key VARCHAR(128) NOT NULL, 
	session_status VARCHAR(64) NOT NULL, 
	last_checked_at DATETIME, 
	paused BOOLEAN DEFAULT 0 NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_worker_profiles_worker_account UNIQUE (worker_id, account_id), 
	FOREIGN KEY(worker_id) REFERENCES worker_nodes (id) ON DELETE CASCADE, 
	FOREIGN KEY(account_id) REFERENCES profile_accounts (id) ON DELETE CASCADE
);
CREATE TABLE group_access_grants (
	id CHAR(32) NOT NULL, 
	account_id CHAR(32) NOT NULL, 
	group_id CHAR(32) NOT NULL, 
	access_status VARCHAR(64) NOT NULL, 
	last_verified_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_group_access_grants_account_group UNIQUE (account_id, group_id), 
	FOREIGN KEY(account_id) REFERENCES profile_accounts (id) ON DELETE CASCADE, 
	FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE
);
CREATE TABLE posts (
	id CHAR(32) NOT NULL, 
	group_id CHAR(32) NOT NULL, 
	external_post_id VARCHAR(255) NOT NULL, 
	author_id CHAR(32), 
	permalink VARCHAR(1000) NOT NULL, 
	content TEXT, 
	content_truncated BOOLEAN DEFAULT 0 NOT NULL, 
	published_at DATETIME, 
	published_at_raw VARCHAR(255), 
	time_confidence VARCHAR(50) NOT NULL, 
	first_seen_at DATETIME NOT NULL, 
	last_seen_at DATETIME NOT NULL, 
	content_changed_at DATETIME, 
	last_comment_attempt_at DATETIME, 
	last_comment_refresh_at DATETIME, 
	next_comment_crawl_at DATETIME, 
	last_comment_outcome VARCHAR(50), 
	comment_unchanged_count INTEGER NOT NULL, 
	comment_failure_count INTEGER NOT NULL, 
	comment_refresh_interval_minutes INTEGER, 
	last_activity_observed_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_posts_group_external UNIQUE (group_id, external_post_id), 
	FOREIGN KEY(group_id) REFERENCES groups (id) ON DELETE CASCADE, 
	FOREIGN KEY(author_id) REFERENCES actors (id) ON DELETE SET NULL
);
CREATE INDEX ix_posts_first_seen_at ON posts (first_seen_at);
CREATE INDEX ix_posts_group_id ON posts (group_id);
CREATE INDEX ix_posts_author_id ON posts (author_id);
CREATE INDEX ix_posts_external_post_id ON posts (external_post_id);
CREATE TABLE comments (
	id CHAR(32) NOT NULL, 
	post_id CHAR(32) NOT NULL, 
	external_comment_id VARCHAR(255) NOT NULL, 
	id_confidence VARCHAR(50) NOT NULL, 
	parent_comment_id CHAR(32), 
	external_parent_comment_id VARCHAR(255), 
	author_id CHAR(32), 
	permalink VARCHAR(1000), 
	content TEXT, 
	published_at DATETIME, 
	published_at_raw VARCHAR(255), 
	time_confidence VARCHAR(50) NOT NULL, 
	first_seen_at DATETIME NOT NULL, 
	last_seen_at DATETIME NOT NULL, 
	content_changed_at DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_comments_post_external UNIQUE (post_id, external_comment_id), 
	CONSTRAINT uq_comments_id_post UNIQUE (id, post_id), 
	CONSTRAINT fk_comments_parent_same_post FOREIGN KEY(parent_comment_id, post_id) REFERENCES comments (id, post_id), 
	FOREIGN KEY(post_id) REFERENCES posts (id) ON DELETE CASCADE, 
	FOREIGN KEY(author_id) REFERENCES actors (id) ON DELETE SET NULL
);
CREATE INDEX ix_comments_external_comment_id ON comments (external_comment_id);
CREATE INDEX ix_comments_post_id ON comments (post_id);
CREATE INDEX ix_comments_first_seen_at ON comments (first_seen_at);
CREATE INDEX ix_comments_parent_comment_id ON comments (parent_comment_id);
CREATE INDEX ix_comments_author_id ON comments (author_id);
CREATE TABLE crawl_attempts (
	id CHAR(32) NOT NULL, 
	run_id CHAR(32) NOT NULL, 
	target_id CHAR(32) NOT NULL, 
	attempt_number INTEGER NOT NULL, 
	profile_reference VARCHAR(255) NOT NULL, 
	work_kind VARCHAR(50) NOT NULL, 
	runtime_status VARCHAR(50) NOT NULL, 
	started_at DATETIME NOT NULL, 
	finished_at DATETIME, 
	error_code VARCHAR(100), 
	metrics JSON NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_attempts_run_target_kind_num UNIQUE (run_id, target_id, work_kind, attempt_number), 
	FOREIGN KEY(run_id) REFERENCES crawl_runs (id) ON DELETE CASCADE, 
	FOREIGN KEY(target_id) REFERENCES crawl_targets (id) ON DELETE CASCADE
);
CREATE INDEX ix_crawl_attempts_target_id ON crawl_attempts (target_id);
CREATE INDEX ix_crawl_attempts_run_id ON crawl_attempts (run_id);
CREATE TABLE post_observations (
	attempt_id CHAR(32) NOT NULL, 
	post_id CHAR(32) NOT NULL, 
	content_outcome VARCHAR(50) NOT NULL, 
	comments_outcome VARCHAR(50), 
	attachments_outcome VARCHAR(50), 
	stop_reason VARCHAR(100), 
	evidence JSON NOT NULL, 
	content_change VARCHAR(16), 
	media_count INTEGER, 
	observed_at DATETIME NOT NULL, 
	PRIMARY KEY (attempt_id, post_id), 
	FOREIGN KEY(attempt_id) REFERENCES crawl_attempts (id) ON DELETE CASCADE, 
	FOREIGN KEY(post_id) REFERENCES posts (id) ON DELETE NO ACTION
);
CREATE INDEX ix_post_observations_observed_at ON post_observations (observed_at);
PRAGMA user_version = 2;
