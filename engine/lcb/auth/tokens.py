"""Verificação do token de login. A API não recebe nem guarda senhas.

AUTH_MODE=oidc (padrão): SSO. O front faz o login no provedor (Authorization Code + PKCE) e envia o token
no cabeçalho `Authorization: Bearer`. Aqui só se verifica assinatura, emissor, audiência e validade.
AUTH_MODE=dev: tokens HS256 assinados com um segredo local, emitidos só pela CLI (sem endpoint HTTP).
"""
from __future__ import annotations

import os
import time

import jwt

DEV_ISSUER = "lcb-dev"
DEV_AUDIENCE = "lcb-api"


class AuthError(Exception):
    pass


def _dev_secret() -> str:
    secret = os.environ.get("LCB_DEV_AUTH_SECRET", "")
    if len(secret) < 32:
        raise ValueError("LCB_DEV_AUTH_SECRET precisa ter pelo menos 32 caracteres")
    return secret


class DevVerifier:
    def __init__(self, secret: str):
        self.secret = secret

    def email(self, token: str) -> str:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"], issuer=DEV_ISSUER, audience=DEV_AUDIENCE,
                                options={"require": ["exp", "iss", "aud", "email"]})
        except jwt.PyJWTError as e:
            raise AuthError(type(e).__name__) from e
        return claims["email"]


class OidcVerifier:
    def __init__(self, issuer: str, audience: str, jwks_url: str, trust_email: bool = False, key_client=None):
        if not (issuer and audience and (jwks_url or key_client)):
            raise ValueError("configure OIDC_ISSUER, OIDC_AUDIENCE e OIDC_JWKS_URL")
        self.issuer, self.audience, self.trust_email = issuer, audience, trust_email
        self.keys = key_client or jwt.PyJWKClient(jwks_url)

    def email(self, token: str) -> str:
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256", "ES256"], issuer=self.issuer,
                                audience=self.audience, options={"require": ["exp", "iss", "aud"]})
        except jwt.PyJWTError as e:
            raise AuthError(type(e).__name__) from e
        email = claims.get("email")
        # sem email_verified, só aceita se o escritório controla o diretório (OIDC_TRUST_EMAIL=true)
        if not email or not (claims.get("email_verified") is True or self.trust_email):
            raise AuthError("email ausente ou não verificado")
        return email


def verifier_from_env():
    mode = os.environ.get("AUTH_MODE", "oidc").strip().lower()
    if mode == "dev":
        return DevVerifier(_dev_secret())
    if mode == "oidc":
        g = os.environ.get
        return OidcVerifier(g("OIDC_ISSUER", ""), g("OIDC_AUDIENCE", ""), g("OIDC_JWKS_URL", ""),
                            g("OIDC_TRUST_EMAIL", "false").lower() == "true")
    raise ValueError(f"AUTH_MODE={mode!r} inválido; use oidc ou dev")


def issue_dev_token(email: str, minutes: int = 60) -> str:
    if os.environ.get("AUTH_MODE", "").lower() != "dev":
        raise ValueError("tokens de desenvolvimento só com AUTH_MODE=dev")
    now = int(time.time())
    return jwt.encode({"email": email, "iss": DEV_ISSUER, "aud": DEV_AUDIENCE, "iat": now, "exp": now + minutes * 60},
                      _dev_secret(), algorithm="HS256")
