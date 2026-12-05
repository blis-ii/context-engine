CREATE TABLE IF NOT EXISTS client (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS person (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    role_title text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document (
    id uuid PRIMARY KEY,
    sha256 char(64) NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    storage_key text NOT NULL,
    mime_type text NOT NULL,
    original_filename text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    extracted_fields jsonb NOT NULL DEFAULT '{}'::jsonb,
    ingested_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source (
    id uuid PRIMARY KEY,
    source_type text NOT NULL CHECK (source_type IN ('DOCUMENT', 'EMAIL', 'SYSTEM_RECORD', 'MANUAL')),
    reference text NOT NULL,
    document_id uuid REFERENCES document(id),
    captured_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS contract (
    id uuid PRIMARY KEY,
    external_id text NOT NULL UNIQUE,
    client_id uuid NOT NULL REFERENCES client(id),
    contract_type text NOT NULL,
    current_version_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS contract_version (
    id uuid PRIMARY KEY,
    contract_id uuid NOT NULL REFERENCES contract(id),
    version_number integer NOT NULL CHECK (version_number > 0),
    document_id uuid NOT NULL REFERENCES document(id),
    value_amount numeric(18, 2) CHECK (value_amount >= 0),
    value_currency char(3) NOT NULL DEFAULT 'BRL',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (contract_id, version_number),
    UNIQUE (contract_id, id)
);

DO $$ BEGIN
    ALTER TABLE contract ADD CONSTRAINT contract_current_version_fk
        FOREIGN KEY (id, current_version_id) REFERENCES contract_version (contract_id, id);
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS approval (
    id uuid PRIMARY KEY,
    contract_version_id uuid NOT NULL REFERENCES contract_version(id),
    person_id uuid NOT NULL REFERENCES person(id),
    approval_date date NOT NULL,
    approval_status text NOT NULL CHECK (approval_status IN ('APPROVED', 'REJECTED')),
    approved_document_sha256 char(64) CHECK (approved_document_sha256 ~ '^[0-9a-f]{64}$'),
    source_id uuid REFERENCES source(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS approval_authority (
    id bigserial PRIMARY KEY,
    person_id uuid NOT NULL REFERENCES person(id),
    contract_type text NOT NULL,
    max_value numeric(18, 2) CHECK (max_value >= 0),
    currency char(3) NOT NULL DEFAULT 'BRL',
    valid_from date NOT NULL,
    valid_until date,
    CHECK (valid_until IS NULL OR valid_until > valid_from)
);

CREATE TABLE IF NOT EXISTS document_chunk (
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL REFERENCES document(id),
    ordinal integer NOT NULL,
    page integer,
    block_type text NOT NULL,
    text text NOT NULL,
    UNIQUE (document_id, ordinal)
);

CREATE INDEX IF NOT EXISTS document_chunk_fts
    ON document_chunk USING gin (to_tsvector('portuguese', text));

CREATE TABLE IF NOT EXISTS validation_run (
    id bigserial PRIMARY KEY,
    contract_id uuid NOT NULL REFERENCES contract(id),
    evaluated_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('APPROVED', 'REVIEW_REQUIRED', 'REJECTED', 'INSUFFICIENT_EVIDENCE')),
    reason_codes text[] NOT NULL DEFAULT '{}',
    result jsonb NOT NULL,
    rule_set_version text NOT NULL
);

CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'tabela % é append-only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['document', 'contract_version', 'approval', 'document_chunk', 'validation_run']
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS %I_append_only ON %I', t, t);
        EXECUTE format('CREATE TRIGGER %I_append_only BEFORE UPDATE OR DELETE ON %I
                        FOR EACH ROW EXECUTE FUNCTION forbid_mutation()', t, t);
    END LOOP;
END $$;
