from __future__ import annotations

from dataclasses import dataclass, field

from lcb.domain import Chunk, Document, new_id
from lcb.ingestion.cdr import Block, blocks_from_pdf, chunk_blocks, extract_header_fields
from lcb.services import Services
from lcb.storage.objects import original_key, sha256_hex

BATCH = 64


@dataclass
class IngestResult:
    document_id: str
    sha256: str
    deduplicated: bool
    chunk_count: int
    indexed: bool
    extracted_fields: dict
    warnings: list[str] = field(default_factory=list)


def index_chunks(services: Services, chunks: list[Chunk]) -> bool:
    if services.vectors is None or services.embedder is None or not chunks:
        return False
    for i in range(0, len(chunks), BATCH):
        batch = chunks[i:i + BATCH]
        vectors = services.embedder.embed([c.text for c in batch])
        services.vectors.upsert([
            (c.id, v, {"document_id": c.document_id, "ordinal": c.ordinal, "page": c.page})
            for c, v in zip(batch, vectors)
        ])
    return True


def reindex_document(services: Services, document_id: str) -> int:
    chunks = services.repo.list_chunks(document_id)
    index_chunks(services, chunks)
    return len(chunks)


def ingest_document(
    services: Services,
    data: bytes,
    filename: str,
    mime_type: str = "application/pdf",
    blocks: list[Block] | None = None,
) -> IngestResult:
    warnings: list[str] = []
    sha = sha256_hex(data)
    key = original_key(sha)
    services.objects.put(key, data, mime_type)

    if blocks is None:
        try:
            blocks = blocks_from_pdf(data) if mime_type == "application/pdf" else []
        except ImportError:
            blocks = []
            warnings.append("pypdf não instalado: documento guardado sem texto extraído")
        if not blocks:
            warnings.append("nenhum texto extraído; forneça o CDR ou use um PDF com texto digital")

    fields = extract_header_fields(blocks)
    doc, created = services.repo.save_document(
        Document(new_id(), sha, key, mime_type, filename, len(data), fields)
    )
    if not created:
        existing = services.repo.list_chunks(doc.id)
        # ingestão interrompida deixa documento sem trechos: completa em vez de ignorar
        if existing or not blocks:
            return IngestResult(doc.id, sha, True, len(existing), False, doc.extracted_fields, warnings)

    chunks = chunk_blocks(doc.id, blocks)
    services.repo.save_chunks(chunks)
    indexed = index_chunks(services, chunks)
    return IngestResult(doc.id, sha, not created, len(chunks), indexed, fields, warnings)
