"""Entrada `.md` do Legal Company Brain: um arquivo por fonte, com cabeçalho `chave: valor`.

O contrato completo está no README (seção "Entrada `.md` do Legal Company Brain").
Toda fonte precisa de `id`, `tipo` e `pasta`: sem pasta não se indexa, porque a busca filtra por ela.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from lcb.index.vectors import point_id
from lcb.services import Services

OBRIGATORIOS = ("id", "tipo", "pasta")
LOCAL_INTEIRO = {"email": "e-mail", "playbook": "posição", "norma": "alteração"}
BATCH = 64

_CLAUSULA = re.compile(r"^\*\*(CLÁUSULA .+?)\*\*$")
_ANEXO = re.compile(r"^\*\*(ANEXO ([IVXLC]+)\b.*?)\*\*$")
_ITEM_CLAUSULA = re.compile(r"^(\d+\.\d+)\s")
_ITEM_ANEXO = re.compile(r"^(\d+)\.\s")


@dataclass(frozen=True)
class Trecho:
    ordinal: int
    local: str
    texto: str


def _valor(bruto: str) -> str:
    v = bruto.strip()
    if v[:1] in "\"'":
        fim = v.find(v[0], 1)
        return v[1:fim] if fim > 0 else v[1:]
    return re.sub(r"\s+#.*$", "", v).strip()


def ler_md(texto: str) -> tuple[dict[str, str], str]:
    linhas = texto.lstrip("﻿").splitlines()
    if not linhas or linhas[0].strip() != "---":
        raise ValueError("arquivo .md sem cabeçalho (--- no início)")
    try:
        fim = next(i for i, linha in enumerate(linhas[1:], start=1) if linha.strip() == "---")
    except StopIteration:
        raise ValueError("cabeçalho do .md não foi fechado com ---") from None
    cab: dict[str, str] = {}
    for linha in linhas[1:fim]:
        if ":" in linha and not linha.lstrip().startswith("#"):
            chave, bruto = linha.split(":", 1)
            cab[chave.strip()] = _valor(bruto)
    faltando = [c for c in OBRIGATORIOS if not cab.get(c)]
    if faltando:
        raise ValueError(f"cabeçalho sem {', '.join(faltando)}")
    return cab, "\n".join(linhas[fim + 1:]).strip()


def cortar(cab: dict[str, str], corpo: str) -> list[Trecho]:
    tipo = cab.get("tipo", "")
    if tipo != "contrato":
        return [Trecho(0, LOCAL_INTEIRO.get(tipo, "documento"), corpo.strip())]

    partes: list[tuple[str, list[str]]] = []  # (local, linhas)
    titulo = ""
    anexo = None
    for linha in (x.strip() for x in corpo.splitlines()):
        if not linha:
            continue
        if m := _CLAUSULA.match(linha):
            titulo, anexo = m.group(1), None
            continue
        if m := _ANEXO.match(linha):
            titulo, anexo = m.group(1), m.group(2)
            continue
        item = _ITEM_ANEXO.match(linha) if anexo else _ITEM_CLAUSULA.match(linha)
        if item:
            local = f"Anexo {anexo}, item {item.group(1)}" if anexo else f"cl. {item.group(1)}"
            partes.append((local, [titulo, linha] if titulo else [linha]))
        elif partes:
            partes[-1][1].append(linha)
        else:
            partes.append(("preâmbulo", [linha.strip("*")]))
    return [Trecho(i, local, "\n".join(linhas)) for i, (local, linhas) in enumerate(partes)]


def ingerir_pasta(services: Services, raiz: Path) -> dict:
    """doc_id → nº de trechos; arquivos inválidos ficam em `_erros` e não interrompem os outros."""
    if services.vectors is None or services.embedder is None:
        raise RuntimeError("ingest-md precisa de LCB_VECTORS e LCB_EMBEDDER configurados")
    modelo = getattr(services.embedder, "model_name", "hashing")
    resultado: dict = {}
    erros: dict[str, dict[str, str]] = {}
    for caminho in sorted(Path(raiz).rglob("*.md")):
        try:
            cab, corpo = ler_md(caminho.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            # Arquivo ruim não interrompe os outros; sem cabeçalho válido nada é indexado.
            erros[caminho.relative_to(raiz).as_posix()] = {"erro": str(e)}
            continue
        trechos = cortar(cab, corpo)
        base = {
            "doc_id": cab["id"], "tipo": cab["tipo"], "pasta": cab["pasta"],
            "titulo": cab.get("titulo", cab["id"]), "data": cab.get("data", ""),
            "autor": cab.get("autor", ""), "contrato": cab.get("contrato", ""),
            "suspeita_injecao": cab.get("suspeita_injecao", "false").lower() == "true",
            "embedding_model": modelo,
        }
        pontos = []
        for i in range(0, len(trechos), BATCH):
            lote = trechos[i:i + BATCH]
            vetores = services.embedder.embed([f"{base['titulo']}\n{t.texto}" for t in lote])
            pontos += [(point_id(cab["id"], t.ordinal), v, {**base, "local": t.local, "texto": t.texto})
                       for t, v in zip(lote, vetores)]
        services.vectors.replace_doc(cab["id"], pontos)
        resultado[cab["id"]] = len(trechos)
    if erros:
        resultado["_erros"] = erros
    return resultado
