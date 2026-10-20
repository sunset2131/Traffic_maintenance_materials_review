CREATE TABLE address_book_contacts (
 id SERIAL PRIMARY KEY, name VARCHAR(255) NOT NULL, email VARCHAR(255) NOT NULL UNIQUE,
 role VARCHAR(255) NOT NULL, phone VARCHAR(64) NOT NULL, enabled BOOLEAN NOT NULL,
 created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL
);
CREATE TABLE handover_content_objects (
 id SERIAL PRIMARY KEY, sha256 VARCHAR(64) NOT NULL, storage_key VARCHAR(255) NOT NULL UNIQUE,
 mime_type VARCHAR(255) NOT NULL, size_bytes INTEGER NOT NULL, created_at TIMESTAMP NOT NULL
);
CREATE UNIQUE INDEX ix_handover_content_objects_sha256 ON handover_content_objects (sha256);
CREATE TABLE systems (
 id SERIAL PRIMARY KEY, system_key VARCHAR(255) NOT NULL, system_name VARCHAR(255) NOT NULL,
 system_alias VARCHAR(255), normalized_alias VARCHAR(255), normalized_name VARCHAR(255) NOT NULL,
 domain VARCHAR(32) NOT NULL, review_domain VARCHAR(8), review_domains_json TEXT,
 latest_runs_by_domain_json TEXT, review_summary_json TEXT, latest_run_id INTEGER,
 latest_status VARCHAR(32), latest_score FLOAT, latest_review_at TIMESTAMP,
 created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_systems_domain ON systems (domain);
CREATE INDEX ix_systems_id ON systems (id);
CREATE INDEX ix_systems_latest_review_at ON systems (latest_review_at);
CREATE INDEX ix_systems_latest_status ON systems (latest_status);
CREATE INDEX ix_systems_normalized_alias ON systems (normalized_alias);
CREATE INDEX ix_systems_normalized_name ON systems (normalized_name);
CREATE INDEX ix_systems_review_domain ON systems (review_domain);
CREATE UNIQUE INDEX ix_systems_system_key ON systems (system_key);
CREATE TABLE review_runs (
 id SERIAL PRIMARY KEY, system_id INTEGER NOT NULL REFERENCES systems(id), run_no INTEGER NOT NULL,
 domain_run_no INTEGER, review_type VARCHAR(32) NOT NULL, source_file_name VARCHAR(512),
 source_file_size INTEGER, status VARCHAR(32) NOT NULL, result_message VARCHAR(255) NOT NULL,
 domain VARCHAR(32) NOT NULL, review_domain VARCHAR(8), system_name VARCHAR(255) NOT NULL,
 total INTEGER NOT NULL, passed INTEGER NOT NULL, failed INTEGER NOT NULL, pass_rate FLOAT NOT NULL,
 average_score FLOAT, min_score FLOAT, max_score FLOAT, coverage_rate FLOAT, summary_cache_json TEXT,
 target_item_names_json TEXT, merged_report_json TEXT NOT NULL, raw_report_json TEXT NOT NULL,
 created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_review_runs_created_at ON review_runs (created_at);
CREATE INDEX ix_review_runs_domain ON review_runs (domain);
CREATE INDEX ix_review_runs_domain_run_no ON review_runs (domain_run_no);
CREATE INDEX ix_review_runs_id ON review_runs (id);
CREATE INDEX ix_review_runs_review_domain ON review_runs (review_domain);
CREATE INDEX ix_review_runs_review_type ON review_runs (review_type);
CREATE INDEX ix_review_runs_status ON review_runs (status);
CREATE INDEX ix_review_runs_system_created_id ON review_runs (system_id, created_at, id);
CREATE INDEX ix_review_runs_system_domain_created ON review_runs (system_id, review_domain, created_at, id);
CREATE INDEX ix_review_runs_system_domain_run ON review_runs (system_id, review_domain, run_no, id);
CREATE INDEX ix_review_runs_system_id ON review_runs (system_id);
CREATE TABLE system_contacts (
 id SERIAL PRIMARY KEY, system_id INTEGER NOT NULL REFERENCES systems(id), name VARCHAR(255),
 email VARCHAR(255) NOT NULL, role VARCHAR(255), phone VARCHAR(64), enabled BOOLEAN NOT NULL,
 created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_system_contacts_email ON system_contacts (email);
CREATE INDEX ix_system_contacts_enabled ON system_contacts (enabled);
CREATE INDEX ix_system_contacts_id ON system_contacts (id);
CREATE INDEX ix_system_contacts_system_id ON system_contacts (system_id);
CREATE TABLE k8s_workbook_extractions (
 id SERIAL PRIMARY KEY, system_id INTEGER NOT NULL REFERENCES systems(id) ON DELETE CASCADE,
 review_run_id INTEGER NOT NULL REFERENCES review_runs(id) ON DELETE CASCADE,
 status VARCHAR(16) NOT NULL, source_run_id INTEGER REFERENCES review_runs(id) ON DELETE SET NULL,
 source_file VARCHAR(1024), sheets_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
 comparison_json TEXT NOT NULL, changes_json TEXT NOT NULL, error_code VARCHAR(64),
 error_message VARCHAR(500), created_at TIMESTAMP NOT NULL,
 CONSTRAINT uq_k8s_workbook_extractions_run UNIQUE (review_run_id)
);
CREATE INDEX ix_k8s_workbook_extractions_review_run_id ON k8s_workbook_extractions (review_run_id);
CREATE INDEX ix_k8s_workbook_extractions_system_id ON k8s_workbook_extractions (system_id);
CREATE INDEX ix_k8s_workbook_extractions_system_run ON k8s_workbook_extractions (system_id, review_run_id);
CREATE TABLE review_items (
 id SERIAL PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES review_runs(id),
 system_id INTEGER NOT NULL REFERENCES systems(id), item_name VARCHAR(255) NOT NULL,
 score FLOAT, pass_threshold INTEGER NOT NULL, passed BOOLEAN, score_level VARCHAR(32), reason TEXT,
 missing_fields_json TEXT, suggestions_json TEXT, deductions_json TEXT, fields_json TEXT,
 raw_item_json TEXT NOT NULL, created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_review_items_id ON review_items (id);
CREATE INDEX ix_review_items_item_name ON review_items (item_name);
CREATE INDEX ix_review_items_passed ON review_items (passed);
CREATE INDEX ix_review_items_run_id ON review_items (run_id);
CREATE INDEX ix_review_items_system_id ON review_items (system_id);
CREATE TABLE review_milestone_summaries (
 id SERIAL PRIMARY KEY, review_run_id INTEGER NOT NULL UNIQUE REFERENCES review_runs(id),
 status VARCHAR(16) NOT NULL, summary_text TEXT, model_name VARCHAR(255), prompt_version VARCHAR(64),
 requested_prompt_version VARCHAR(64), notification_requested BOOLEAN NOT NULL,
 notification_dispatched BOOLEAN NOT NULL, source_report_hash VARCHAR(64) NOT NULL,
 attempt_count INTEGER NOT NULL, next_attempt_at TIMESTAMP, lease_expires_at TIMESTAMP,
 error_code VARCHAR(64), error_summary TEXT, created_at TIMESTAMP NOT NULL,
 updated_at TIMESTAMP NOT NULL, generated_at TIMESTAMP,
 CONSTRAINT ck_review_milestone_summaries_status CHECK (status IN ('pending', 'generating', 'ready', 'failed'))
);
CREATE INDEX ix_review_milestone_summaries_status ON review_milestone_summaries (status);
CREATE INDEX ix_review_milestone_summaries_status_next_attempt ON review_milestone_summaries (status, next_attempt_at, id);
CREATE TABLE review_notifications (
 id SERIAL PRIMARY KEY, system_id INTEGER NOT NULL REFERENCES systems(id),
 run_id INTEGER NOT NULL REFERENCES review_runs(id), contact_id INTEGER REFERENCES system_contacts(id),
 email VARCHAR(255) NOT NULL, status VARCHAR(32) NOT NULL, error_message TEXT,
 sent_at TIMESTAMP, created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_review_notifications_contact_id ON review_notifications (contact_id);
CREATE INDEX ix_review_notifications_email ON review_notifications (email);
CREATE INDEX ix_review_notifications_id ON review_notifications (id);
CREATE INDEX ix_review_notifications_run_id ON review_notifications (run_id);
CREATE INDEX ix_review_notifications_status ON review_notifications (status);
CREATE INDEX ix_review_notifications_system_id ON review_notifications (system_id);
CREATE TABLE review_tasks (
 id SERIAL PRIMARY KEY, task_type VARCHAR(32) NOT NULL, status VARCHAR(32) NOT NULL,
 system_id INTEGER REFERENCES systems(id), base_run_id INTEGER REFERENCES review_runs(id),
 requested_domain VARCHAR(8), previous_domain VARCHAR(8), requested_review_domain VARCHAR(8),
 previous_review_domain VARCHAR(8), requested_system_name VARCHAR(255), requested_normalized_name VARCHAR(255),
 review_run_id INTEGER UNIQUE REFERENCES review_runs(id), source_file_name VARCHAR(512) NOT NULL,
 source_file_path VARCHAR(1024) NOT NULL, source_file_size INTEGER NOT NULL, phase VARCHAR(64),
 phase_label VARCHAR(128), current_file VARCHAR(1024), completed_files INTEGER, total_files INTEGER,
 completed_items INTEGER, total_items INTEGER, last_progress_at TIMESTAMP, heartbeat_at TIMESTAMP,
 request_payload_json TEXT, error_code VARCHAR(64), error_message TEXT, created_at TIMESTAMP NOT NULL,
 started_at TIMESTAMP, finished_at TIMESTAMP,
 CONSTRAINT ck_review_tasks_task_type CHECK (task_type IN ('new_full', 'existing_full', 'recheck')),
 CONSTRAINT ck_review_tasks_status CHECK (status IN ('queued', 'running', 'succeeded', 'failed'))
);
CREATE INDEX ix_review_tasks_created_at ON review_tasks (created_at);
CREATE INDEX ix_review_tasks_requested_normalized_name ON review_tasks (requested_normalized_name);
CREATE INDEX ix_review_tasks_status ON review_tasks (status);
CREATE INDEX ix_review_tasks_status_created_id ON review_tasks (status, created_at, id);
CREATE INDEX ix_review_tasks_system_status ON review_tasks (system_id, status);
CREATE TABLE system_information_profiles (
 id SERIAL PRIMARY KEY, review_run_id INTEGER NOT NULL REFERENCES review_runs(id), status VARCHAR(16) NOT NULL,
 generation_no INTEGER NOT NULL, attempt_id VARCHAR(36) NOT NULL UNIQUE, lease_expires_at TIMESTAMP,
 source_report_hash VARCHAR(64) NOT NULL, provider_type VARCHAR(32) NOT NULL, model_name VARCHAR(255),
 prompt_version VARCHAR(64), profile_schema_version VARCHAR(16) NOT NULL, profile_json TEXT NOT NULL,
 error_code VARCHAR(64), error_summary TEXT, created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL,
 completed_at TIMESTAMP
);
CREATE INDEX ix_profile_run_status ON system_information_profiles (review_run_id, status);
CREATE INDEX ix_system_information_profiles_review_run_id ON system_information_profiles (review_run_id);
CREATE INDEX ix_system_information_profiles_status ON system_information_profiles (status);
CREATE UNIQUE INDEX uq_profile_run_generation ON system_information_profiles (review_run_id, generation_no);
CREATE TABLE workbook_extractions (
 id SERIAL PRIMARY KEY, system_id INTEGER NOT NULL REFERENCES systems(id) ON DELETE CASCADE,
 review_run_id INTEGER NOT NULL REFERENCES review_runs(id) ON DELETE CASCADE,
 workbook_type VARCHAR(16) NOT NULL, status VARCHAR(16) NOT NULL,
 source_run_id INTEGER REFERENCES review_runs(id) ON DELETE SET NULL, source_file VARCHAR(1024),
 sheets_json TEXT NOT NULL, metadata_json TEXT NOT NULL, comparison_json TEXT NOT NULL,
 changes_json TEXT NOT NULL, error_code VARCHAR(64), error_message VARCHAR(500), summary_status VARCHAR(16),
 summary_inherited BOOLEAN NOT NULL, summary_source_run_id INTEGER REFERENCES review_runs(id) ON DELETE SET NULL,
 summary_text TEXT, summary_input_json TEXT, summary_input_truncated BOOLEAN NOT NULL,
 summary_input_hash VARCHAR(64), summary_model VARCHAR(255), summary_prompt_version VARCHAR(64),
 summary_attempt_count INTEGER NOT NULL, summary_next_attempt_at TIMESTAMP,
 summary_lease_expires_at TIMESTAMP, summary_error_code VARCHAR(64), summary_error VARCHAR(500),
 summary_generated_at TIMESTAMP, created_at TIMESTAMP NOT NULL,
 CONSTRAINT uq_workbook_extractions_run_type UNIQUE (review_run_id, workbook_type),
 CONSTRAINT ck_workbook_extractions_type CHECK (workbook_type IN ('interfaces', 'assets', 'devices', 'accounts'))
);
CREATE INDEX ix_workbook_extractions_review_run_id ON workbook_extractions (review_run_id);
CREATE INDEX ix_workbook_extractions_summary_status ON workbook_extractions (summary_status, id);
CREATE INDEX ix_workbook_extractions_system_id ON workbook_extractions (system_id);
CREATE INDEX ix_workbook_extractions_system_type_run ON workbook_extractions (system_id, workbook_type, review_run_id);
CREATE TABLE handover_email_drafts (
 id SERIAL PRIMARY KEY, review_run_id INTEGER NOT NULL REFERENCES review_runs(id),
 profile_id INTEGER REFERENCES system_information_profiles(id), profile_generation_no INTEGER,
 template_version VARCHAR(32) NOT NULL, template_hash VARCHAR(64) NOT NULL,
 status VARCHAR(16) NOT NULL, is_current INTEGER NOT NULL, revision INTEGER NOT NULL,
 subject TEXT NOT NULL, html_body TEXT NOT NULL, text_body TEXT NOT NULL, creation_mode VARCHAR(24) NOT NULL,
 prefill_policy VARCHAR(32) NOT NULL, source_draft_id INTEGER REFERENCES handover_email_drafts(id),
 created_at TIMESTAMP NOT NULL, updated_at TIMESTAMP NOT NULL, sent_at TIMESTAMP
);
CREATE INDEX ix_handover_email_drafts_review_run_id ON handover_email_drafts (review_run_id);
CREATE INDEX ix_handover_email_drafts_status ON handover_email_drafts (status);
CREATE UNIQUE INDEX uq_handover_active_draft_per_run ON handover_email_drafts (review_run_id) WHERE status = 'active';
CREATE UNIQUE INDEX uq_handover_current_draft_per_run ON handover_email_drafts (review_run_id) WHERE is_current = 1;
CREATE TABLE review_uploads (
 id VARCHAR(64) PRIMARY KEY, task_type VARCHAR(32) NOT NULL, system_id INTEGER REFERENCES systems(id),
 base_run_id INTEGER REFERENCES review_runs(id), requested_domain VARCHAR(8), previous_domain VARCHAR(8),
 requested_review_domain VARCHAR(8), previous_review_domain VARCHAR(8), requested_system_name VARCHAR(255),
 requested_normalized_name VARCHAR(255), status VARCHAR(32) NOT NULL, file_name VARCHAR(512) NOT NULL,
 file_size INTEGER NOT NULL, received_bytes INTEGER NOT NULL, actual_file_size INTEGER,
 temp_file_path VARCHAR(1024), source_file_path VARCHAR(1024), contacts_json TEXT,
 review_task_id INTEGER UNIQUE REFERENCES review_tasks(id), error_code VARCHAR(64), error_message TEXT,
 created_at TIMESTAMP NOT NULL, started_at TIMESTAMP, last_progress_at TIMESTAMP, finished_at TIMESTAMP,
 CONSTRAINT ck_review_uploads_status CHECK (status IN ('created', 'uploading', 'validating', 'review_queued', 'failed', 'cancelled')),
 CONSTRAINT ck_review_uploads_task_type CHECK (task_type IN ('new_full', 'existing_full', 'recheck'))
);
CREATE INDEX ix_review_uploads_created_at ON review_uploads (created_at);
CREATE INDEX ix_review_uploads_requested_normalized_name ON review_uploads (requested_normalized_name);
CREATE INDEX ix_review_uploads_status ON review_uploads (status);
CREATE INDEX ix_review_uploads_status_created ON review_uploads (status, created_at);
CREATE INDEX ix_review_uploads_system_status ON review_uploads (system_id, status);
CREATE TABLE handover_email_attachments (
 id SERIAL PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES handover_email_drafts(id),
 content_object_id INTEGER NOT NULL REFERENCES handover_content_objects(id), display_filename VARCHAR(512) NOT NULL,
 filename_key VARCHAR(512) NOT NULL, source_type VARCHAR(24) NOT NULL, scan_status VARCHAR(16) NOT NULL,
 scan_rule_version VARCHAR(32) NOT NULL, created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_handover_email_attachments_draft_id ON handover_email_attachments (draft_id);
CREATE UNIQUE INDEX uq_handover_attachment_name ON handover_email_attachments (draft_id, filename_key);
CREATE TABLE handover_email_deliveries (
 id SERIAL PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES handover_email_drafts(id),
 root_delivery_id INTEGER REFERENCES handover_email_deliveries(id), parent_delivery_id INTEGER REFERENCES handover_email_deliveries(id),
 delivery_type VARCHAR(24) NOT NULL, status VARCHAR(16) NOT NULL, idempotency_key VARCHAR(36) NOT NULL UNIQUE,
 request_fingerprint VARCHAR(64) NOT NULL, draft_revision INTEGER NOT NULL, snapshot_json TEXT NOT NULL,
 operator_json TEXT NOT NULL, client_ip VARCHAR(64), user_agent VARCHAR(512), confirmation_text TEXT,
 confirmed_at TIMESTAMP, requested_at TIMESTAMP NOT NULL, completed_at TIMESTAMP
);
CREATE INDEX ix_handover_email_deliveries_delivery_type ON handover_email_deliveries (delivery_type);
CREATE INDEX ix_handover_email_deliveries_draft_id ON handover_email_deliveries (draft_id);
CREATE INDEX ix_handover_email_deliveries_requested_at ON handover_email_deliveries (requested_at);
CREATE INDEX ix_handover_email_deliveries_status ON handover_email_deliveries (status);
CREATE TABLE handover_email_inline_images (
 id SERIAL PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES handover_email_drafts(id),
 content_object_id INTEGER NOT NULL REFERENCES handover_content_objects(id), original_url TEXT NOT NULL,
 source_host VARCHAR(255) NOT NULL, width INTEGER, height INTEGER, resource_id VARCHAR(36) NOT NULL UNIQUE,
 created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_handover_email_inline_images_draft_id ON handover_email_inline_images (draft_id);
CREATE TABLE handover_email_recipients (
 id SERIAL PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES handover_email_drafts(id), email VARCHAR(320) NOT NULL,
 normalized_email VARCHAR(320) NOT NULL, recipient_type VARCHAR(8) NOT NULL, sort_order INTEGER NOT NULL
);
CREATE INDEX ix_handover_email_recipients_draft_id ON handover_email_recipients (draft_id);
CREATE UNIQUE INDEX uq_handover_draft_email ON handover_email_recipients (draft_id, normalized_email);
CREATE TABLE handover_recipient_import_previews (
 id SERIAL PRIMARY KEY, token_hash VARCHAR(64) NOT NULL, draft_id INTEGER NOT NULL REFERENCES handover_email_drafts(id),
 expected_revision INTEGER NOT NULL, xlsx_sha256 VARCHAR(64) NOT NULL, recipients_json TEXT NOT NULL,
 diff_json TEXT NOT NULL, errors_json TEXT NOT NULL, created_at TIMESTAMP NOT NULL,
 expires_at TIMESTAMP NOT NULL, applied_at TIMESTAMP
);
CREATE INDEX ix_handover_recipient_import_previews_draft_id ON handover_recipient_import_previews (draft_id);
CREATE UNIQUE INDEX ix_handover_recipient_import_previews_token_hash ON handover_recipient_import_previews (token_hash);
CREATE TABLE handover_email_delivery_events (
 id SERIAL PRIMARY KEY, delivery_id INTEGER NOT NULL REFERENCES handover_email_deliveries(id),
 related_delivery_id INTEGER REFERENCES handover_email_deliveries(id), event_type VARCHAR(64) NOT NULL,
 before_status VARCHAR(16), after_status VARCHAR(16), operator_json TEXT NOT NULL, client_ip VARCHAR(64),
 user_agent VARCHAR(512), reason TEXT, external_reference VARCHAR(512), created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_handover_email_delivery_events_delivery_id ON handover_email_delivery_events (delivery_id);
CREATE TABLE handover_email_delivery_recipients (
 id SERIAL PRIMARY KEY, delivery_id INTEGER NOT NULL REFERENCES handover_email_deliveries(id),
 email VARCHAR(320) NOT NULL, normalized_email VARCHAR(320) NOT NULL, recipient_type VARCHAR(8) NOT NULL,
 is_envelope_recipient INTEGER NOT NULL, result VARCHAR(16) NOT NULL, smtp_response_summary TEXT,
 error_code VARCHAR(64), created_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_handover_email_delivery_recipients_delivery_id ON handover_email_delivery_recipients (delivery_id);
CREATE INDEX ix_handover_email_delivery_recipients_result ON handover_email_delivery_recipients (result);
CREATE UNIQUE INDEX uq_handover_delivery_email ON handover_email_delivery_recipients (delivery_id, normalized_email);
