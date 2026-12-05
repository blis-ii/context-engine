"""CDR v0 (provisório): lista de blocos com página, tipo e texto.
O schema definitivo do CDR continua em aberto e deve ser definido com mais formatos."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from lcb.domain import Chunk, new_id


@dataclass(frozen=True)
class Block:
    page: int | None
    type: str
    text: str


def blocks_from_json(raw: str | bytes) -> list[Block]:
    doc = json.loads(raw)
    if doc.get("schema") != "cdr-v0":
        raise ValueError("arquivo CDR inválido: esperado schema 'cdr-v0'")
    return [Block(b.get("page"), b.get("type", "paragraph"), b["text"]) for b in doc["blocks"] if b.get("text", "").strip()]


def blocks_from_pdf(data: bytes) -> list[Block]:
    import io

    from pypdf import PdfReader

    blocks = []
    for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, start=1):
        for line in (page.extract_text() or "").splitlines():
            if line.strip():
                blocks.append(Block(number, "paragraph", line.strip()))
    return blocks


def extract_header_fields(blocks: list[Block]) -> dict[str, Any]:
    text = "\n".join(b.text for b in blocks if b.page in (None, 1))
    fields: dict[str, Any] = {}
    if m := re.search(r"\b([A-Z]{2,5}-\d{1,6})\b", text):
        fields["contract_external_id"] = m.group(1)
    if m := re.search(r"Vers[aã]o\s*:?\s*(\d+)", text, re.IGNORECASE):
        fields["version_number"] = int(m.group(1))
    if m := re.search(r"R\$\s*([\d.]+,\d{2})", text):
        fields["value_amount"] = str(Decimal(m.group(1).replace(".", "").replace(",", ".")))
    return fields


def chunk_blocks(document_id: str, blocks: list[Block], max_chars: int = 500) -> list[Chunk]:
    chunks: list[Chunk] = []
    buffer: list[str] = []
    page: int | None = None
    kind = "paragraph"

    def flush() -> None:
        if buffer:
            chunks.append(Chunk(new_id(), document_id, len(chunks), page, kind, "\n".join(buffer)))
            buffer.clear()

    for b in blocks:
        if buffer and (b.page != page or sum(len(x) for x in buffer) + len(b.text) > max_chars):
            flush()
        if not buffer:
            page, kind = b.page, b.type
        buffer.append(b.text)
    flush()
    return chunks
