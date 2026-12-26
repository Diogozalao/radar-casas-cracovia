# -*- coding: utf-8 -*-
"""Revisão de 26/12/2026: cada teste reproduz um problema encontrado e confirma a correção."""
import pytest

from radar import fontes, inspetor, localizacao, saidas
from radar.limpeza import RUA_TIT
from radar.saidas import telegram as telegram_real      # a verdadeira (o conftest troca a do módulo por uma falsa)
from conftest import Resposta, SessaoFalsa
from test_auditoria import tg  # noqa: F401  (fixture do Telegram com requests.post falso)


# ---------------------------------------------------------------- Telegram: limite de mensagens (429)
def test_telegram_espera_e_tenta_outra_vez_num_429(tg, monkeypatch):  # noqa: F811
    esperas = []
    monkeypatch.setattr(saidas.time, "sleep", esperas.append)
    p = tg(Resposta(codigo=429, json_={"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 7}}),
           Resposta(codigo=200, json_={"ok": True}))
    assert telegram_real("x", para="grupo") is True          # antes: devolvia False e a casa perdia-se
    assert esperas == [7] and len(p.pedidos) == 2


def test_telegram_429_numa_foto_volta_a_mandar_a_foto(tg, monkeypatch):  # noqa: F811
    monkeypatch.setattr(saidas.time, "sleep", lambda s: None)
    p = tg(Resposta(codigo=429, json_={"ok": False, "parameters": {"retry_after": 1}}),
           Resposta(codigo=200, json_={"ok": True}))
    assert telegram_real("legenda", foto="https://x/f.jpg", para="grupo") is True
    assert "photo" in p.pedidos[1]                            # a segunda tentativa é outra vez com foto


# ---------------------------------------------------------------- inspetor: marcas imitadas
@pytest.mark.parametrize("dominio", ["studenthousingkrakow.pl", "poczta.onet.pl", "coliving.pl", "renting-krakow.com"])
def test_palavras_comuns_nao_sao_marcas_falsas(dominio):
    assert inspetor.imita_marca(dominio) is None             # antes: "ing" e "poczta" davam risco alto


@pytest.mark.parametrize("dominio,marca", [("ing-pl.com", "ing"), ("poczta-polska.site", "poczta"),
                                           ("olx-platnosc.site", "olx"), ("dhl-paczka.xyz", "dhl")])
def test_dominios_falsos_continuam_apanhados(dominio, marca):
    assert inspetor.imita_marca(dominio) == marca


def test_rdap_em_baixo_nao_fica_na_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(inspetor.time, "sleep", lambda s: None)
    cache = {}
    monkeypatch.setattr(inspetor, "_cache_dominios", lambda pasta: cache)
    s = SessaoFalsa({"rdap.org": Resposta(codigo=429, json_={})})
    assert inspetor.idade_dominio(s, "novo-site-falso.site", str(tmp_path)) is None
    assert cache == {}                       # antes: ficava "dias=None" 30 dias e o site novo passava por bom
    s = SessaoFalsa({"rdap.org": Resposta(json_={"events": [{"eventAction": "registration", "eventDate": "2000-01-01"}]})})
    assert inspetor.idade_dominio(s, "novo-site-falso.site", str(tmp_path)) > 9000
    assert list(cache) == ["novo-site-falso.site"]


# ---------------------------------------------------------------- moradas no título
@pytest.mark.parametrize("titulo", ["Przytulny pokój - Ruczaj 200 m od UJ", "Pokój, Bronowice 30 mkw",
                                    "Pokój, Dietla 900 PLN", "Pokój - Szewska 5 os"])
def test_distancias_e_precos_nao_sao_numeros_de_porta(titulo):
    assert RUA_TIT.search(titulo) is None


@pytest.mark.parametrize("titulo,rua", [("Pokój | Długa 12 m. 3", "Długa 12"), ("Pokój - Karmelicka 45", "Karmelicka 45")])
def test_moradas_verdadeiras_continuam(titulo, rua):
    m = RUA_TIT.search(titulo)
    assert m and f"{m.group(1)} {m.group(2)}" == rua


# ---------------------------------------------------------------- OSRM: um ponto sem caminho
def test_ponto_sem_caminho_nao_estraga_o_lote(monkeypatch):
    monkeypatch.setattr(localizacao.time, "sleep", lambda s: None)
    j = {"durations": [[600, 720], [None, None]], "distances": [[800, 950], [None, None]]}
    res = localizacao.minutos_a_pe(SessaoFalsa({"routed-foot": Resposta(json_=j)}), [(50.06, 19.94), (50.0, 19.9)])
    assert res[0] == (10, 800, 12, 950, False)               # antes: os dois (e o resto da pesquisa) ficavam aproximados
    assert res[1][4] is True


# ---------------------------------------------------------------- OLX: pesquisa cortada a meio não parece completa
class OlxQueCorta(SessaoFalsa):
    def __init__(self, paginas_boas):
        super().__init__()
        self.boas = paginas_boas

    def get(self, url, params=None, **k):
        self.pedidos.append(params)
        if len(self.pedidos) <= self.boas:
            return _pagina(len(self.pedidos))
        return Resposta(codigo=429, json_={})


def _pagina(n):
    r = Resposta(json_={"data": [{"id": n * 100 + i} for i in range(50)]})
    return r


def test_pesquisa_cortada_nao_e_completa(monkeypatch):
    monkeypatch.setattr(fontes.time, "sleep", lambda s: None)
    monkeypatch.setattr(fontes, "normalizar", lambda o: {"id": o["id"]})
    res, _ = fontes.varrer(OlxQueCorta(3), 11)
    assert len(res) == 150
    assert fontes.VARREDURA_COMPLETA[11] is False             # antes: 150 < 950 contava como "chegou ao fim"


def test_pesquisa_que_chega_ao_fim_e_completa(monkeypatch):
    monkeypatch.setattr(fontes.time, "sleep", lambda s: None)
    monkeypatch.setattr(fontes, "normalizar", lambda o: {"id": o["id"]})

    class OlxCurto(SessaoFalsa):
        def get(self, url, params=None, **k):
            self.pedidos.append(params)
            return _pagina(len(self.pedidos)) if len(self.pedidos) <= 2 else Resposta(json_={"data": []})
    res, _ = fontes.varrer(OlxCurto(), 11)
    assert len(res) == 100 and fontes.VARREDURA_COMPLETA[11] is True


# ---------------------------------------------------------------- Supabase: despesas estimadas não são do anúncio
def test_despesas_estimadas_nao_vao_como_reais():
    import json as _json
    from radar import supabase as sb
    base = {"id": "1", "plataforma": "OLX", "url": "", "titulo": "t", "rua": None, "distrito": None, "preco": 1300,
            "total": 1600, "risco": None, "removido_em": None, "primeira_vez": None, "ultima_vez": None,
            "categoria": 11, "cor": None, "pontos": None, "min_pk": None, "min_rynek": None, "nos_criterios": None}
    est = sb.casa({**base, "analise": _json.dumps({"total_base": "despesas estimadas em 300 zł"})})
    real = sb.casa({**base, "analise": _json.dumps({"total_base": "renda + despesas"})})
    assert est["despesas_zl"] is None and real["despesas_zl"] == 300
