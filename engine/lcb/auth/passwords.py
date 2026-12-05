"""Login por e-mail e senha: hash scrypt, bloqueio por tentativas e token de sessão curto."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from datetime import datetime, timedelta, timezone

import jwt

from lcb.auth.tokens import AuthError

MIN_LENGTH, MAX_LENGTH = 12, 128
MAX_FAILURES, LOCK = 5, timedelta(minutes=15)
ISSUER, AUDIENCE, SESSION_SECONDS = "lcb-password", "lcb-api", 3600
_N, _R, _P = 2**14, 8, 5


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError(f"a senha precisa ter entre {MIN_LENGTH} e {MAX_LENGTH} caracteres")
    salt = os.urandom(16)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(_scrypt(password, salt, _N, _R, _P))}"


def verify_password(password: str, stored: str) -> bool:
    _, n, r, p, salt, expected = stored.split("$")
    got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(got, base64.b64decode(expected))


# usado quando o e-mail não existe, para a resposta levar o mesmo tempo
_DUMMY = hash_password("senha-inexistente-apenas-para-tempo")


class InMemoryCredentials:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def set(self, email: str, password_hash: str) -> None:
        self.rows[email.lower()] = {"hash": password_hash, "failures": 0, "locked_until": None}

    def get(self, email: str) -> dict | None:
        return self.rows.get(email.lower())

    def register_failure(self, email: str, now: datetime) -> None:
        row = self.rows[email.lower()]
        row["failures"] += 1
        if row["failures"] >= MAX_FAILURES:
            row.update(failures=0, locked_until=now + LOCK)

    def reset(self, email: str) -> None:
        self.rows[email.lower()].update(failures=0, locked_until=None)


class PostgresCredentials:
    _PERSON = "(SELECT id FROM fontes.pessoas WHERE lower(email) = lower(%s))"

    def __init__(self, repo):
        self.repo = repo

    def set(self, email: str, password_hash: str) -> None:
        with self.repo._conn() as c:
            person = c.execute("SELECT id FROM fontes.pessoas WHERE lower(email) = lower(%s)", (email,)).fetchone()
            if person is None:
                raise ValueError("pessoa não cadastrada: use add-user antes")
            c.execute("""INSERT INTO fontes.credenciais(pessoa_id, senha_hash) VALUES (%s, %s)
                         ON CONFLICT (pessoa_id) DO UPDATE SET senha_hash = excluded.senha_hash,
                             falhas = 0, bloqueado_ate = NULL, atualizado_em = now()""",
                      (person["id"], password_hash))

    def get(self, email: str) -> dict | None:
        with self.repo._conn() as c:
            r = c.execute(f"""SELECT senha_hash, falhas, bloqueado_ate FROM fontes.credenciais
                              WHERE pessoa_id = {self._PERSON}""", (email,)).fetchone()
        return None if r is None else {"hash": r["senha_hash"], "failures": r["falhas"],
                                       "locked_until": r["bloqueado_ate"]}

    def register_failure(self, email: str, now: datetime) -> None:
        # um único UPDATE: tentativas simultâneas não se sobrescrevem
        with self.repo._conn() as c:
            c.execute(f"""UPDATE fontes.credenciais SET
                              bloqueado_ate = CASE WHEN falhas + 1 >= %s THEN %s ELSE bloqueado_ate END,
                              falhas = CASE WHEN falhas + 1 >= %s THEN 0 ELSE falhas + 1 END
                          WHERE pessoa_id = {self._PERSON}""", (MAX_FAILURES, now + LOCK, MAX_FAILURES, email))

    def reset(self, email: str) -> None:
        with self.repo._conn() as c:
            c.execute(f"UPDATE fontes.credenciais SET falhas = 0, bloqueado_ate = NULL WHERE pessoa_id = {self._PERSON}",
                      (email,))


class PasswordAuth:
    def __init__(self, credentials, secret: str):
        if len(secret) < 32:
            raise ValueError("LCB_SESSION_SECRET precisa ter pelo menos 32 caracteres")
        self.credentials, self.secret = credentials, secret

    def login(self, email: str, password: str, now: datetime | None = None) -> str:
        """Devolve o token. Qualquer falha gera o mesmo erro: não revela se o e-mail existe."""
        now = now or datetime.now(timezone.utc)
        row = self.credentials.get(email)
        locked = bool(row and row["locked_until"] and row["locked_until"] > now)
        ok = verify_password(password, row["hash"] if row else _DUMMY)
        if row is None or locked:
            raise AuthError("login recusado")
        if not ok:
            self.credentials.register_failure(email, now)
            raise AuthError("login recusado")
        self.credentials.reset(email)
        issued = int(time.time())
        return jwt.encode({"email": email.lower(), "iss": ISSUER, "aud": AUDIENCE, "iat": issued,
                           "exp": issued + SESSION_SECONDS}, self.secret, algorithm="HS256")

    def email(self, token: str) -> str:
        try:
            claims = jwt.decode(token, self.secret, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                                options={"require": ["exp", "iss", "aud", "email"]})
        except jwt.PyJWTError as e:
            raise AuthError(type(e).__name__) from e
        return claims["email"]
