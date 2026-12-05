"""Carteira FICTÍCIA do protótipo Spinal (valores, datas e decisões inventados para a demonstração)."""
from __future__ import annotations

CLIENTS = {"alfa": ("Alfa Alimentos S.A.", "Campinas/SP"), "beta": ("Beta Logística Ltda.", "Jundiaí/SP"),
           "gama": ("Gama", "São Paulo/SP")}

# id: (cliente, fornecedor, categoria, valor anual, fim)
CONTRACTS = {
    "C1": ("alfa", "Nuvem Clara", "TI", 360_000, "2029-01-31"),
    "C2": ("alfa", "Embalix", "Embalagens", 2_400_000, "2028-02-29"),
    "C3": ("alfa", "Frio Sul", "Logística", 1_100_000, "2027-01-14"),
    "C4": ("alfa", "DataGuard", "TI", 480_000, "2027-06-30"),
    "C5": ("alfa", "Grão Bom", "Insumos", 5_000_000, "2027-06-30"),
    "C6": ("alfa", "Pixel", "Marketing", 220_000, "2027-09-30"),
    "B1": ("beta", "Caramujo", "Logística", 650_000, "2027-11-30"),
    "B2": ("beta", "Papelito", "Embalagens", 1_300_000, "2028-05-31"),
    "B3": ("beta", "Vetorial", "TI", 420_000, "2027-03-31"),
    "G1": ("gama", "Faísca", "Marketing", 300_000, "2027-08-31"),
    "G2": ("gama", "Limpa Bem", "Facilities", 900_000, "2027-02-28"),
}

# id: (título, dispositivos, regra, revisada em, por)
POSITIONS = {
    "P1": ("Limitação de responsabilidade", ["CC arts. 402-403"], [["months", ">=", 12]],
           "2025-03-10", "Helena Lins"),
    "P2": ("Juros e correção na mora", ["CC art. 389", "CC art. 406", "Lei de Usura art. 1"],
           [["interest", "<=", 1], ["index", "==", "IGP-M"]], "2023-08-15", "Paulo Moraes"),
    "P3": ("Preço e tributos", ["Tributos sobre consumo"],
           [["taxes_included", "==", True], ["tax_review", "==", False]], "2023-05-02", "Paulo Moraes"),
    "P4": ("Incidente de segurança (LGPD)", ["LGPD art. 48"], [["days", "<=", 5]], "2023-02-14", "Helena Lins"),
    "P5": ("Foro", ["CPC art. 63"], [["venue", "==", "$domicile"]], "2024-09-02", "Paulo Moraes"),
    "P6": ("Assinatura", ["CPC art. 784"], [["electronic", "==", True], ["witnesses", "==", False]],
           "2023-10-01", "Helena Lins"),
}

NORMS = {
    "Lei 14.905/2024": ("2024-06-28", ["CC art. 389", "CC art. 406", "Lei de Usura art. 1"]),
    "EC 132/2023": ("2023-12-20", ["Tributos sobre consumo"]),
    "LC 214/2025": ("2025-01-16", ["Tributos sobre consumo"]),
    "Res. CD-ANPD 15-2024": ("2024-04-24", ["LGPD art. 48"]),
    "Lei 14.879/2024": ("2024-06-04", ["CPC art. 63"]),
    "Lei 14.620/2023": ("2023-07-13", ["CPC art. 784"]),
}

# id: (posição, cliente, alcance, permite, aprovada por, em, validade, texto)
EXCEPTIONS = {
    "E1": ("P1", "alfa", {"category": "TI", "max_annual_value": 500_000}, [["months", ">=", 6]], "Helena Lins",
           "2026-03-18", "2026-12-31", "Teto de 6 meses para fornecedores de TI de até R$ 500 mil por ano"),
    "E2": ("P5", "alfa", {"contract": "C3"}, [["venue", "==", "São Paulo/SP"]], "Paulo Moraes",
           "2025-05-20", None, "Foro de São Paulo/SP só no contrato da Frio Sul"),
    "E3": ("P2", "alfa", {"supplier": "Embalix"}, [["interest", "<=", 2], ["index", "==", "IGP-M"]],
           "Paulo Moraes", "2023-11-09", None, "Juros de até 2% ao mês com a Embalix, mantido o IGP-M"),
    "E4": ("P1", "beta", {"category": "Logística"}, [["months", ">=", 3]], "Helena Lins",
           "2025-08-04", "2027-08-04", "Teto de 3 meses com transportadoras"),
    "E5": ("P4", "alfa", {"supplier": "DataGuard"}, [["days", "<=", 10]], "Helena Lins",
           "2024-01-22", "2025-06-30", "Comunicação de incidente em até 10 dias úteis (provisória)"),
}

# contrato: P1 meses, P2 (juros, índice), P3 (inclusos, revisão), P4 dias, P5 foro, P6 eletrônica
READINGS = {
    "C1": (6, (1, "IGP-M"), (True, False), 2, "Campinas/SP", True),
    "C2": (12, (2, "IGP-M"), (False, True), None, "Joinville/SC", True),
    "C3": (3, (1, "IGP-M"), (True, False), "razoavel", "São Paulo/SP", True),
    "C4": (6, (1, "IGP-M"), (True, False), 10, "Campinas/SP", True),
    "C5": (12, (1, "IPCA"), (True, True), "na", "Campinas/SP", False),
    "C6": (6, (1, "IGP-M"), (True, False), 3, "São Paulo/SP", True),
    "B1": (3, (1, "IGP-M"), (True, False), 5, "Jundiaí/SP", True),
    "B2": (12, (1, "IPCA"), (False, True), None, "Joinville/SC", True),
    "B3": (6, (1, "IGP-M"), (True, False), 2, "Jundiaí/SP", True),
    "G1": (12, (1, "IGP-M"), (True, False), 3, "São Paulo/SP", True),
    "G2": (6, (2, "IGP-M"), (True, False), None, "Campinas/SP", False),
}
LOW_AGREEMENT = {("C3", "P4"), ("C4", "P5"), ("C6", "P4")}
ALERT_PRIORS = {"vigencia:P2": 9, "vigencia:P3": 9, "vigencia:P4": 6, "vencimento:E1": 7, "reconfirmar:E3": 5,
                "expirada:E5": 8}


def _reading(position: str, raw) -> dict:
    if raw is None or raw == "na":
        return {"values": None, "label": "não localizado" if raw is None else "não se aplica"}
    if position == "P1":
        return {"values": {"months": raw}, "label": f"{raw} meses"}
    if position == "P2":
        return {"values": {"interest": raw[0], "index": raw[1]}, "label": f"{raw[0]}% · {raw[1]}"}
    if position == "P3":
        label = ("inclui tributos" if raw[0] else "líquido") + (" · com revisão" if raw[1] else " · sem revisão")
        return {"values": {"taxes_included": raw[0], "tax_review": raw[1]}, "label": label}
    if position == "P4":
        if raw == "razoavel":  # há cláusula, mas sem número que cumpra a regra
            return {"values": {"days": "indeterminado"}, "label": "prazo razoável"}
        return {"values": {"days": raw}, "label": f"{raw} d.u."}
    if position == "P5":
        return {"values": {"venue": raw}, "label": raw}
    return {"values": {"electronic": raw, "witnesses": not raw},
            "label": "eletrônica" if raw else "física + testemunhas"}


def records() -> list[tuple]:
    rows = [("client", k, {"name": n, "domicile": dom}) for k, (n, dom) in CLIENTS.items()]
    rows += [("contract", k, {"client": c, "supplier": s, "category": cat, "annual_value": v, "end": end})
             for k, (c, s, cat, v, end) in CONTRACTS.items()]
    rows += [("position", k, {"title": t, "provisions": p, "rule": r, "reviewed_on": on, "reviewed_by": by,
                              "template": "M" + k[1:]}) for k, (t, p, r, on, by) in POSITIONS.items()]
    rows += [("norm", k, {"published": on, "provisions": p}) for k, (on, p) in NORMS.items()]
    rows += [("exception", k, {"position": p, "client": c, "scope": s, "allows": a, "approved_by": by,
                               "approved_on": on, "valid_until": until, "text": text})
             for k, (p, c, s, a, by, on, until, text) in EXCEPTIONS.items()]
    for contract, values in READINGS.items():
        for i, raw in enumerate(values, start=1):
            pid = f"P{i}"
            status = "revisar" if (contract, pid) in LOW_AGREEMENT else "auto"
            rows.append(("reading", f"{contract}:{pid}", {**_reading(pid, raw), "reading_status": status}))
    rows += [("alert", k, {"relevant": n, "total": 10, "archived": None}) for k, n in ALERT_PRIORS.items()]
    return [(kind, key, data, "carga-demo", "carga inicial fictícia") for kind, key, data in rows]


def seed_playbook(store) -> int:
    if store.state()["contract"]:
        return 0  # somente acréscimo: não regrava a carga
    rows = records()
    store.append_many(rows)
    return len(rows)
