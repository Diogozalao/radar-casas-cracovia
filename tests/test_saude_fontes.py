# -*- coding: utf-8 -*-
"""Saúde das fontes: 3 pesquisas seguidas com 0 anúncios → UM aviso no chat privado (nunca no grupo)."""
from radar import saidas


def _pesquisa(est, **n_por_fonte):
    fontes = {nome: {"n": n, "codigos": [200 if n else 403]} for nome, n in n_por_fonte.items()}
    return saidas.verificar_saude_fontes(fontes, est)


def test_avisa_a_terceira_vez_so_no_privado(telegram_falso):
    est = {}
    assert _pesquisa(est, OLX=900, Otodom=0) == []
    assert _pesquisa(est, OLX=900, Otodom=0) == []
    assert telegram_falso == []
    assert _pesquisa(est, OLX=900, Otodom=0) == ["Otodom"]
    (m,) = telegram_falso
    assert m["para"] is None                              # chat privado, nunca "grupo"
    assert "Otodom" in m["texto"] and "3 pesquisas" in m["texto"] and "OLX" not in m["texto"]


def test_nao_repete_ate_a_fonte_voltar(telegram_falso):
    est = {}
    for _ in range(6):
        _pesquisa(est, Otodom=0)
    assert len(telegram_falso) == 1
    _pesquisa(est, Otodom=40)                             # voltou
    assert est["saude_fontes"]["Otodom"] == {"zeros": 0, "avisado": False, "codigos": ["403"]}
    for _ in range(2):
        _pesquisa(est, Otodom=0)
    assert len(telegram_falso) == 1
    _pesquisa(est, Otodom=0)                              # caiu outra vez 3 seguidas → novo aviso
    assert len(telegram_falso) == 2


def test_zeros_interrompidos_nao_contam(telegram_falso):
    est = {}
    for n in (0, 0, 5, 0, 0, 7, 0, 0):
        _pesquisa(est, Morizon=n)
    assert telegram_falso == []


def test_varias_fontes_num_so_aviso(telegram_falso):
    est = {}
    for _ in range(3):
        avisadas = _pesquisa(est, Uniplaces=0, Erasmusu=0, Adresowo=30)
    assert sorted(avisadas) == ["Erasmusu", "Uniplaces"]
    (m,) = telegram_falso
    assert "2 fontes" in m["texto"] and m["para"] is None


def test_sem_tempo_nao_conta_como_falha(telegram_falso):
    est = {}
    for _ in range(5):
        saidas.verificar_saude_fontes({"Domiporta": {"n": 0, "codigos": ["sem tempo"]}}, est)
    assert telegram_falso == [] and "Domiporta" not in est.get("saude_fontes", {})


def test_se_o_envio_falhar_tenta_na_proxima(monkeypatch):
    enviados = []
    monkeypatch.setattr(saidas, "telegram", lambda texto, **k: enviados.append(texto) and False)
    est = {}
    for _ in range(4):
        _pesquisa(est, Otodom=0)
    assert len(enviados) == 2 and not est["saude_fontes"]["Otodom"]["avisado"]
