-- Login por e-mail e senha. Só o hash (scrypt) é guardado; a pessoa e o perfil vêm de fontes.pessoas.
CREATE TABLE IF NOT EXISTS fontes.credenciais (
    pessoa_id bigint PRIMARY KEY REFERENCES fontes.pessoas(id),
    senha_hash text NOT NULL,
    falhas integer NOT NULL DEFAULT 0,
    bloqueado_ate timestamptz,
    atualizado_em timestamptz NOT NULL DEFAULT now()
);
