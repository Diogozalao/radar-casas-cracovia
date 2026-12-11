# -*- coding: utf-8 -*-
"""Análise completa de TODOS os anúncios (também os fora dos critérios), guardada na base SQLite."""
import copy
import json
import sqlite3

from radar import armazenamento as arm
from radar import config, recolha
from utils import anuncio


def _preparar(monkeypatch):
    chamadas = {"geo": [], "osrm": [], "sessao_no_avaliar": []}
    monkeypatch.setattr(recolha, "geocodificar", lambda s, geo, rua: chamadas["geo"].append(rua) or [50.06, 19.94])
    monkeypatch.setattr(recolha, "minutos_a_pe", lambda s, pts, prazo=None: chamadas["osrm"].append((len(pts), prazo))
                        or [(30, 2400, 25, 2000, prazo == 0)] * len(pts))
    monkeypatch.setattr(recolha, "arredores", lambda osm, c: {"tram_m": 300, "loja_m": 200, "loja_nome": "Żabka"})
    monkeypatch.setattr(recolha, "gravar_json", lambda *a, **k: None)
    avaliar_real = recolha.avaliar

    def avaliar_espiao(a, todos):
        chamadas["sessao_no_avaliar"].append(config.SESSAO.get("s"))
        return avaliar_real(a, todos)
    monkeypatch.setattr(recolha, "avaliar", avaliar_espiao)
    return chamadas


def test_analisa_os_de_fora_sem_tocar_nos_candidatos(monkeypatch, inspetor_limpo):
    ch = _preparar(monkeypatch)
    cand = anuncio(1, conta=1, criado="2026-12-01")
    cand.update(cor="99FF33", pontos=91, alertas=[], fortes=[])
    caro = anuncio(2, conta=2, criado="2026-12-02", preco=3500, distrito="Nowa Huta")
    for k in ("coord", "min_pk", "min_rynek", "m_pk", "local_exato"):
        caro[k] = None
    antes = copy.deepcopy(cand)
    config.SESSAO["s"] = "sessão real"
    outros = recolha.analisar_resto("s", {1: cand, 2: caro}, [cand], {}, {}, {})
    assert config.SESSAO["s"] == "sessão real"                   # reposta no fim
    assert ch["sessao_no_avaliar"] == [None]                    # inspetor sem internet nos de fora
    assert [a["id"] for a in outros] == [2]
    assert caro["nos_criterios"] is False and cand["nos_criterios"] is True
    assert caro["coord"] == [50.06, 19.94] and caro["min_pk"] == 30 and caro["tram_m"] == 300
    assert isinstance(caro["pontos"], int) and caro["cor"] in ("808080", "D9D9D9", "C00000")
    assert any("acima do teu máximo" in x for x in caro["alertas"])
    antes["nos_criterios"] = True
    assert cand == antes                                        # o candidato fica igual


def test_respeita_o_orcamento_de_moradas(monkeypatch, inspetor_limpo):
    ch = _preparar(monkeypatch)
    todos = {}
    for i in range(5):
        a = anuncio(10 + i, conta=i, criado="2026-12-01", titulo=f"Pokój ul. Mogilska {i + 1}")
        a.update(coord=None, min_pk=None, lat=None, lon=None)
        todos[a["id"]] = a
    recolha.analisar_resto("s", todos, [], {}, {}, {}, novos_geo=218, limite_geo=220)
    assert len(ch["geo"]) == 2                                  # só sobravam 2 moradas novas nesta pesquisa
    assert sum(1 for a in todos.values() if a["coord"]) == 2


def test_base_guarda_analise_e_criterios(tmp_path):
    db = str(tmp_path / "radar.db")
    a = {"id": 7, "url": "https://x/7", "titulo": "Pokój", "preco": 1300, "total": 1600, "cor": "808080",
         "pontos": 50, "nos_criterios": False, "min_pk": 30, "cama": "larga", "fotos": list("abcdefgh"),
         "descricao": "texto longo que não vai para a base"}
    arm.gravar_db({"quando": "2026-12-11T10:00", "ok": True}, {}, {7: a}, caminho=db)
    con = sqlite3.connect(db)
    nos, analise = con.execute("SELECT nos_criterios, analise FROM anuncios").fetchone()
    con.close()
    d = json.loads(analise)
    assert nos == 0 and d["cama"] == "larga" and d["min_pk"] == 30 and len(d["fotos"]) == 6
    assert "descricao" not in d


def test_base_antiga_ganha_as_colunas_novas(tmp_path):
    db = str(tmp_path / "radar.db")
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE anuncios (id TEXT PRIMARY KEY, plataforma TEXT NOT NULL, url TEXT, titulo TEXT, "
                "categoria INTEGER, distrito TEXT, rua TEXT, conta_nome TEXT, preco INTEGER, total INTEGER, cor TEXT, "
                "pontos INTEGER, risco TEXT, min_pk INTEGER, min_rynek INTEGER, primeira_vez TEXT, ultima_vez TEXT, "
                "removido_em TEXT)")
    con.execute("INSERT INTO anuncios (id, plataforma, preco) VALUES ('1', 'OLX', 1000)")
    con.commit()
    con.close()
    arm.gravar_db({"quando": "2026-12-11T10:00", "ok": True}, {},
                  {1: {"id": 1, "preco": 1100, "nos_criterios": True}}, caminho=db)
    con = sqlite3.connect(db)
    assert con.execute("SELECT preco, nos_criterios FROM anuncios").fetchall() == [(1100, 1)]
    con.close()


def test_caminhos_a_pe_limitados_por_pesquisa(monkeypatch, inspetor_limpo):
    """Os de fora são muitos (1000+): só MAX_CAMINHOS_RESTO vão ao OSRM por pesquisa; os outros ficam com a
    estimativa marcada como aproximada e são refeitos nas pesquisas seguintes (a pesquisa não pode passar dos 45 min)."""
    ch = _preparar(monkeypatch)
    monkeypatch.setattr(recolha, "MAX_CAMINHOS_RESTO", 2)
    todos = {}
    for i in range(5):
        a = anuncio(20 + i, conta=i, criado="2026-12-01")
        a.update(min_pk=None)
        todos[a["id"]] = a
    recolha.analisar_resto("s", todos, [], {}, {}, {})
    assert [n for n, _ in ch["osrm"]] == [2, 3]
    assert ch["osrm"][1][1] == 0                                # os 3 de sobra: sem pedidos (prazo já passou)
    assert sum(1 for a in todos.values() if a["min_aprox"]) == 3
    assert all(recolha.precisa_caminho(a, {}) for a in todos.values() if a["min_aprox"])
