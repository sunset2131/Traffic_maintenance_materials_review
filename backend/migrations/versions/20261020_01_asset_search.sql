CREATE TABLE asset_indexes (
 id SERIAL PRIMARY KEY, run_id INTEGER NOT NULL UNIQUE REFERENCES review_runs(id) ON DELETE CASCADE,
 system_id INTEGER NOT NULL REFERENCES systems(id) ON DELETE CASCADE, review_domain VARCHAR(8) NOT NULL,
 version INTEGER NOT NULL, status VARCHAR(24) NOT NULL, assets_status VARCHAR(24) NOT NULL,
 documents_status VARCHAR(24) NOT NULL, coverage_json TEXT NOT NULL, lease_token VARCHAR(64),
 heartbeat_at TIMESTAMP WITHOUT TIME ZONE, error_code VARCHAR(64), created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
 updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL
);
CREATE INDEX ix_asset_indexes_system_id ON asset_indexes(system_id);
CREATE INDEX ix_asset_indexes_status ON asset_indexes(status);
CREATE TABLE asset_facts (
 id SERIAL PRIMARY KEY, index_id INTEGER NOT NULL REFERENCES asset_indexes(id) ON DELETE CASCADE,
 source_run_id INTEGER NOT NULL REFERENCES review_runs(id) ON DELETE CASCADE,
 kind VARCHAR(32) NOT NULL, name VARCHAR(1024) NOT NULL, data_json TEXT NOT NULL, source_json TEXT NOT NULL
);
CREATE INDEX ix_asset_facts_index_kind ON asset_facts(index_id, kind);
CREATE TABLE asset_keys (
 id SERIAL PRIMARY KEY, fact_id INTEGER NOT NULL REFERENCES asset_facts(id) ON DELETE CASCADE,
 key_type VARCHAR(24) NOT NULL, value VARCHAR(512) NOT NULL
);
CREATE INDEX ix_asset_keys_fact_id ON asset_keys(fact_id);
CREATE INDEX ix_asset_keys_type_value ON asset_keys(key_type, value);
CREATE TABLE asset_document_blocks (
 id SERIAL PRIMARY KEY, index_id INTEGER NOT NULL REFERENCES asset_indexes(id) ON DELETE CASCADE,
 source_run_id INTEGER NOT NULL REFERENCES review_runs(id) ON DELETE CASCADE,
 file_path VARCHAR(1024) NOT NULL, content TEXT NOT NULL, location_json TEXT NOT NULL
);
CREATE INDEX ix_asset_blocks_index_path ON asset_document_blocks(index_id, file_path);
CREATE TABLE asset_document_terms (
 id SERIAL PRIMARY KEY, block_id INTEGER NOT NULL REFERENCES asset_document_blocks(id) ON DELETE CASCADE,
 value VARCHAR(128) NOT NULL
);
CREATE INDEX ix_asset_document_terms_block_id ON asset_document_terms(block_id);
CREATE INDEX ix_asset_terms_value_block ON asset_document_terms(value, block_id);
CREATE TABLE asset_conversations (
 id VARCHAR(64) PRIMARY KEY, token_hash VARCHAR(64) NOT NULL, scope_json TEXT NOT NULL, context_json TEXT NOT NULL,
 expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL
);
CREATE INDEX ix_asset_conversations_expires_at ON asset_conversations(expires_at);
CREATE TABLE asset_questions (
 id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL REFERENCES asset_conversations(id) ON DELETE CASCADE,
 client_request_id VARCHAR(128) NOT NULL, request_hash VARCHAR(64) NOT NULL, request_json TEXT NOT NULL,
 status VARCHAR(32) NOT NULL, result_json TEXT, execution_token VARCHAR(64), error_code VARCHAR(64),
 created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, started_at TIMESTAMP WITHOUT TIME ZONE,
 heartbeat_at TIMESTAMP WITHOUT TIME ZONE, finished_at TIMESTAMP WITHOUT TIME ZONE,
 CONSTRAINT uq_asset_question_request UNIQUE(conversation_id, client_request_id)
);
CREATE INDEX ix_asset_questions_conversation_id ON asset_questions(conversation_id);
CREATE INDEX ix_asset_questions_status_created ON asset_questions(status, created_at);
