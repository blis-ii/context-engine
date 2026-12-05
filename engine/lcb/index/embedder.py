from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    """Embedding lexical determinístico, sem modelo. NÃO é semântico:
    serve para testes e para rodar o sistema offline."""

    def __init__(self, dim: int = 256):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            vec = [0.0] * self.dim
            for tok in re.findall(r"\w{3,}", text.lower()):
                h = int.from_bytes(hashlib.sha256(tok.encode()).digest()[:8], "big")
                vec[h % self.dim] += 1.0
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([x / norm for x in vec])
        return out


class FastEmbedEmbedder:
    """Embeddings semânticos locais (ONNX) via fastembed. Baixa o modelo na primeira execução."""

    def __init__(self, model_name: str, dim: int):
        self.model_name = model_name
        self.dim = dim
        self._model = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self.model_name)
        vectors = [v.tolist() for v in self._model.embed(texts)]
        if vectors and len(vectors[0]) != self.dim:
            raise ValueError(f"EMBED_DIM={self.dim}, mas o modelo gera {len(vectors[0])} dimensões")
        return vectors
