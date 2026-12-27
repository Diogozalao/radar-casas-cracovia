# -*- coding: utf-8 -*-
"""Envio dos dados do radar para o Supabase (base de dados do site Live in Kr).

Lê a base SQLite (dados/radar.db) depois da pesquisa e envia para o Supabase:
  casas            – só os anúncios que mudaram desde o último envio (guardado em supabase_enviados)
  precos_historico – as mudanças de preço ainda não enviadas
  execucoes        – as pesquisas ainda não enviadas, com o estado de cada fonte (fontes_estado)

Corre num passo à parte, no fim de cada pesquisa: se o Supabase falhar, a pesquisa, os avisos no
Telegram e os dados para o Excel já ficaram feitos. Sem SUPABASE_URL e SUPABASE_SECRET_KEY não faz nada.
A chave secreta só existe nos segredos do GitHub; nunca é escrita em ficheiros nem nos registos.
"""
import hashlib
import json
import os
from datetime import datetime

import requests

from .armazenamento import F_DB, ligar
from .config import TZ

LOTE = 200           # linhas por pedido (pedidos pequenos: o 1.º envio tem ~6 MB)
TIMEOUT = 30

ESTADO = """
CREATE TABLE IF NOT EXISTS supabase_enviados (id TEXT PRIMARY KEY, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS supabase_meta (chave TEXT PRIMARY KEY, valor TEXT);
"""

RISCO = {"baixo": "baixo", "médio": "medio", "medio": "medio", "alto": "alto"}


def _iso(quando):
    """'2026-12-14T15:53' (hora de Lisboa, como o radar grava) → ISO com fuso, para o Postgres."""
    if not quando:
        return None
    return datetime.fromisoformat(quando).replace(tzinfo=TZ).isoformat()


def _int(x):
    try:
        return int(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def casa(linha):
    """Uma linha da tabela anuncios (sqlite3.Row) → linha da tabela casas do Supabase."""
    a = json.loads(linha["analise"] or "{}")
    coord = a.get("coord") or [None, None]
    preco, total = _int(linha["preco"]), _int(linha["total"])
    return {
        "id": str(linha["id"]),
        "fonte": linha["plataforma"],
        "url": linha["url"] or "",
        "titulo": linha["titulo"],
        "morada": linha["rua"],
        "bairro": linha["distrito"],
        "lat": coord[0],
        "lon": coord[1],
        "preco_zl": preco if preco and preco > 0 else None,
        # despesas estimadas pelo radar (300 zł) não são despesas do anúncio: vão vazias, como as não indicadas
        "despesas_zl": (total - preco) if preco and total and total >= preco
        and not (a.get("total_base") or "").startswith("despesas estimadas") else None,
        "caucao_zl": _int(a.get("kaucja")),
        "m2": a.get("quarto_m2") if isinstance(a.get("quarto_m2"), (int, float)) and a.get("quarto_m2") > 0 else None,
        "fotos": [f for f in (a.get("fotos") or []) if isinstance(f, str)],
        "risco": RISCO.get(linha["risco"]),
        "sinais_burla": [str(s) for s in (a.get("inspecao") or [])],
        "ativo": linha["removido_em"] is None,
        "primeiro_visto": _iso(linha["primeira_vez"]),
        "ultimo_visto": _iso(linha["ultima_vez"]),
        "categoria": _int(linha["categoria"]),
        "total_zl": total,
        "cor": linha["cor"],
        "pontos": _int(linha["pontos"]),
        "min_pk": _int(linha["min_pk"]),
        "min_rynek": _int(linha["min_rynek"]),
        "nos_criterios": None if linha["nos_criterios"] is None else bool(linha["nos_criterios"]),
        "removido_em": _iso(linha["removido_em"]),
        "analise": a,                # com os contactos: só as contas aprovadas do site leem esta tabela
    }


def _hash(c):
    """O que conta como 'mudou': tudo menos a última vez visto (muda em todas as pesquisas)."""
    d = {k: v for k, v in c.items() if k != "ultimo_visto"}
    return hashlib.sha1(json.dumps(d, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


class Supabase:
    def __init__(self, url, chave, sessao=None):
        self.url = url.rstrip("/") + "/rest/v1/"
        self.s = sessao or requests.Session()
        # Chave secreta (sb_secret_…) só no cabeçalho apikey, como pede a documentação do Supabase.
        self.s.headers.update({"apikey": chave, "Content-Type": "application/json"})

    def upsert(self, tabela, linhas, conflito):
        for i in range(0, len(linhas), LOTE):
            r = self.s.post(self.url + tabela, params={"on_conflict": conflito},
                            headers={"Prefer": "resolution=merge-duplicates,return=minimal"},
                            data=json.dumps(linhas[i:i + LOTE], ensure_ascii=False, default=str).encode(),
                            timeout=TIMEOUT)
            if r.status_code >= 300:
                raise RuntimeError(f"Supabase {tabela}: HTTP {r.status_code} {r.text[:300]}")


def enviar(cliente, caminho=None):
    """Envia o que ainda não foi enviado. Devolve {tabela: n.º de linhas enviadas}."""
    con = ligar(caminho or F_DB)
    con.row_factory = __import__("sqlite3").Row
    con.executescript(ESTADO)
    meta = dict(con.execute("SELECT chave, valor FROM supabase_meta").fetchall())
    enviados = dict(con.execute("SELECT id, hash FROM supabase_enviados").fetchall())
    n = {}
    try:
        # 1. casas (antes do histórico, que depende delas)
        novas, hashes = [], {}
        for linha in con.execute("SELECT * FROM anuncios"):
            c = casa(linha)
            h = _hash(c)
            if enviados.get(c["id"]) != h:
                novas.append(c)
                hashes[c["id"]] = h
        cliente.upsert("casas", novas, "id")
        with con:
            con.executemany("INSERT OR REPLACE INTO supabase_enviados VALUES (?, ?)", hashes.items())
        n["casas"] = len(novas)

        # 2. histórico de preços
        desde = meta.get("historico", "")
        hist = con.execute("SELECT anuncio_id, quando, preco, total FROM historico_precos WHERE quando > ? "
                           "ORDER BY quando", (desde,)).fetchall()
        linhas = [{"casa_id": str(h["anuncio_id"]), "visto_em": _iso(h["quando"]), "preco_zl": _int(h["preco"]),
                   "despesas_zl": (h["total"] - h["preco"]) if h["preco"] and h["total"] and h["total"] >= h["preco"]
                   else None} for h in hist]
        cliente.upsert("precos_historico", linhas, "casa_id,visto_em")
        if hist:
            with con:
                con.execute("INSERT OR REPLACE INTO supabase_meta VALUES ('historico', ?)", (hist[-1]["quando"],))
        n["precos_historico"] = len(linhas)

        # 3. execuções e estado das fontes
        desde = meta.get("execucoes", "")
        exe = con.execute("SELECT * FROM execucoes WHERE quando > ? ORDER BY quando", (desde,)).fetchall()
        cliente.upsert("execucoes", [{
            "quando": _iso(e["quando"]), "ok": bool(e["ok"]), "local": bool(e["local"]),
            "quartos": e["quartos"], "candidatos": e["candidatos"], "novos_avisados": e["novos_avisados"],
            "duracao_s": e["duracao_s"], "erro": e["erro"]} for e in exe], "quando")
        fontes = con.execute("SELECT * FROM fontes_estado WHERE quando > ? ORDER BY quando", (desde,)).fetchall()
        cliente.upsert("fontes_estado", [{
            "quando": _iso(f["quando"]), "fonte": f["fonte"], "n": f["n"],
            "codigos": json.loads(f["codigos"] or "[]")} for f in fontes], "quando,fonte")
        if exe:
            with con:
                con.execute("INSERT OR REPLACE INTO supabase_meta VALUES ('execucoes', ?)", (exe[-1]["quando"],))
        n["execucoes"] = len(exe)
        n["fontes_estado"] = len(fontes)
    finally:
        con.close()
    return n


def principal():
    url, chave = os.environ.get("SUPABASE_URL"), os.environ.get("SUPABASE_SECRET_KEY")
    if not url or not chave:
        print("Supabase: sem SUPABASE_URL/SUPABASE_SECRET_KEY – nada enviado")
        return 0
    n = enviar(Supabase(url, chave))
    print("Supabase: " + ", ".join(f"{k}={v}" for k, v in n.items()))
    return 0
