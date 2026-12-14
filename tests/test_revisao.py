# -*- coding: utf-8 -*-
"""Revisão de 14/12: moradas, cache do Nominatim, token fora dos registos e workflow."""
import datetime as dt
import os

import pytest

import radar_core as rc
from radar import localizacao, saidas
from conftest import Resposta


@pytest.mark.parametrize("titulo,rua", [
    ("Pokój ul. Św. Filipa 5/3", "Św. Filipa 5"),
    ("Pokój Ul. Długa 12", "Długa 12"),
    ("pokój Al. Słowackiego 15", "Słowackiego 15"),
    ("Pokój AL. Mickiewicza 3", "Mickiewicza 3"),
    ("Pokój Os. Oświecenia 10", "Oświecenia 10"),
    ("Pokój na ul. Królewskiej 3", "Królewskiej 3"),
])
def test_ruas_com_maiusculas_e_sw(titulo, rua):
    assert rc.extrair_rua(titulo, "") == rua


def test_plac_com_maiuscula_no_titulo_e_so_referencia():
    """"Plac Inwalidów" num título é um ponto de referência, não a morada: a rua vem da descrição.
    (com "Plac" aceite em maiúsculas, 5 quartos da ul. Józefitów perderam a morada exata a 14/12)"""
    tit = "Pokój jednoosobowy z balkonem Krowodrza Plac Inwalidów Królewska AGH"
    assert rc.extrair_rua(tit, "Mieszkanie przy ul. Józefitów, blisko AGH.") == "Józefitów"


@pytest.mark.parametrize("rua,esperada", [
    ("Alei Słowackiego", "Aleja Słowackiego"),
    ("Feliksa Wróbla", "Wróbla"),
    ("Dąbska Do", "Dąbska"),
    ("Aleja Pokoju. Doskonała", "Aleja Pokoju"),
    ("Grota-Roweckiego OD ZARAZ", "Grota-Roweckiego"),
])
def test_variantes_para_o_nominatim(rua, esperada):
    vs = localizacao.variantes_geo(rua)
    assert vs[0] == rua and esperada in vs


class SessaoContadora:
    def __init__(self, respostas):
        self.respostas, self.pedidos = list(respostas), []

    def get(self, url, params=None, **k):
        self.pedidos.append(params["q"])
        r = self.respostas.pop(0) if self.respostas else Resposta(json_=[])
        if isinstance(r, Exception):
            raise r
        return r


def test_erro_de_rede_nao_fica_gravado_como_morada_inexistente(monkeypatch):
    monkeypatch.setattr(localizacao.time, "sleep", lambda s: None)
    cache = {}
    s = SessaoContadora([TimeoutError("timeout"), Resposta(codigo=429, json_=[])])
    assert localizacao.geocodificar(s, cache, "Mogilska 12") is None
    assert "Mogilska 12" not in cache                 # antes ficava None para sempre
    s = SessaoContadora([Resposta(json_=[{"lat": "50.07", "lon": "19.95"}])])
    assert localizacao.geocodificar(s, cache, "Mogilska 12") == [50.07, 19.95]
    assert cache["Mogilska 12"] == [50.07, 19.95]


def test_morada_inexistente_volta_a_ser_tentada_passados_14_dias(monkeypatch):
    monkeypatch.setattr(localizacao.time, "sleep", lambda s: None)
    cache = {}
    s = SessaoContadora([])                            # o Nominatim responde, mas sem resultados
    assert localizacao.geocodificar(s, cache, "Rua Inventada 1") is None
    assert cache["Rua Inventada 1"]["sem"] == localizacao.AGORA.date().isoformat()
    assert localizacao.em_cache(cache, "Rua Inventada 1")
    n = len(s.pedidos)
    localizacao.geocodificar(s, cache, "Rua Inventada 1")
    assert len(s.pedidos) == n                         # dentro dos 14 dias não pergunta outra vez
    velho = (localizacao.AGORA.date() - dt.timedelta(days=15)).isoformat()
    cache["Rua Inventada 1"] = {"sem": velho}
    assert not localizacao.em_cache(cache, "Rua Inventada 1")
    cache["Antiga"] = None                             # formato antigo (sem data): tenta outra vez
    assert not localizacao.em_cache(cache, "Antiga")


def test_token_do_bot_nunca_vai_para_o_registo():
    erro = ("HTTPSConnectionPool(host='api.telegram.org', port=443): Max retries exceeded with url: "
            "/bot123456789:AAH-abc_DEF123/sendMessage")
    limpo = saidas.sem_token(erro)
    assert "123456789:AAH" not in limpo and "bot***" in limpo


def test_workflow_parte_sempre_do_main_mais_recente():
    wf = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".github", "workflows", "radar.yml"),
              encoding="utf-8").read()
    assert "ref: main" in wf and "-X theirs" in wf
