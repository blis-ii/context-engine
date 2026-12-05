"""API HTTP do Context Engine com autenticação e filtro por pasta e perfil.

Rodar:  uvicorn --factory lcb.api.app:create_app_from_env --host 127.0.0.1 --port 8000
"""
from __future__ import annotations

import logging
import os
from datetime import date

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr

from lcb.api.playbook_routes import router as playbook_router
from lcb.auth.passwords import MAX_LENGTH, SESSION_SECONDS, PasswordAuth, PostgresCredentials
from lcb.auth.policy import User, filter_context, filter_impact, filter_validation
from lcb.auth.tokens import AuthError, verifier_from_env
from lcb.auth.users import PostgresUsers
from lcb.config import Settings, load_env_files
from lcb.context_engine.engine import ContextEngine, ContractNotFound
from lcb.graph.core import impact
from lcb.graph.store import PostgresGraph
from lcb.playbook.store import PostgresPlaybook
from lcb.services import Services, build_services

log = logging.getLogger("lcb.api")


class ContextRequest(BaseModel):
    question: str | None = Field(None, max_length=1000)
    top_k: int = Field(5, ge=1, le=20)


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr = Field(max_length=MAX_LENGTH)  # SecretStr não aparece em logs nem em erros


def create_app(services: Services, users, graph, verifier, cors_origins: list[str] | None = None,
               playbook=None, passwords=None) -> FastAPI:
    app = FastAPI(title="Legal Company Brain API")

    @app.exception_handler(RequestValidationError)
    def invalid_request(_, exc: RequestValidationError) -> JSONResponse:
        # o padrão do FastAPI devolve o valor recebido; aqui só o campo e o motivo
        return JSONResponse({"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}, 422)

    if cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=cors_origins, allow_methods=["GET", "POST", "PUT"],
                           allow_headers=["Authorization", "Content-Type"])
    engine = ContextEngine(services)
    bearer = HTTPBearer(auto_error=False)

    def current_user(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
        if cred is None:
            raise HTTPException(401, "login necessário", {"WWW-Authenticate": "Bearer"})
        try:
            try:
                email = verifier.email(cred.credentials)
            except AuthError:
                if passwords is None:
                    raise
                email = passwords.email(cred.credentials)  # sessão de e-mail e senha
        except AuthError as e:
            log.warning("token recusado: %s", e)
            raise HTTPException(401, "token inválido", {"WWW-Authenticate": "Bearer"}) from e
        user = users.get(email)
        if user is None:
            raise HTTPException(403, "usuário sem cadastro")
        return user

    def allowed(contract: str, user: User = Depends(current_user)) -> User:
        # mesma resposta para "não existe" e "não pode ver": não revela quais contratos existem
        if not user.can_see(contract):
            raise HTTPException(404, "contrato não encontrado")
        return user

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if passwords is not None:
        @app.post("/auth/login")
        def login(body: LoginRequest) -> dict:
            try:
                session = passwords.login(body.email, body.password.get_secret_value())
            except AuthError as e:
                log.warning("login por senha recusado")
                raise HTTPException(401, "e-mail ou senha inválidos") from e
            return {"access_token": session, "token_type": "bearer", "expires_in": SESSION_SECONDS}

    @app.get("/me")
    def me(user: User = Depends(current_user)) -> dict:
        p = user.profile
        return {"name": user.name, "email": user.email, "role": user.role, "contracts": sorted(user.contracts),
                "permissions": {"passages": p.passages, "money": p.money, "approval_details": p.approval_details}}

    @app.get("/contracts/{contract}/validation")
    def validation(contract: str, user: User = Depends(allowed)) -> dict:
        try:
            result = engine.validate(contract)
        except ContractNotFound as e:
            raise HTTPException(404, "contrato não encontrado") from e
        return filter_validation(result.to_dict(), user.profile)

    @app.post("/contracts/{contract}/context")
    def context(contract: str, body: ContextRequest, user: User = Depends(allowed)) -> dict:
        # sem direito a trechos, a busca nem é executada
        question = body.question if user.profile.passages else None
        try:
            package = engine.build_context(contract, question, body.top_k)
        except ContractNotFound as e:
            raise HTTPException(404, "contrato não encontrado") from e
        return filter_context(package, user.profile)

    @app.get("/graph/impact/{node_id}")
    def graph_impact(node_id: str, user: User = Depends(current_user)) -> dict:
        kind, _, key = node_id.partition(":")
        if kind not in user.profile.graph_kinds or (kind == "contract" and not user.can_see(key)):
            raise HTTPException(404, "nó não encontrado")
        nodes, edges = graph.load(node_id)
        if node_id not in nodes:
            raise HTTPException(404, "nó não encontrado")
        return filter_impact(impact(nodes, edges, node_id, date.today()), user)

    if playbook is not None:
        app.include_router(playbook_router(playbook, current_user))
    return app


def create_app_from_env() -> FastAPI:
    load_env_files()
    services = build_services(Settings.from_env())
    passwords = None
    if os.environ.get("PASSWORD_LOGIN", "false").strip().lower() == "true":
        passwords = PasswordAuth(PostgresCredentials(services.repo), os.environ.get("LCB_SESSION_SECRET", ""))
    origins = [o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()]
    return create_app(services, PostgresUsers(services.repo), PostgresGraph(services.repo), verifier_from_env(), origins,
                      PostgresPlaybook(services.repo), passwords)
