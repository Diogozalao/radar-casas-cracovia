# -*- coding: utf-8 -*-
"""(e) extrair_rua e variantes_rua com quebras de linha."""
import radar_core as rc


def test_quebra_de_linha_nao_junta_bairro_e_pokoj():
    t = "Krowodrza\nPokój 1"
    assert rc.extrair_rua(t.split("\n")[0], t) is None


def test_resultado_nunca_tem_quebras_de_linha():
    for t in ("Szewska\n12", "Pokój | Szewska\n 12", "Przytulny pokój, ul. Mogilska\n\t21"):
        r = rc.extrair_rua(t.split("\n")[0], t)
        assert r and "\n" not in r and "\t" not in r and "  " not in r, (t, r)


def test_rua_com_numero_noutra_linha():
    t = "Szewska\n12"
    assert rc.extrair_rua("Szewska", t) == "Szewska 12"


def test_rua_simples_e_com_ul():
    assert rc.extrair_rua("Pokój, ul. Mogilska 12", "") == "Mogilska 12"
    assert rc.extrair_rua("Pokój dla studenta", "Mieszkanie przy ul. Długiej, blisko PK") == "Długiej"


def test_variantes_tiram_quebras_e_declinacao():
    assert rc.variantes_rua("Długiej\n 84") == ["Długiej 84", "Długa 84"]
    assert rc.variantes_rua("Krakowskiej") == ["Krakowskiej", "Krakowska"]
    assert rc.variantes_rua("Mogilska 12") == ["Mogilska 12"]
    assert rc.variantes_rua("") == []
