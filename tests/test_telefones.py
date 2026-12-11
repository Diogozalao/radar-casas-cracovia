# -*- coding: utf-8 -*-
"""(f) telefones no texto e reputação no ktoto.info (HTML simulado, sem rede)."""
from conftest import Resposta, SessaoFalsa

HTML_MAU = ("<html><body><p>Liczba ocen: 7. Przeważająca opinia: negatywny. Liczba komentarzy: 4</p>"
            "</body></html>")
HTML_BOM = "<p>Liczba ocen: 2. Przeważająca opinia: neutralny. Liczba komentarzy: 1</p>"
HTML_VAZIO = "<p>Liczba ocen: 0. Przeważająca opinia: brak. Liczba komentarzy: 0</p>"


def test_telefones_formatos(inspetor_limpo):
    t = inspetor_limpo.telefones
    assert t("Dzwoń: 694 079 899") == ["694079899"]
    assert t("tel +48 694-079-899 lub 694079899") == ["694079899"]
    assert t("kontakt 123 456 789") == ["123456789"]
    assert t("cena 1300 zł, 14 m2, kod 31-155") == []
    assert len(t("501 111 111, 502 222 222, 503 333 333, 504 444 444")) == 3


def test_reputacao_negativa(inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"ktoto.info/numer/600100200": Resposta(HTML_MAU)})
    rep = inspetor_limpo.reputacao_telefone(s, "600100200", "x")
    assert rep == {"ocen": 7, "opiniao": "negatywny", "komentarzy": 4}
    g, txt = inspetor_limpo.avaliar_telefone(s, "600100200", "x")
    assert g == "forte" and "NEGATIVOS" in txt
    assert len(s.pedidos) == 1                          # 2.ª vez vem da cache


def test_reputacao_neutra_e_vazia(inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"600100201": Resposta(HTML_BOM), "600100202": Resposta(HTML_VAZIO)})
    assert inspetor_limpo.avaliar_telefone(s, "600100201", "x")[0] == "ok"
    g, txt = inspetor_limpo.avaliar_telefone(s, "600100202", "x")
    assert g == "ok" and "sem queixas" in txt


def test_pagina_sem_dados_ou_erro(inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"600100203": Resposta("<p>nada</p>"), "600100204": Resposta("", 503)})
    assert inspetor_limpo.reputacao_telefone(s, "600100203", "x") is None
    assert inspetor_limpo.avaliar_telefone(s, "600100204", "x")[0] == "?"
    assert inspetor_limpo.avaliar_telefone(None, "600100205", "x")[0] == "?"


def test_inspecao_com_telefone_mau_e_alto(inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"600100200": Resposta(HTML_MAU)})
    a = {"titulo": "Pokój", "descricao": "Zadzwoń 600 100 200", "rua": "Długa 1"}
    nivel, fortes, fracos = inspetor_limpo.inspecionar(a, {}, s, "x")
    assert nivel == "alto" and a["telefones"] == ["600100200"]
