from __future__ import annotations

import argparse
import dataclasses
import getpass
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

from lcb.auth.passwords import PostgresCredentials, hash_password
from lcb.auth.policy import PROFILES
from lcb.auth.tokens import issue_dev_token
from lcb.auth.users import DEMO_USERS, add_user, seed_demo_access, seed_playbook_access
from lcb.config import Settings, load_env_files
from lcb.context_engine.engine import ContextEngine, ContractNotFound
from lcb.graph.core import impact
from lcb.graph.sample import seed_graph
from lcb.graph.store import InMemoryGraph, PostgresGraph, sync_contract
from lcb.ingestion.cdr import blocks_from_json
from lcb.ingestion.markdown import ingerir_pasta
from lcb.ingestion.pipeline import ingest_document, reindex_document
from lcb.sample_data import seed
from lcb.playbook.sample import CONTRACTS, seed_playbook
from lcb.playbook.store import PostgresPlaybook
from lcb.services import Services, build_services
from lcb.storage.postgres import PostgresRepository


def _dump(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def cmd_demo(_: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        s = Settings(repo="memory", objects="local", local_dir=tmp, vectors="memory", embedder="hashing")
        services = build_services(s)
        expected = seed(services)
        engine = ContextEngine(services)
        ok = True
        print("Validação dos contratos sintéticos (tudo em memória, sem Docker):\n")
        for ext, want in expected.items():
            r = engine.validate(ext)
            flag = "OK " if r.status == want else "ERRO"
            ok &= r.status == want
            print(f"[{flag}] {ext}: {r.status:<22} motivos={r.reason_codes}")
        print("\nContexto de CTR-001 para a pergunta 'multa por atraso':\n")
        ctx = engine.build_context("CTR-001", "multa por atraso na entrega", top_k=1)
        _dump({"status": ctx["validation"]["status"], "retrieval": ctx["retrieval"], "passages": ctx["passages"]})
        return 0 if ok else 1


def _services() -> Services:
    return build_services(Settings.from_env())


def cmd_init_db(_: argparse.Namespace) -> int:
    _services().repo.init_schema()
    print("schema aplicado")
    return 0


def cmd_seed(_: argparse.Namespace) -> int:
    _dump(seed(_services()))
    return 0


def _graph(services: Services):
    return PostgresGraph(services.repo) if isinstance(services.repo, PostgresRepository) else InMemoryGraph()


def cmd_graph_sync(a: argparse.Namespace) -> int:
    services = _services()
    graph = _graph(services)
    for ext in a.contracts:
        print(f"{ext}: {sync_contract(graph, services.repo, ext)} nós")
    if a.demo:
        seed_graph(graph, a.contracts)
        print("cenário fictício do grafo carregado")
    return 0


def cmd_graph_impact(a: argparse.Namespace) -> int:
    nodes, edges = _graph(_services()).load(a.node)
    if a.node not in nodes:
        print(f"nó {a.node!r} não encontrado", file=sys.stderr)
        return 2
    _dump(impact(nodes, edges, a.node, date.today()))
    return 0


def cmd_seed_access(_: argparse.Namespace) -> int:
    seed_demo_access(_services().repo)
    print("usuários e pastas fictícios carregados: " + ", ".join(u[1] for u in DEMO_USERS))
    return 0


def cmd_seed_playbook(_: argparse.Namespace) -> int:
    repo = _services().repo
    print(f"{seed_playbook(PostgresPlaybook(repo))} registros fictícios gravados")
    seed_playbook_access(repo, CONTRACTS)
    print("pastas e acessos da carteira configurados")
    return 0


def cmd_add_user(a: argparse.Namespace) -> int:
    try:
        add_user(_services().repo, a.email, a.name, a.role, a.folder)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print(f"cadastrado: perfil {a.role}, pastas {a.folder or 'nenhuma'}")
    return 0


def cmd_set_password(a: argparse.Namespace) -> int:
    # digitada no terminal, sem eco; nunca como argumento (ficaria no histórico)
    first = getpass.getpass("Nova senha (12+ caracteres): ")
    if first != getpass.getpass("Repita a senha: "):
        print("as senhas não conferem", file=sys.stderr)
        return 2
    try:
        PostgresCredentials(_services().repo).set(a.email, hash_password(first))
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2
    print("senha definida")
    return 0


def cmd_dev_token(a: argparse.Namespace) -> int:
    print(issue_dev_token(a.email, a.minutes))
    return 0


def cmd_ingest(a: argparse.Namespace) -> int:
    path = Path(a.file)
    blocks = blocks_from_json(Path(a.cdr).read_bytes()) if a.cdr else None
    res = ingest_document(_services(), path.read_bytes(), path.name, a.mime, blocks)
    _dump(res.__dict__)
    return 0


def cmd_ingest_md(a: argparse.Namespace) -> int:
    # Só vetores e embedder: o .md não passa pelo PostgreSQL nem pelo armazenamento de originais.
    load_env_files()
    s = dataclasses.replace(Settings.from_env(), repo="memory", objects="local")
    if s.vectors == "none":
        print("defina LCB_VECTORS=qdrant (ou memory) para o ingest-md", file=sys.stderr)
        return 2
    _dump(ingerir_pasta(build_services(s), Path(a.raiz)))
    return 0


def cmd_reindex(a: argparse.Namespace) -> int:
    print(f"{reindex_document(_services(), a.document_id)} chunks reindexados")
    return 0


def cmd_validate(a: argparse.Namespace) -> int:
    try:
        _dump(ContextEngine(_services()).validate(a.contract, record=not a.no_record).to_dict())
    except ContractNotFound:
        print(f"contrato {a.contract!r} não encontrado", file=sys.stderr)
        return 2
    return 0


def cmd_context(a: argparse.Namespace) -> int:
    try:
        _dump(ContextEngine(_services()).build_context(a.contract, a.question, a.top_k, record=not a.no_record))
    except ContractNotFound:
        print(f"contrato {a.contract!r} não encontrado", file=sys.stderr)
        return 2
    return 0


def cmd_doctor(_: argparse.Namespace) -> int:
    s = Settings.from_env()
    print(f"repo={s.repo} objects={s.objects} vectors={s.vectors} embedder={s.embedder}")
    failed = False

    def step(name: str, fn) -> None:
        nonlocal failed
        try:
            print(f"[OK]   {name}: {fn()}")
        except Exception as e:
            failed = True
            print(f"[FALHA] {name}: {type(e).__name__}: {e}")

    holder: dict = {}

    def objects():
        holder["svc"] = build_services(s)
        o = holder["svc"].objects
        o.put("healthcheck/probe", b"ok")
        return f"escrita/leitura ok (existe={o.exists('healthcheck/probe')}, bytes={o.get('healthcheck/probe')!r})"

    step("armazenamento de objetos + serviços", objects)
    if "svc" in holder:
        step("banco relacional", lambda: f"consulta ok ({holder['svc'].repo.get_contract_bundle('__probe__')})")
        if holder["svc"].vectors is not None:
            step("busca vetorial", lambda: f"{holder['svc'].vectors.count()} pontos")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    load_env_files()
    p = argparse.ArgumentParser(prog="lcb")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="roda tudo em memória, sem Docker").set_defaults(fn=cmd_demo)
    sub.add_parser("doctor", help="testa as conexões configuradas").set_defaults(fn=cmd_doctor)
    sub.add_parser("init-db", help="aplica o schema no banco").set_defaults(fn=cmd_init_db)
    sub.add_parser("seed", help="carrega os dados sintéticos").set_defaults(fn=cmd_seed)
    gs = sub.add_parser("graph-sync", help="projeta contratos no grafo")
    gs.add_argument("contracts", nargs="+")
    gs.add_argument("--demo", action="store_true", help="adiciona o cenário fictício de dependências")
    gs.set_defaults(fn=cmd_graph_sync)
    gi = sub.add_parser("graph-impact", help="o que depende deste nó? ex.: law:demo-juros")
    gi.add_argument("node")
    gi.set_defaults(fn=cmd_graph_impact)
    sub.add_parser("seed-access", help="usuários e pastas fictícios").set_defaults(fn=cmd_seed_access)
    sub.add_parser("seed-playbook", help="carteira fictícia do playbook").set_defaults(fn=cmd_seed_playbook)
    au = sub.add_parser("add-user", help="cadastra quem pode entrar pelo SSO")
    au.add_argument("email")
    au.add_argument("--name", required=True)
    au.add_argument("--role", required=True, choices=sorted(PROFILES))
    au.add_argument("--folder", action="append", default=[], help="repita para várias pastas")
    au.set_defaults(fn=cmd_add_user)
    sp = sub.add_parser("set-password", help="define a senha de uma pessoa cadastrada")
    sp.add_argument("email")
    sp.set_defaults(fn=cmd_set_password)
    dt = sub.add_parser("dev-token", help="token de teste (só com AUTH_MODE=dev)")
    dt.add_argument("email")
    dt.add_argument("--minutes", type=int, default=60)
    dt.set_defaults(fn=cmd_dev_token)
    i = sub.add_parser("ingest", help="guarda um arquivo e seu texto")
    i.add_argument("file")
    i.add_argument("--cdr", help="JSON no formato cdr-v0 com o texto já extraído")
    i.add_argument("--mime", default="application/pdf")
    i.set_defaults(fn=cmd_ingest)
    im = sub.add_parser("ingest-md", help="indexa os .md do Legal Company Brain (um por fonte)")
    im.add_argument("raiz")
    im.set_defaults(fn=cmd_ingest_md)
    r = sub.add_parser("reindex", help="reenvia os chunks de um documento ao Qdrant")
    r.add_argument("document_id")
    r.set_defaults(fn=cmd_reindex)
    v = sub.add_parser("validate", help="valida a aprovação de um contrato")
    v.add_argument("contract")
    v.add_argument("--no-record", action="store_true")
    v.set_defaults(fn=cmd_validate)
    c = sub.add_parser("context", help="monta o pacote de contexto de um contrato")
    c.add_argument("contract")
    c.add_argument("--question")
    c.add_argument("--top-k", type=int, default=5)
    c.add_argument("--no-record", action="store_true")
    c.set_defaults(fn=cmd_context)
    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
