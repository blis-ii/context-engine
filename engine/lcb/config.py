from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_BACKENDS = ("memory", "postgres")
OBJECT_BACKENDS = ("local", "minio", "s3")
VECTOR_BACKENDS = ("none", "memory", "qdrant")
EMBEDDERS = ("hashing", "fastembed")


def load_env_file(path: str = ".env") -> None:
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


ENV_FILES = (".env.local", ".env")


def load_env_files(paths: tuple[str, ...] = ENV_FILES) -> None:
    """Carrega os arquivos em ordem; o primeiro a definir uma chave vence.

    Variáveis já presentes no ambiente do processo nunca são sobrescritas.
    `.env.local` é gerado pelo Neon CLI (`neon init` / `neon checkout`) com
    DATABASE_URL e afins; `.env` guarda o restante da configuração local.
    """
    for path in paths:
        load_env_file(path)


def _choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
    value = os.environ.get(name, default).strip().lower()
    if value not in allowed:
        raise ValueError(f"{name}={value!r} inválido; use um de {allowed}")
    return value


@dataclass(frozen=True)
class Settings:
    repo: str = "memory"
    database_url: str = ""
    objects: str = "local"
    local_dir: str = ".data/objects"
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = ""
    minio_secret_key: str = ""
    minio_bucket: str = "lcb-originals"
    minio_secure: bool = False
    s3_bucket: str = ""
    s3_region: str = "sa-east-1"
    qdrant_api_key: str = ""
    vectors: str = "none"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "lcb_chunks"
    embedder: str = "hashing"
    embed_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embed_dim: int = 384

    @classmethod
    def from_env(cls) -> "Settings":
        g = os.environ.get
        return cls(
            repo=_choice("LCB_REPO", "memory", REPO_BACKENDS),
            database_url=g("DATABASE_URL", ""),
            objects=_choice("LCB_OBJECTS", "local", OBJECT_BACKENDS),
            local_dir=g("LCB_LOCAL_DIR", ".data/objects"),
            minio_endpoint=g("MINIO_ENDPOINT", "localhost:9000"),
            minio_access_key=g("MINIO_ACCESS_KEY", ""),
            minio_secret_key=g("MINIO_SECRET_KEY", ""),
            minio_bucket=g("MINIO_BUCKET", "lcb-originals"),
            minio_secure=g("MINIO_SECURE", "false").lower() == "true",
            s3_bucket=g("S3_BUCKET", ""),
            s3_region=g("S3_REGION", "sa-east-1"),
            qdrant_api_key=g("QDRANT_API_KEY", ""),
            vectors=_choice("LCB_VECTORS", "none", VECTOR_BACKENDS),
            qdrant_url=g("QDRANT_URL", "http://localhost:6333"),
            qdrant_collection=g("QDRANT_COLLECTION", "lcb_chunks"),
            embedder=_choice("LCB_EMBEDDER", "hashing", EMBEDDERS),
            embed_model=g("EMBED_MODEL", cls.embed_model),
            embed_dim=int(g("EMBED_DIM", str(cls.embed_dim))),
        )
