# -*- coding: utf-8 -*-
"""Escolher entre a rua e o mapa do anúncio (casos reais: Krowoderskich Zuchów a 19 min, Fieldorfa-Nila a 8 min)."""
import pytest

from radar.localizacao import fora_da_rua, localizar, precisao, rua_conhecida, tem_numero

NILA = pytest.approx((50.08895, 19.93483), abs=0.003)
CENTRO_STARE_MIASTO = {"lat": 50.06026, "lon": 19.9396}


def anuncio(rua, titulo="Pokój", **k):
    return {"rua": rua, "titulo": titulo, **k}


@pytest.mark.parametrize("nome", ["Fieldorfa Nila", "Fieldorfa-Nila", "ul. gen. Augusta Fieldorfa-Nila, Kraków Krowodrza, małopolskie",
                                  "Fieldorfa Nila 14"])
def test_conhece_a_rua_pelo_fim_do_nome(nome):
    assert rua_conhecida(nome)[:2] == NILA


def test_declinada_e_desconhecida():
    assert rua_conhecida("Balickiej 12") == rua_conhecida("Balicka")
    assert rua_conhecida("Rua Inventada") is None and rua_conhecida(None) is None
    assert rua_conhecida("Kraków Łagiewniki, małopolskie") is None


def test_ruas_com_o_mesmo_nome_precisam_de_um_ponto():
    assert rua_conhecida("Chopina") is None
    assert rua_conhecida("Chopina", (50.069, 19.9226))[:2] == pytest.approx((50.0684, 19.9209), abs=0.003)


def test_nominatim_acertou_no_nome_mas_no_sitio_errado():
    praca = [50.0724055, 19.9489313]
    assert fora_da_rua(praca, "Fieldorfa Nila")
    assert localizar(anuncio("Fieldorfa Nila", lat=50.07159, lon=19.91757), praca) == NILA


def test_rua_no_titulo_ganha_ao_centro_do_bairro():
    a = anuncio("Krowoderskich Zuchów", "Pokój na ul. Krowoderskich Zuchów od zaraz", **CENTRO_STARE_MIASTO)
    a["coord"], a["local_exato"] = localizar(a, [50.0890427, 19.9296413]), True
    assert a["coord"][0] > 50.08 and precisao(a) == "rua"


def test_rua_no_titulo_muito_longe_do_mapa_avisa():
    a = anuncio("Praska", "3 pokoje ul. Praska/Dębniki", lat=50.02166, lon=19.88934)
    assert localizar(a, [50.0496391, 19.9202298])[0] > 50.04
    assert "uso a rua" in a["local_duvida"] and "⚠" not in a["local_duvida"]


def test_rua_so_na_descricao_fica_o_mapa_com_aviso():
    a = anuncio("Dobrego Pasterza", "Pokój za jedyne 1100 zł", lat=50.07159, lon=19.91757)
    assert localizar(a, [50.0895, 19.9774]) is None
    assert a["local_duvida"].startswith("⚠")          # com ⚠ o radar nunca pinta de verde nem azul


def test_mapa_da_razao_ao_nominatim():
    c = [50.0890419, 19.9230195]                       # "Batalionu" cortado de Batalionu "Skała" AK
    assert localizar(anuncio("Batalionu", lat=50.09449, lon=19.92408), c) == c


def test_rua_que_ninguem_encontra_e_ponto_do_meio_nao_e_exata():
    a = anuncio("Podskale 18", "Pokój ul. Podskale 18")
    a["coord"], a["local_exato"] = localizar(a, None), True
    assert a["coord"] and precisao(a) == "rua"


def test_numero_que_faz_parte_do_nome():
    assert not tem_numero("Dywizjonu 303") and tem_numero("Mogilska 12")


def test_tudo_certo_nao_mexe():
    a = anuncio("Mogilska 12", lat=50.0665, lon=19.9650, local_duvida="antiga")
    c = [50.0663, 19.9655]
    assert localizar(a, c) == c and "local_duvida" not in a
