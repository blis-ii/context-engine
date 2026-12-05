# Legal Company Brain: camada de armazenamento e Context Engine

Cobre do "guardar" até o Context Engine. Ainda **não** inclui agente de IA (Gemini), API (FastAPI) nem interface.

## Fluxo

```
arquivo original ──► MinIO (guardado pelo hash SHA-256, imutável)
texto extraído   ──► blocos CDR v0 ──► chunks ──► PostgreSQL (texto) + Qdrant (vetores)
registros        ──► PostgreSQL (contratos, versões, aprovações, pessoas, alçadas, fontes)
pergunta         ──► Context Engine ──► regras determinísticas ──► pacote de contexto
```

O status (`APPROVED`, `REVIEW_REQUIRED`, `REJECTED`, `INSUFFICIENT_EVIDENCE`) vem só de `lcb/context_engine/rules.py`.
O Qdrant só recupera passagens como evidência: nunca decide nada.

## Rodar sem Docker (já testado)

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m lcb.cli demo           # tudo em memória, sem dependências
python -m unittest discover -s tests -t .
```

## Rodar com MinIO + PostgreSQL + Qdrant (precisa validar na sua máquina)

```bash
cp .env.example .env             # troque as senhas
pip install -r requirements.txt
docker compose up -d
python -m lcb.cli doctor         # testa cada conexão; envie a saída se algo falhar
python -m lcb.cli init-db
python -m lcb.cli seed
python -m lcb.cli validate CTR-001
python -m lcb.cli context CTR-002 --question "multa por atraso"
python -m lcb.cli ingest meu_contrato.pdf --cdr texto_extraido.json
```

Consoles: MinIO em http://localhost:9001, Qdrant em http://localhost:6333/dashboard.

## Entrada do seu extrator (CDR v0, provisório)

```json
{"schema": "cdr-v0", "blocks": [{"page": 1, "type": "paragraph", "text": "Contrato No: CTR-001"}]}
```

Sem `--cdr`, o pipeline tenta ler o PDF com `pypdf` (só PDFs com texto digital; sem OCR).

## Decisões de projeto

- **Original guardado pelo hash** (`originals/ab/ab12…`): reenviar o mesmo arquivo não duplica; trocar o conteúdo muda a chave.
- **Integridade real:** a cada validação o motor relê o arquivo no MinIO e recalcula o hash. Arquivo ausente ou alterado vira `DOCUMENT_INTEGRITY_FAILURE`.
- **Texto dos chunks no PostgreSQL, vetores no Qdrant**, ligados pelo id do chunk. O Qdrant pode ser reconstruído a qualquer momento (`reindex`).
- **Sem Qdrant**, o motor cai para busca textual do PostgreSQL (`to_tsvector('portuguese')`).
- **Append-only** no PostgreSQL (triggers) para `document`, `contract_version`, `approval`, `document_chunk` e `validation_run`.
- **Valor pertence à versão**, e a alçada é checada contra o valor da versão aprovada.
- **Autorização avaliada na data da aprovação**, com tipo de contrato e limite de valor.
- Neo4j e OpenSearch **não** foram adicionados: as relações são consultas SQL curtas e a busca textual básica já está no PostgreSQL.

## O que foi verificado

- 46 testes automatizados passam (regras T1 a T20, motor, ingestão, idempotência, adulteração de arquivo, busca com e sem vetores).
- **Não executado em ambiente real:** conectores de MinIO, PostgreSQL, Qdrant e `fastembed`. Foram escritos seguindo as APIs oficiais, mas sem serviços rodando para testar. O comando `doctor` existe para isso.
- Com `LCB_EMBEDDER=hashing` a busca é lexical, não semântica. Para busca semântica use `fastembed` (baixa o modelo na primeira execução).

## Pendências de decisão (não assumidas)

Schema definitivo do CDR, permissões de **leitura** por usuário (diferentes da autorização para aprovar), auditoria além de `validation_run`, regras para múltiplos aprovadores e moeda única (BRL) no MVP.

## Entrada `.md` do Legal Company Brain

O backend do Legal Company Brain (repositório `blis-ii/legal-company-brain`) exporta **um `.md` por fonte** (contrato, e-mail, posição do playbook, alteração legal). Este motor só indexa; quem decide acesso e vigência é o backend dele.

```markdown
---
id: email_03_E3            # obrigatório e estável: reingerir substitui, não duplica
tipo: email                # obrigatório: contrato | email | playbook | norma
pasta: ALFA                # obrigatório: a busca filtra por pasta (sem pasta, não indexa)
titulo: "Paulo Moraes → equipe: juros de 2% na Embalix"
contrato: C2               # opcional
data: 2023-11-09
autor: Paulo Moraes
suspeita_injecao: false
---
<texto>
```

```bash
LCB_VECTORS=qdrant QDRANT_URL=path:.data/qdrant QDRANT_COLLECTION=lcb_conhecimento \
LCB_EMBEDDER=fastembed python -m lcb.cli ingest-md ../caminho/para/conhecimento
```

- **Corte:** contratos por item de cláusula (`cl. 8.3`, com o título da cláusula) e por item de anexo (`Anexo I, item 2`); e-mail, posição e alteração inteiros.
- **Payload de cada ponto:** `doc_id, tipo, pasta, titulo, local, data, autor, contrato, suspeita_injecao, texto, embedding_model`.
- **ID do ponto:** `uuid5(NAMESPACE_URL, "<doc_id>#<ordinal>")`; antes de gravar, os pontos antigos do `doc_id` são apagados.
- **Busca:** `search_por_pastas(vetor, pastas, limite)` devolve `(id, score, payload)` só das pastas pedidas; lista de pastas vazia devolve nada.
- **`QDRANT_URL`:** `path:<pasta>` usa o Qdrant local em arquivo (sem Docker), `:memory:` usa memória, e qualquer outro valor é a URL de um servidor.
- **Modelo:** quem consulta precisa usar o mesmo `EMBED_MODEL` (o payload grava `embedding_model` para conferir).
## API, login e permissões

```bash
python -m lcb.cli init-db && python -m lcb.cli seed-access     # usuários FICTÍCIOS
uvicorn --factory lcb.api.app:create_app_from_env --host 127.0.0.1 --port 8000
```

Login: `AUTH_MODE=oidc` (SSO; configure `OIDC_*`) ou `AUTH_MODE=dev` com `LCB_DEV_AUTH_SECRET` (32+ caracteres)
e `python -m lcb.cli dev-token joao@example.com`. A API não recebe senhas.

Pasta (`fontes.acessos`) decide quais contratos a pessoa vê. O perfil decide o que aparece
(proposta a validar, em `lcb/auth/policy.py`):

| Perfil | Status e motivos | Trechos | Valores | Aprovador e evidências | Grafo |
|---|---|---|---|---|---|
| advogado | sim | sim | sim | sim | completo nas suas pastas |
| estagiario | sim | sim | não | não | sem exceções |
| admin | sim | não | não | não | não |

A CLI não aplica permissões: é ferramenta de operação, para quem já tem acesso ao banco.

## Grafo e S3

`graph-sync CTR-001 [--demo]` e `graph-impact law:demo-juros`. Originais no S3 com `LCB_OBJECTS=s3`
(`scripts/aws_setup_bucket.py` cria o bucket).

## Playbook (etapas 3 e 4 do protótipo Spinal)

`python -m lcb.cli init-db && python -m lcb.cli seed-playbook` carrega a carteira FICTÍCIA.

Rotas em `/playbook`: `summary`, `grid`, `positions`, `exceptions`, `alerts`, `graph`, `audit`, `requests`
(leitura, aceitam `?on=AAAA-MM-DD`); gravação em `readings/{contrato}/{posição}`, `requests`,
`requests/{id}/decision`, `positions/{id}/review`, `norms`, `alerts/{id}/feedback`.

Perfis: `socio` decide, revisa posição e registra norma; `advogado` lê, corrige leitura e encaminha;
`estagiario` só vê grade, posições e grafo, sem valores nem exceções. A pasta limita os contratos.

As leituras da etapa de IA entram por `PUT /playbook/readings`. Tudo em `playbook_record`, só acréscimo.

## Login por e-mail e senha

Opcional, junto com o SSO: `PASSWORD_LOGIN=true` e `LCB_SESSION_SECRET` (32+ caracteres).
`python -m lcb.cli init-db`, depois `add-user` e `set-password <email>` (a senha é digitada no terminal).
`POST /auth/login` com `email` e `password` devolve `access_token` (1 hora). Cinco erros bloqueiam a conta
por 15 minutos. Em servidor, só com HTTPS e com limite de requisições por IP.
