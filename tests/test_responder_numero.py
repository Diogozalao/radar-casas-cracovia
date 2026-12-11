# -*- coding: utf-8 -*-
"""(g) responder_numero: mensagem só com um número → verifica e responde (Telegram falso)."""
import radar_core as rc
from conftest import Resposta, SessaoFalsa
from test_telefones import HTML_MAU


def test_texto_normal_nao_e_numero(telegram_falso, inspetor_limpo):
    assert rc.responder_numero(None, "Olá, tens quartos?", "123") is False
    assert rc.responder_numero(None, "", "123") is False
    assert rc.responder_numero(None, "1300 zł", "123") is False
    assert telegram_falso == []


def test_numero_com_queixas(telegram_falso, inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"ktoto.info/numer/600100200": Resposta(HTML_MAU)})
    assert rc.responder_numero(s, "+48 600 100 200", "-100123") is True
    (m,) = telegram_falso
    assert m["para"] == "-100123"
    assert "600 100 200" in m["texto"] and "🔴" in m["texto"] and "ktoto.info/numer/600100200" in m["texto"]


def test_comando_numero_sem_rede(telegram_falso, inspetor_limpo):
    assert rc.responder_numero(None, "/numero 600 100 209", "42") is True
    (m,) = telegram_falso
    assert "❔" in m["texto"] and "não consegui verificar" in m["texto"]


def test_numero_sem_queixas_lembra_regra(telegram_falso, inspetor_limpo, monkeypatch):
    monkeypatch.setattr(inspetor_limpo.time, "sleep", lambda s: None)
    s = SessaoFalsa({"ktoto": Resposta("Liczba ocen: 0. Przeważająca opinia: brak. Liczba komentarzy: 0")})
    assert rc.responder_numero(s, "600-100-210", "42") is True
    assert "🟢" in telegram_falso[0]["texto"] and "nunca pagues" in telegram_falso[0]["texto"]
