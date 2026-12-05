-- Grafo de dependências no tempo. Nós e arestas têm ID legível "tipo:chave".
-- Aresta origem -> destino significa "destino depende de origem". Somente acréscimo nas arestas.
CREATE TABLE IF NOT EXISTS graph_node (
    id text PRIMARY KEY CHECK (id ~ '^[a-z_]+:.+$'),
    kind text NOT NULL,
    label text NOT NULL,
    reviewed_on date,
    changed_on date,
    valid_until date,
    ref jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE TABLE IF NOT EXISTS graph_edge (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id text NOT NULL REFERENCES graph_node(id),
    target_id text NOT NULL REFERENCES graph_node(id),
    relation text NOT NULL,
    method text NOT NULL CHECK (method IN ('rule', 'ai', 'manual')),
    status text NOT NULL CHECK (status IN ('confirmed', 'suggested')),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (method <> 'ai' OR status <> 'confirmed'),
    UNIQUE (source_id, target_id, relation, status)
);
CREATE INDEX IF NOT EXISTS graph_edge_source ON graph_edge(source_id);
CREATE INDEX IF NOT EXISTS graph_edge_target ON graph_edge(target_id);
DROP TRIGGER IF EXISTS graph_edge_append_only ON graph_edge;
CREATE TRIGGER graph_edge_append_only BEFORE UPDATE OR DELETE ON graph_edge
    FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
