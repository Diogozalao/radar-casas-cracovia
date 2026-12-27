# -*- coding: utf-8 -*-
"""Leitura e escrita dos dados: ficheiros JSON (o que o PC lê) e base SQLite com o histórico.

Base de dados dados/radar.db (escrita em paralelo com os JSON). Tabelas:
  anuncios          – um registo por anúncio visto (último estado, 1.ª e última vez, quando desapareceu)
  historico_precos  – uma linha sempre que o preço de um anúncio muda (e a 1.ª vez que é visto)
  execucoes         – uma linha por pesquisa (ok/erro, nº de quartos, candidatos, avisos, duração)
  fontes_estado     – por pesquisa e por fonte: quantos anúncios deu e os códigos HTTP
A base é pequena de propósito (sem descrições nem fotos): é commitada pelo robô em cada pesquisa.
"""
import json
import os
import sqlite3

from .config import DADOS


def ler_json(p, padrao):
    try:
        with open(p, encoding="utf-8-sig") as f:   # aceita ficheiros com BOM (PowerShell)
            return json.load(f)
    except Exception:
        return padrao


def gravar_json(p, obj, compacto=False):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compacto:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


# ============================================================================ SQLite

F_DB = os.path.join(DADOS, "radar.db")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS anuncios (
    id TEXT PRIMARY KEY,
    plataforma TEXT NOT NULL,
    url TEXT,
    titulo TEXT,
    categoria INTEGER,
    distrito TEXT,
    rua TEXT,
    conta_nome TEXT,
    preco INTEGER,
    total INTEGER,
    cor TEXT,
    pontos INTEGER,
    risco TEXT,
    min_pk INTEGER,
    min_rynek INTEGER,
    nos_criterios INTEGER,
    analise TEXT,
    primeira_vez TEXT,
    ultima_vez TEXT,
    removido_em TEXT
);
CREATE TABLE IF NOT EXISTS historico_precos (
    anuncio_id TEXT NOT NULL,
    quando TEXT NOT NULL,
    preco INTEGER,
    total INTEGER,
    PRIMARY KEY (anuncio_id, quando)
);
CREATE TABLE IF NOT EXISTS execucoes (
    quando TEXT PRIMARY KEY,
    ok INTEGER NOT NULL,
    local INTEGER NOT NULL,
    quartos INTEGER,
    candidatos INTEGER,
    novos_avisados INTEGER,
    duracao_s INTEGER,
    erro TEXT
);
CREATE TABLE IF NOT EXISTS fontes_estado (
    quando TEXT NOT NULL,
    fonte TEXT NOT NULL,
    n INTEGER NOT NULL,
    codigos TEXT,
    PRIMARY KEY (quando, fonte)
);
CREATE INDEX IF NOT EXISTS idx_fontes_fonte ON fontes_estado (fonte, quando);
"""


# análise completa guardada (em JSON) para cada anúncio – a mesma informação do radar.json, para todos
CAMPOS_ANALISE = (
    "id", "url", "titulo", "plataforma", "categoria", "distrito", "rua", "coord", "local_exato", "precisao", "preco",
    "czynsz", "total", "total_base", "media", "kaucja", "min_pk", "m_pk", "min_rynek", "min_aprox", "tram_m", "tram_nome", "bus_m",
    "loja_m", "loja_nome", "lojas_500m", "cama", "quarto_m2", "cozinha", "aquecimento", "pessoas", "quartos_casa",
    "quartos_txt", "quartos_oferecidos", "quartos_total", "n_quartos", "curto", "longo", "prefere_longo",
    "disponiveis", "marco", "empresa", "conta_nome", "conta_desde", "criado", "primeira_vez", "pontos", "alertas",
    "fortes", "fotos", "tipo_quarto", "reservado", "hist_preco", "cor", "risco", "inspecao", "residencia",
    "taxa_agencia", "so_mulheres", "pref", "passagem", "fechadura", "lavar", "internet", "duas_wc", "mobilado",
    "nos_criterios", "verificacao", "tel_hash", "local_duvida",
)
COLUNAS_NOVAS = {"nos_criterios": "INTEGER", "analise": "TEXT"}


def ligar(caminho=None):
    con = sqlite3.connect(caminho or F_DB)
    con.executescript(ESQUEMA)
    existentes = {r[1] for r in con.execute("PRAGMA table_info(anuncios)")}
    for col, tipo in COLUNAS_NOVAS.items():           # bases criadas antes destas colunas
        if col not in existentes:
            con.execute(f"ALTER TABLE anuncios ADD COLUMN {col} {tipo}")
    return con


def _analise(a, contactos_antes=None):
    from .privado import contactos           # aqui dentro: o privado.py usa este ficheiro
    d = {c: a.get(c) for c in CAMPOS_ANALISE if a.get(c) not in (None, "", [], {})}
    c = contactos(f"{a.get('titulo') or ''}\n{a.get('descricao') or ''}", contactos_antes)
    if c:
        d["contactos"] = c
    if "fotos" in d:
        d["fotos"] = d["fotos"][:6]
    return json.dumps(d, ensure_ascii=False, separators=(",", ":"), default=str)


def _int(x):
    try:
        return int(x) if x is not None else None
    except (TypeError, ValueError):
        return None


HORAS_ATE_SAIR = 6   # um anúncio só conta como removido se faltar este tempo seguido


def _horas_antes(quando, horas):
    """'2026-12-26T00:53' menos N horas, no mesmo formato (para comparar como texto)."""
    import datetime as dt
    try:
        return (dt.datetime.fromisoformat(quando[:16]) - dt.timedelta(hours=horas)).isoformat(timespec="minutes")
    except ValueError:
        return quando


def gravar_anuncios(con, todos, quando, plataformas_ok=None):
    """Atualiza a tabela anuncios e o histórico de preços. todos: {id: anuncio} desta pesquisa.
    plataformas_ok: plataformas que trouxeram anúncios nesta pesquisa (None = todas)."""
    cur = con.cursor()
    ultimo = dict(cur.execute(
        "SELECT anuncio_id, preco FROM historico_precos h WHERE quando = "
        "(SELECT MAX(quando) FROM historico_precos WHERE anuncio_id = h.anuncio_id)").fetchall())
    contactos = {k: json.loads(v).get("contactos") for k, v in cur.execute(
        "SELECT id, analise FROM anuncios WHERE analise LIKE '%\"contactos\":%'").fetchall()}
    for a in todos.values():
        k = str(a["id"])
        preco = _int(a.get("preco"))
        cur.execute(
            """INSERT INTO anuncios (id, plataforma, url, titulo, categoria, distrito, rua, conta_nome, preco, total,
                                     cor, pontos, risco, min_pk, min_rynek, nos_criterios, analise, primeira_vez,
                                     ultima_vez, removido_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
               ON CONFLICT(id) DO UPDATE SET
                 plataforma=excluded.plataforma, url=excluded.url, titulo=excluded.titulo,
                 categoria=excluded.categoria, distrito=excluded.distrito, rua=excluded.rua,
                 conta_nome=excluded.conta_nome, preco=excluded.preco, total=excluded.total, cor=excluded.cor,
                 pontos=excluded.pontos, risco=excluded.risco, min_pk=excluded.min_pk, min_rynek=excluded.min_rynek,
                 nos_criterios=excluded.nos_criterios, analise=excluded.analise,
                 primeira_vez=COALESCE(anuncios.primeira_vez, excluded.primeira_vez),
                 ultima_vez=excluded.ultima_vez, removido_em=NULL""",
            (k, a.get("plataforma") or "OLX", a.get("url"), (a.get("titulo") or "")[:150], _int(a.get("categoria")),
             a.get("distrito") or None, a.get("rua"), (a.get("conta_nome") or "")[:80] or None, preco,
             _int(a.get("total")), a.get("cor"), _int(a.get("pontos")), a.get("risco"), _int(a.get("min_pk")),
             _int(a.get("min_rynek")),
             None if a.get("nos_criterios") is None else int(bool(a["nos_criterios"])), _analise(a, contactos.get(k)),
             a.get("primeira_vez") or quando, quando))
        if preco is not None and (k not in ultimo or ultimo[k] != preco):
            cur.execute("INSERT OR REPLACE INTO historico_precos VALUES (?, ?, ?, ?)",
                        (k, quando, preco, _int(a.get("total"))))
    # Os que não apareceram: só contam como removidos se faltarem há HORAS_ATE_SAIR horas e a plataforma
    # deles respondeu nesta pesquisa. Uma fonte em baixo, sem tempo, ou o limite de 1000 resultados do OLX
    # não podem pôr casas ativas a desligar e a ligar no site de hora a hora.
    corte = _horas_antes(quando, HORAS_ATE_SAIR)
    sql = "UPDATE anuncios SET removido_em = ? WHERE removido_em IS NULL AND ultima_vez < ?"
    args = [quando, corte]
    if plataformas_ok is not None:
        ok = sorted(plataformas_ok)
        if not ok:
            return
        sql += f" AND plataforma IN ({','.join('?' * len(ok))})"
        args += ok
    cur.execute(sql, args)


def gravar_execucao(con, execucao, fontes, duracao_s=None):
    quando = execucao["quando"]
    con.execute("INSERT OR REPLACE INTO execucoes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (quando, int(bool(execucao.get("ok"))), int(bool(execucao.get("local"))), _int(execucao.get("quartos")),
                 _int(execucao.get("candidatos")), _int(execucao.get("novos_avisados")), _int(duracao_s),
                 (execucao.get("erro") or None)))
    for fonte, e in (fontes or {}).items():
        con.execute("INSERT OR REPLACE INTO fontes_estado VALUES (?, ?, ?, ?)",
                    (quando, fonte, int(e.get("n") or 0),
                     json.dumps([str(c) for c in (e.get("codigos") or [])][:10], ensure_ascii=False)))


def gravar_db(execucao, fontes=None, todos=None, cand=None, duracao_s=None, caminho=None):
    """Grava uma pesquisa inteira numa só transação. cand (com cor/pontos) completa os dados de todos."""
    if todos is not None and cand:
        por_id = {str(c["id"]): c for c in cand}
        todos = {k: ({**a, **{c: por_id[str(a["id"])].get(c) for c in ("cor", "pontos", "risco")}}
                     if str(a["id"]) in por_id else a) for k, a in todos.items()}
    con = ligar(caminho)
    try:
        with con:
            if todos is not None:
                ok = {p for p, e in fontes.items() if (e or {}).get("n")} if fontes else None
                gravar_anuncios(con, todos, execucao["quando"], ok)
            gravar_execucao(con, execucao, fontes, duracao_s)
    finally:
        con.close()

