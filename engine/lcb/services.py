from __future__ import annotations

from dataclasses import dataclass

from lcb.config import Settings
from lcb.index.embedder import Embedder, FastEmbedEmbedder, HashingEmbedder
from lcb.index.vectors import InMemoryVectorStore, QdrantVectorStore, VectorStore
from lcb.storage.objects import LocalObjectStore, MinioObjectStore, ObjectStore, S3ObjectStore
from lcb.storage.postgres import PostgresRepository
from lcb.storage.repository import InMemoryRepository, Repository


@dataclass
class Services:
    repo: Repository
    objects: ObjectStore
    vectors: VectorStore | None = None
    embedder: Embedder | None = None


def build_services(s: Settings) -> Services:
    repo: Repository = PostgresRepository(s.database_url) if s.repo == "postgres" else InMemoryRepository()
    objects: ObjectStore
    if s.objects == "s3":
        objects = S3ObjectStore(s.s3_bucket, s.s3_region)
    elif s.objects == "minio":
        objects = MinioObjectStore(s.minio_endpoint, s.minio_access_key, s.minio_secret_key, s.minio_bucket,
                                   s.minio_secure)
    else:
        objects = LocalObjectStore(s.local_dir)
    vectors: VectorStore | None = None
    embedder: Embedder | None = None
    if s.vectors != "none":
        embedder = (FastEmbedEmbedder(s.embed_model, s.embed_dim) if s.embedder == "fastembed"
                    else HashingEmbedder())
        vectors = (QdrantVectorStore(s.qdrant_url, s.qdrant_collection, s.qdrant_api_key) if s.vectors == "qdrant"
                   else InMemoryVectorStore())
        vectors.ensure_collection(embedder.dim)
    return Services(repo, objects, vectors, embedder)
