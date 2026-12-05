from __future__ import annotations

import math
import uuid
from typing import Any, Protocol

Point = tuple[str, list[float], dict[str, Any]]
Hit = tuple[str, float, dict[str, Any]]


def point_id(doc_id: str, ordinal: int) -> str:
    """ID estável: reingerir o mesmo trecho substitui o ponto em vez de duplicar."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}#{ordinal}"))


def make_qdrant_client(url: str, api_key: str = "") -> Any:
    """`path:<dir>` = Qdrant local em arquivo (sem Docker); `:memory:` = em memória; senão, servidor."""
    from qdrant_client import QdrantClient

    if url.startswith("path:"):
        return QdrantClient(path=url[len("path:"):])
    if url == ":memory:":
        return QdrantClient(":memory:")
    return QdrantClient(url=url, api_key=api_key or None)


class VectorStore(Protocol):
    def ensure_collection(self, dim: int) -> None: ...
    def upsert(self, points: list[Point]) -> None: ...
    def search(self, vector: list[float], document_ids: list[str], limit: int) -> list[tuple[str, float]]: ...
    def count(self) -> int: ...
    def replace_doc(self, doc_id: str, points: list[Point]) -> None: ...
    def search_por_pastas(self, vector: list[float], pastas: list[str], limit: int) -> list[Hit]: ...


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

    def replace_doc(self, doc_id: str, points: list[Point]) -> None:
        for pid in [pid for pid, (_, payload) in self.points.items() if payload.get("doc_id") == doc_id]:
            del self.points[pid]
        self.upsert(points)

    def search_por_pastas(self, vector: list[float], pastas: list[str], limit: int) -> list[Hit]:
        scored = [(pid, _cosine(vector, vec), payload) for pid, (vec, payload) in self.points.items()
                  if payload.get("pasta") in pastas]
        return sorted(scored, key=lambda x: -x[1])[:limit]


class QdrantVectorStore:
    def __init__(self, url: str, collection: str, api_key: str = ""):
        self.client = make_qdrant_client(url, api_key)
        self.collection = collection

    def ensure_collection(self, dim: int) -> None:
        from qdrant_client import models

        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                self.collection,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            )
            for campo in ("document_id", "doc_id", "pasta", "tipo"):
                self.client.create_payload_index(
                    self.collection, field_name=campo, field_schema=models.PayloadSchemaType.KEYWORD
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

    def replace_doc(self, doc_id: str, points: list[Point]) -> None:
        from qdrant_client import models

        self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(filter=models.Filter(
                must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))]
            )),
        )
        self.upsert(points)

    def search_por_pastas(self, vector: list[float], pastas: list[str], limit: int) -> list[Hit]:
        from qdrant_client import models

        if not pastas:
            return []
        res = self.client.query_points(
            self.collection,
            query=vector,
            query_filter=models.Filter(
                must=[models.FieldCondition(key="pasta", match=models.MatchAny(any=list(pastas)))]
            ),
            limit=limit,
            with_payload=True,
        )
        return [(str(p.id), float(p.score), dict(p.payload or {})) for p in res.points]
