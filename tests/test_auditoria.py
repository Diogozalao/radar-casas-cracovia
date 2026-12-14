# -*- coding: utf-8 -*-
"""Testes dos bugs encontrados na auditoria de dezembro de 2026 (cada um reproduz o problema que foi corrigido)."""
import json

import pytest

import radar_core as rc
from radar import fontes, localizacao, recolha, saidas
from radar.saidas import telegram as telegram_real      # a verdadeira (o conftest troca a do módulo por uma falsa)
from conftest import Resposta, SessaoFalsa
from utils import anuncio, avaliar_e_classificar


# ---------------------------------------------------------------- OSRM: falhas e prazo
class OsrmQueFalha(SessaoFalsa):
    def get(self, url, **k):
        self.pedidos.append(url)
        raise TimeoutError("Operation timed out after 40000 ms")


def test_osrm_depois_de_falhar_nao_tenta_mais_lotes(monkeypatch):
    monkeypatch.setattr(localizacao.time, "sleep", lambda s: None)
    s = OsrmQueFalha()
    pontos = [(50.06 + i / 1000, 19.94) for i in range(120)]      # 3 lotes de 50
    res = localizacao.minutos_a_pe(s, pontos)
    assert len(s.pedidos) == 1                                     # antes: 3 pedidos × 40 s
    assert len(res) == 120 and all(r[4] for r in res)              # todos marcados como estimativa


def test_osrm_prazo_passado_nao_faz_pedidos(monkeypatch):
    s = SessaoFalsa()
    res = localizacao.minutos_a_pe(s, [(50.06, 19.94)], prazo=0)
    assert s.pedidos == [] and res[0][4] is True


def test_osrm_bom_nao_fica_aproximado(monkeypatch):
    monkeypatch.setattr(localizacao.time, "sleep", lambda s: None)
    j = {"durations": [[600, 720]], "distances": [[800, 950]]}
    res = localizacao.minutos_a_pe(SessaoFalsa({"routed-foot": Resposta(json_=j)}), [(50.06, 19.94)])
    assert res == [(10, 800, 12, 950, False)]


def test_estimativa_em_linha_reta_e_refeita_na_pesquisa_seguinte():
    """Antes: se o OSRM falhasse, a estimativa em linha reta ficava guardada para sempre."""
    a = {"id": 1, "coord": [50.06, 19.94], "min_pk": 15, "min_aprox": True}
    mem = {"1": {"coord": [50.06, 19.94], "min_pk": 15}}
    assert recolha.precisa_caminho(a, mem)
    a["min_aprox"] = False
    assert not recolha.precisa_caminho(a, mem)


# ---------------------------------------------------------------- Telegram: o grupo não se perde por um erro de HTML
class Post:
    def __init__(self, respostas):
        self.respostas, self.pedidos = list(respostas), []

    def __call__(self, url, data=None, timeout=None):
        self.pedidos.append(dict(data or {}))
        return self.respostas.pop(0)


@pytest.fixture
def tg(monkeypatch):
    import requests
    monkeypatch.setattr(saidas, "_tg_cfg", lambda: ("TOKEN-TESTE", "111"))
    monkeypatch.setitem(saidas.TG, "grupo", -999)

    def preparar(*respostas):
        p = Post(respostas)
        monkeypatch.setattr(requests, "post", p)
        return p
    return preparar


def test_html_partido_nao_tira_o_grupo(tg):
    p = tg(Resposta(codigo=400, json_={"ok": False, "description": "Bad Request: can't parse entities: unclosed tag"}),
           Resposta(codigo=200, json_={"ok": True}))
    assert telegram_real("<b>Olá &amp; adeus", para="grupo") is True
    assert saidas.TG["grupo"] == -999                              # antes: o grupo era apagado (ia tudo para o privado)
    assert p.pedidos[1]["chat_id"] == -999 and "parse_mode" not in p.pedidos[1]
    assert p.pedidos[1]["text"] == "Olá & adeus"


def test_outro_400_nao_tira_o_grupo(tg):
    tg(Resposta(codigo=400, json_={"ok": False, "description": "Bad Request: message is too long"}))
    assert telegram_real("x", para="grupo") is False
    assert saidas.TG["grupo"] == -999


@pytest.mark.parametrize("codigo,desc", [(403, "Forbidden: bot was kicked from the supergroup chat"),
                                         (400, "Bad Request: chat not found")])
def test_bot_fora_do_grupo_volta_ao_privado(tg, codigo, desc):
    p = tg(Resposta(codigo=codigo, json_={"ok": False, "description": desc}), Resposta(codigo=200, json_={"ok": True}))
    assert telegram_real("x", para="grupo") is True
    assert saidas.TG["grupo"] is None and p.pedidos[1]["chat_id"] == "111"


# ---------------------------------------------------------------- preços
def test_sem_preco_nao_inventa_total(inspetor_limpo):
    """Antes: sem preço → total = 0 + 300 zł de despesas estimadas = 300 zł ("barato", e o inspetor dizia burla)."""
    todos = {i: anuncio(i, conta=i, criado="2026-12-01", preco=1300 + i) for i in range(1, 21)}
    a = anuncio(99, conta=99, criado="2026-12-01", preco=None, descricao="Pokój dla studenta, łóżko, kuchnia.")
    assert a["total"] is None
    avaliar_e_classificar(a, todos)
    assert a["risco"] != "alto" and not any("barato" in x for x in a["fortes"])
    assert any("não diz o preço" in x for x in a["alertas"])


def test_preco_so_no_texto_continua_a_contar():
    a = anuncio(98, conta=98, criado="2026-12-01", preco=None, descricao="Pokój, łącznie 1500 zł za wszystko.")
    assert a["total"] == 1500


def test_preco_do_olx_em_euros_passa_a_zl(monkeypatch):
    monkeypatch.setitem(rc.CRITERIOS, "cambio", 4.3)
    assert fontes.preco_em_zl(300, "EUR") == 1290
    assert fontes.preco_em_zl(1300, "PLN") == 1300 and fontes.preco_em_zl(1300, None) == 1300
    assert fontes.preco_em_zl(300, "USD") is None


# ---------------------------------------------------------------- listas de avisados
def test_cortar_avisados_mantem_os_mais_recentes():
    antigos = [str(i) for i in range(3000)]
    r = recolha.juntar_ordenado(antigos, set(antigos), ["novo1", "novo2"], maximo=3000)
    assert r[-2:] == ["novo1", "novo2"] and "0" not in r and "1" not in r and len(r) == 3000


# ---------------------------------------------------------------- PC: Reddit
def test_reddit_no_pc_nao_perde_posts(monkeypatch, tmp_path):
    import fontes_extra
    import pc_sync
    monkeypatch.setitem(rc.CRITERIOS, "reddit", True)       # o Reddit está desligado; aqui testa-se como se estivesse
    monkeypatch.setattr(pc_sync, "LOCAL", str(tmp_path))
    (tmp_path / "reddit_vistos.json").write_text("[]", encoding="utf-8")
    posts = {f"reddit:{i}": {"id": f"reddit:{i}", "url": f"https://reddit.com/{i}", "titulo": f"Room {i}",
                             "descricao": "room in Krakow", "preco": None, "categoria": 11, "plataforma": "Reddit",
                             "conta_nome": "Reddit u", "fotos": []} for i in range(10)}
    monkeypatch.setattr(fontes_extra, "recolher_reddit", lambda s, c, log: (dict(posts), [200]))
    monkeypatch.setattr(rc, "sessao", lambda: SessaoFalsa())
    monkeypatch.setattr(rc, "cambio_do_dia", lambda s: None)
    pc_sync.reddit_pelo_pc()
    vistos = json.loads((tmp_path / "reddit_vistos.json").read_text(encoding="utf-8"))
    assert len(vistos) == 8                                        # os 2 que não couberam ficam para a próxima
    pc_sync.reddit_pelo_pc()
    assert len(json.loads((tmp_path / "reddit_vistos.json").read_text(encoding="utf-8"))) == 10


def test_pc_usa_a_hora_de_lisboa():
    import datetime as dt
    import pc_sync
    from zoneinfo import ZoneInfo
    lx = dt.datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None)
    assert abs((pc_sync._agora_lisboa() - lx).total_seconds()) < 5


def test_pesquisa_de_reserva_usa_a_memoria_mais_recente(monkeypatch, tmp_path):
    """Antes: a memória da nuvem só era copiada para o PC da primeira vez → avisos repetidos no grupo."""
    import pc_sync
    (tmp_path / "dados").mkdir()
    (tmp_path / "local").mkdir()
    monkeypatch.setattr(pc_sync, "PASTA", str(tmp_path))
    monkeypatch.setattr(pc_sync, "LOCAL", str(tmp_path / "local"))
    nuvem = {"ultima_execucao": "2026-12-11T10:00", "notificados": ["1", "2", "3"]}
    (tmp_path / "dados" / "estado.json").write_text(json.dumps(nuvem), encoding="utf-8")
    (tmp_path / "local" / "estado.json").write_text(json.dumps({"ultima_execucao": "2026-12-01T10:00",
                                                                "notificados": ["1"]}), encoding="utf-8")
    assert pc_sync.copiar_memoria_da_nuvem() is True
    assert json.loads((tmp_path / "local" / "estado.json").read_text(encoding="utf-8"))["notificados"] == ["1", "2", "3"]
    assert pc_sync.copiar_memoria_da_nuvem() is False             # já está igual: não copia outra vez


# ---------------------------------------------------------------- auditoria 2 (14/12)
def test_pc_nao_pesquisa_ao_mesmo_tempo_que_a_nuvem():
    """13/12 17:06: o PC pediu uma pesquisa à nuvem e fez outra no PC ao mesmo tempo (avisos em dobro)."""
    import datetime as dt
    import pc_sync
    agora = dt.datetime(2026, 12, 13, 17, 6)
    nuvem = dt.datetime(2026, 12, 13, 8, 43)
    nunca = dt.datetime(2000, 1, 1)
    assert pc_sync.pesquisar_no_pc(True, 8.4, True, nunca, nuvem, agora) is False        # acabou de pedir: espera
    assert pc_sync.pesquisar_no_pc(True, 8.4, False, agora - dt.timedelta(hours=1), nuvem, agora) is False
    assert pc_sync.pesquisar_no_pc(True, 10.4, False, agora - dt.timedelta(hours=2), nuvem, agora) is True   # ignorou
    assert pc_sync.pesquisar_no_pc(True, 8.4, False, nunca, nuvem, agora) is True        # o pedido falhou
    assert pc_sync.pesquisar_no_pc(False, 1, True, nunca, nuvem, agora) is True          # nuvem bloqueada
    assert pc_sync.pesquisar_no_pc(True, 3, False, nunca, nuvem, agora) is False


def test_titulo_sem_og_title_usa_h1(monkeypatch):
    """Erasmusu: as páginas deixaram de ter og:title → 0 anúncios durante dias."""
    import fontes_extra
    pagina = ('<html><head><title>Quarto bonito | Accommodation in Krakow</title></head><body>'
              '<h1>Quarto bonito<!-- --> (Kraków)</h1><p>' + "texto " * 50 + '</p></body></html>')
    d = fontes_extra.detalhe(SessaoFalsa({"erasmusu": Resposta(pagina)}), "https://erasmusu.com/x-1", "EUR")
    assert d["titulo"].startswith("Quarto bonito")


def test_reddit_desligado_nao_faz_pedidos(monkeypatch, tmp_path):
    """Reddit desligado (CRITERIOS["reddit"] = False): nem a nuvem nem o PC lhe fazem pedidos."""
    import fontes_extra
    import pc_sync
    assert rc.CRITERIOS["reddit"] is False and not fontes_extra.reddit_ligado()
    chamado = []
    monkeypatch.setattr(fontes_extra, "recolher_reddit", lambda *a: chamado.append(1) or ({}, []))
    monkeypatch.setattr(fontes_extra, "PORTAIS", [])
    monkeypatch.setattr(fontes_extra, "residencias", lambda c: {})
    todos, estado = fontes_extra.recolher_tudo(SessaoFalsa(), 4.3, {}, lambda m: None)
    assert "Reddit" not in estado                      # não entra no aviso de "fonte parada"
    monkeypatch.setattr(pc_sync, "LOCAL", str(tmp_path))
    pc_sync.reddit_pelo_pc()
    assert chamado == []
