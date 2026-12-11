# -*- coding: utf-8 -*-
"""(c) precisão da localização e link do Google Maps."""
import radar_core as rc


def _a(**k):
    a = {"coord": [50.07, 19.93], "lat": 50.0712, "lon": 19.9321, "mapa_exato": False, "local_exato": False, "rua": None}
    a.update(k)
    return a


def test_rua_sem_numero_e_rua():
    assert rc.precisao(_a(rua="Długa", local_exato=True)) == "rua"


def test_rua_com_numero_e_exata():
    assert rc.precisao(_a(rua="Długa 84", local_exato=True)) == "exata"


def test_pino_exato_do_anuncio_e_exata():
    assert rc.precisao(_a(coord=[50.0712, 19.9321], mapa_exato=True)) == "exata"


def test_so_mapa_aproximado_e_zona():
    assert rc.precisao(_a(coord=[50.0712, 19.9321])) == "zona"


def test_sem_coordenadas_nao_sei():
    assert rc.precisao(_a(coord=None)) is None


def test_link_maps_rua_nao_da_trajeto_com_pino():
    lk = rc.link_maps(_a(rua="Długa", local_exato=True))
    assert "/maps/search/" in lk and "/maps/dir/" not in lk
    assert "D%C5%82uga" in lk and "50.07" not in lk


def test_link_maps_exata_da_trajeto_ate_a_pk():
    lk = rc.link_maps(_a(rua="Długa 84", local_exato=True))
    assert "/maps/dir/" in lk and "travelmode=walking" in lk and "Politechnika" in lk


def test_link_maps_zona_mostra_so_o_ponto():
    lk = rc.link_maps(_a())
    assert "/maps/search/" in lk and "50.07,19.93" in lk
