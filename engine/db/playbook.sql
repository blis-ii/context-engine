-- Playbook, exceções, leituras, decisões e auditoria: somente acréscimo.
CREATE TABLE IF NOT EXISTS playbook_record (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('client','contract','position','norm','exception','reading','request','alert')),
    key text NOT NULL,
    data jsonb NOT NULL,
    actor text NOT NULL,
    action text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS playbook_record_key ON playbook_record(kind, key, id);
DROP TRIGGER IF EXISTS playbook_record_append_only ON playbook_record;
CREATE TRIGGER playbook_record_append_only BEFORE UPDATE OR DELETE ON playbook_record
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- Perfil "socio" (decide desvios e revisa o playbook).
ALTER TABLE fontes.pessoas DROP CONSTRAINT IF EXISTS pessoas_papel_check;
ALTER TABLE fontes.pessoas ADD CONSTRAINT pessoas_papel_check
    CHECK (papel IN ('socio', 'advogado', 'estagiario', 'admin'));
