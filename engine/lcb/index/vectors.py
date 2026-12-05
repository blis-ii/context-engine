from __future__ import annotations

import math
from typing import Any, Protocol

Point = tuple[str, list[float], dict[str, Any]]


class VectorStore(Protocol):
    def ensure_collection(self, dim: int) -> None: ...
    def upsert(self, points: list[Point]) -> None: ...
    def search(self, vector: list[float], document_ids: list[str], limit: int) -> list[tuple[str, float]]: ...
    def count(self) -> int: ...


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (na * nb)


class InMemoryVectorStore:
    def __init__(self) -> None:
        self.points: dict[str, tuple[list[float], dict[str, Any]]] = {}

    def ensure_collection(self, dim: int) -> None:
        return None

    def upsert(self, points: list[Point]) -> None:
        for pid, vec, payload in points:
            self.points[pid] = (vec, payload)

    def search(self, vector: list[float], document_ids: list[str], limit: int) -> list[tuple[str, float]]:
        scored = [(pid, _cosine(vector, vec)) for pid, (vec, payload) in self.points.items()
                  if payload.get("document_id") in document_ids]
        return sorted(scored, key=lambda x: -x[1])[:limit]

    def count(self) -> int:
        return len(self.points)


class QdrantVectorStore:
    def __init__(self, url: str, collection: str, api_key: str = ""):
        from qdrant_client import QdrantClient

        self.client = QdrantClient(url=url, api_key=api_key or None)
        self.collection = collection

    def ensure_collection(self, dim: int) -> None:
        from qdrant_client import models

        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                self.collection,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            )
            self.client.create_payload_index(
                self.collection, field_name="document_id", field_schema=models.PayloadSchemaType.KEYWORD
            )
        else:
            info = self.client.get_collection(self.collection)
            size = info.config.params.vectors.size
            if size != dim:
                raise ValueError(f"coleção {self.collection!r} tem {size} dimensões; o embedder gera {dim}")

    def upsert(self, points: list[Point]) -> None:
        from qdrant_client import models

        if points:
            self.client.upsert(
                self.collection,
                points=[models.PointStruct(id=pid, vector=vec, payload=payload) for pid, vec, payload in points],
            )

    def search(self, vector: list[float], document_ids: list[str], limit: int) -> list[tuple[str, float]]:
        from qdrant_client import models

        res = self.client.query_points(
            self.collection,
            query=vector,
            query_filter=models.Filter(
                must=[models.FieldCondition(key="document_id", match=models.MatchAny(any=document_ids))]
            ),
            limit=limit,
            with_payload=False,
        )
        return [(str(p.id), float(p.score)) for p in res.points]

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count
