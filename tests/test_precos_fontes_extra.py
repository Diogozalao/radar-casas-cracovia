# -*- coding: utf-8 -*-
"""(d) preços em EUR e em zł nas fontes extra."""
import fontes_extra as fe

CAMBIO = 4.25


def test_montar_converte_euros_para_zloty():
    a = fe.montar("HousingAnywhere", 11, "EUR", CAMBIO, {"url": "https://housinganywhere.com/room/ut123456", "titulo": "Room",
                                                         "preco": 400})
    assert a["preco"] == 1700 and a["plataforma"] == "HousingAnywhere"


def test_montar_mantem_zloty():
    a = fe.montar("Otodom", 11, "PLN", CAMBIO, {"url": "https://www.otodom.pl/pl/oferta/pokoj-ID4abc", "titulo": "Pokój",
                                               "preco": 1400})
    assert a["preco"] == 1400


def test_moeda_do_anuncio_manda_sobre_a_do_portal():
    # portal em EUR, mas o anúncio diz zł → não converte
    a = fe.montar("Spotahome", 11, "EUR", CAMBIO, {"url": "https://www.spotahome.com/krakow/for-rent:rooms/123456",
                                                  "titulo": "Room", "preco": 1500, "moeda": "PLN"})
    assert a["preco"] == 1500
    # portal em zł, mas o anúncio diz € → converte
    b = fe.montar("Otodom", 11, "PLN", CAMBIO, {"url": "https://www.otodom.pl/pl/oferta/x-ID9", "titulo": "Room",
                                               "preco": 350, "moeda": "EUR"})
    assert b["preco"] == round(350 * CAMBIO)


def test_sem_preco_fica_none():
    a = fe.montar("Uniplaces", 11, "EUR", CAMBIO, {"url": "https://www.uniplaces.com/accommodation/krakow/1234", "titulo": "R"})
    assert a["preco"] is None


def _blob(preco, moeda):
    return [{"props": {"listings": [
        {"title": "Cozy room near Politechnika", "price": {"value": preco, "currency": moeda},
         "url": "/room/ut1234567/pl/Krakow/cozy-room", "id": 1234567}]}}]


def test_anuncios_de_json_reconhece_euros():
    base = "https://housinganywhere.com/s/Krakow--Poland/private-rooms"
    (x,) = fe.anuncios_de_json(_blob(420, "EUR"), base, r"/room/[\w\-]+/pl/Krakow/[\w\-]+")
    assert x["preco"] == 420 and x["moeda"] == "EUR" and x["pid"] == "1234567"
    a = fe.montar("HousingAnywhere", 11, "EUR", CAMBIO, x)
    assert a["preco"] == round(420 * CAMBIO)


def test_anuncios_de_json_reconhece_zloty():
    base = "https://housinganywhere.com/s/Krakow--Poland/private-rooms"
    (x,) = fe.anuncios_de_json(_blob(1600, "PLN"), base, r"/room/[\w\-]+/pl/Krakow/[\w\-]+")
    assert x["moeda"] == "PLN"
    assert fe.montar("HousingAnywhere", 11, "EUR", CAMBIO, x)["preco"] == 1600


def test_num_le_formatos_polacos():
    assert fe._num("1 450,00 zł") == 1450
    assert fe._num("2.100") == 2100
    assert fe._num({"amount": "1 200"}) == 1200
    assert fe._num(None) is None
