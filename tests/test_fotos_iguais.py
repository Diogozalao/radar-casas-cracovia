# -*- coding: utf-8 -*-
"""(a) e (b): fotos iguais em contas diferentes – quem é o original, quem é cópia e quando é o mesmo dono."""
import radar_core as rc
from utils import anuncio, avaliar_e_classificar

FOTO = 0b1011_0110_1100_0011_0101_1010_1111_0000_0001_0010_0100_1000_1001_0110_0111_1110
OUTRA = FOTO ^ 0xFFFF_FFFF_0000_0000      # muito diferente (32 bits trocados)


def _par(texto_a="", texto_b="", ids=(1001, 1002)):
    a = anuncio(ids[0], conta=11, criado="2026-12-01", descricao=rc_texto(texto_a))
    b = anuncio(ids[1], conta=22, criado="2026-12-05", descricao=rc_texto(texto_b))
    a["hashes"], b["hashes"] = [FOTO, 0x0F0F_0F0F_0F0F_0F0F], [FOTO ^ 0b11, 0x3333_CCCC_3333_CCCC]   # a 1.ª foto é quase igual (2 bits)
    return a, b


def rc_texto(extra):
    from utils import TEXTO_BASE
    return TEXTO_BASE + (" " + extra if extra else "")


def _correr(a, b):
    todos = {a["id"]: a, b["id"]: b}
    rc.detetar_duplicados([a, b], todos, {})
    for x in (a, b):
        avaliar_e_classificar(x, todos)
    return a, b


def test_so_um_e_o_original_o_publicado_primeiro(inspetor_limpo):
    original, copia = _correr(*_par())
    assert original["dup_fotos"] == [] and copia["copiado_por"] == []
    assert len(original["copiado_por"]) == 1 and str(copia["id"]) in original["copiado_por"][0]
    assert len(copia["dup_fotos"]) == 1 and str(original["id"]) in copia["dup_fotos"][0]
    assert any("fotos iguais" in x for x in copia["alertas"])
    assert copia["cor"] == "C00000"                      # a cópia fica vermelha
    assert not any("fotos iguais" in x for x in original["alertas"])
    assert original["risco"] != "baixo"                  # o original nunca passa por "risco baixo"
    assert original["cor"] != "C00000"


def test_ordem_de_chegada_nao_muda_o_original(inspetor_limpo):
    a, b = _par()
    todos = {b["id"]: b, a["id"]: a}
    rc.detetar_duplicados([b, a], todos, {})             # a cópia vem primeiro na lista
    assert a["copiado_por"] and not a["dup_fotos"]
    assert b["dup_fotos"] and not b["copiado_por"]


def test_mesma_data_desempata_pela_primeira_vez_que_o_vi(inspetor_limpo):
    a, b = _par()
    a["criado"] = b["criado"] = ""
    mem = {str(a["id"]): {"primeira_vez": "2026-12-09T10:00"}, str(b["id"]): {"primeira_vez": "2026-12-02T10:00"}}
    rc.detetar_duplicados([a, b], {a["id"]: a, b["id"]: b}, mem)
    assert b["copiado_por"] and a["dup_fotos"]          # b foi visto primeiro → b é o original


def test_fotos_diferentes_nao_dao_alerta(inspetor_limpo):
    a, b = _par()
    b["hashes"] = [OUTRA, 0x5555_5555_AAAA_AAAA]
    _correr(a, b)
    for x in (a, b):
        assert not x["dup_fotos"] and not x["copiado_por"] and not x["mesmo_dono"]


def test_mesmo_telefone_e_mesmo_dono(inspetor_limpo):
    a, b = _correr(*_par("Kontakt: 694 079 899", "Zadzwoń +48 694-079-899"))
    for x in (a, b):
        assert x["mesmo_dono"], x["id"]
        assert not x["dup_fotos"] and not x["copiado_por"]
        assert not any("fotos iguais" in y or "CONTAS DIFERENTES" in y for y in x["alertas"])
        assert x["cor"] != "C00000"


def test_par_confirmado_e_mesmo_dono_sem_telefone(inspetor_limpo):
    ids = (1115936411, 1118034759)
    assert any({str(ids[0]), str(ids[1])} <= g for g in rc.MESMO_DONO_CONFIRMADO)
    a, b = _correr(*_par(ids=ids))
    for x in (a, b):
        assert x["mesmo_dono"] and not x["dup_fotos"] and not x["copiado_por"]
        assert x["cor"] != "C00000"
