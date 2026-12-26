# -*- coding: utf-8 -*-
"""Base de dados SQLite: anúncios, histórico de preços, execuções e estado das fontes."""
import sqlite3

from radar import armazenamento as arm


def _a(id_, preco, **k):
    a = {"id": id_, "url": f"https://x/{id_}", "titulo": f"Pokój {id_}", "categoria": 11, "preco": preco,
         "total": preco + 300, "primeira_vez": "2026-12-01T10:00"}
    a.update(k)
    return a


def _exec(quando, **k):
    e = {"quando": quando, "ok": True, "local": False, "quartos": 500, "candidatos": 2, "novos_avisados": 1}
    e.update(k)
    return e


def _q(db, sql, *p):
    con = sqlite3.connect(db)
    try:
        return con.execute(sql, p).fetchall()
    finally:
        con.close()


def test_grava_anuncios_execucao_e_fontes(tmp_path):
    db = str(tmp_path / "radar.db")
    todos = {1: _a(1, 1300), "otodom:9": _a("otodom:9", 1500, plataforma="Otodom")}
    cand = [{"id": 1, "cor": "99FF33", "pontos": 90, "risco": "baixo"}]
    fontes = {"OLX": {"n": 1, "codigos": [200]}, "Otodom": {"n": 1, "codigos": [200, "erro Timeout"]}}
    arm.gravar_db(_exec("2026-12-11T10:00"), fontes, todos, cand, duracao_s=61.7, caminho=db)
    linhas = dict((r[0], r[1:]) for r in _q(db, "SELECT id, plataforma, cor, pontos, preco FROM anuncios"))
    assert linhas == {"1": ("OLX", "99FF33", 90, 1300), "otodom:9": ("Otodom", None, None, 1500)}
    assert _q(db, "SELECT ok, local, quartos, duracao_s FROM execucoes") == [(1, 0, 500, 61)]
    assert _q(db, "SELECT fonte, n, codigos FROM fontes_estado ORDER BY fonte") == [
        ("OLX", 1, '["200"]'), ("Otodom", 1, '["200", "erro Timeout"]')]


def test_historico_so_quando_o_preco_muda(tmp_path):
    db = str(tmp_path / "radar.db")
    for quando, preco in (("2026-12-11T10:00", 1300), ("2026-12-11T11:00", 1300), ("2026-12-11T12:00", 1200)):
        arm.gravar_db(_exec(quando), {}, {1: _a(1, preco)}, caminho=db)
    assert _q(db, "SELECT quando, preco FROM historico_precos ORDER BY quando") == [
        ("2026-12-11T10:00", 1300), ("2026-12-11T12:00", 1200)]
    assert _q(db, "SELECT preco, primeira_vez, ultima_vez FROM anuncios") == [
        (1200, "2026-12-01T10:00", "2026-12-11T12:00")]


def test_marca_removidos_e_volta_a_ativar(tmp_path):
    db = str(tmp_path / "radar.db")
    arm.gravar_db(_exec("2026-12-11T10:00"), {}, {1: _a(1, 1300), 2: _a(2, 1400)}, caminho=db)
    arm.gravar_db(_exec("2026-12-11T11:00"), {}, {1: _a(1, 1300)}, caminho=db)
    # falta há só 1 hora: ainda conta como ativo (pode ser o limite do OLX ou uma fonte lenta)
    assert dict(_q(db, "SELECT id, removido_em FROM anuncios")) == {"1": None, "2": None}
    arm.gravar_db(_exec("2026-12-11T17:00"), {}, {1: _a(1, 1300)}, caminho=db)
    assert dict(_q(db, "SELECT id, removido_em FROM anuncios")) == {"1": None, "2": "2026-12-11T17:00"}
    arm.gravar_db(_exec("2026-12-11T18:00"), {}, {1: _a(1, 1300), 2: _a(2, 1400)}, caminho=db)
    assert dict(_q(db, "SELECT id, removido_em FROM anuncios")) == {"1": None, "2": None}


def test_fonte_em_baixo_nao_remove_as_casas_dela(tmp_path):
    db = str(tmp_path / "radar.db")
    arm.gravar_db(_exec("2026-12-11T10:00"), {"OLX": {"n": 2}}, {1: _a(1, 1300), 2: _a(2, 1400)}, caminho=db)
    # 8 horas depois o OLX não trouxe nada (bloqueado): as casas dele não saem
    arm.gravar_db(_exec("2026-12-11T18:00"), {"OLX": {"n": 0}, "Otodom": {"n": 5}}, {}, caminho=db)
    assert dict(_q(db, "SELECT id, removido_em FROM anuncios")) == {"1": None, "2": None}
    # o OLX volta a responder e a casa 2 já não está lá: agora sim, sai
    arm.gravar_db(_exec("2026-12-11T19:00"), {"OLX": {"n": 1}}, {1: _a(1, 1300)}, caminho=db)
    assert dict(_q(db, "SELECT id, removido_em FROM anuncios")) == {"1": None, "2": "2026-12-11T19:00"}


def test_execucao_falhada_sem_anuncios(tmp_path):
    db = str(tmp_path / "radar.db")
    arm.gravar_db(_exec("2026-12-11T10:00", ok=False, erro="OLX bloqueou"), {"OLX": {"n": 3, "codigos": [403]}},
                  caminho=db)
    assert _q(db, "SELECT ok, erro FROM execucoes") == [(0, "OLX bloqueou")]
    assert _q(db, "SELECT COUNT(*) FROM anuncios") == [(0,)]


def test_erro_na_base_nao_estraga_a_pesquisa(monkeypatch):
    from radar import recolha
    msgs = []
    monkeypatch.setattr(recolha, "log", msgs.append)
    monkeypatch.setattr(recolha, "gravar_db", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("disco")))
    recolha.guardar_na_base(_exec("2026-12-11T10:00"), {})
    assert msgs and "SQLite falhou" in msgs[0]
