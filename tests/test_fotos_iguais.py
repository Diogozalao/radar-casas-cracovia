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


def test_original_apagado_nao_conta_como_copia_feita_depois(inspetor_limpo):
    velho, novo = _par()
    del velho["criado"]                                  # a memória dos apagados não guarda a data de criação
    rc.detetar_duplicados([novo], {novo["id"]: novo}, {str(velho["id"]): velho})
    assert novo["republicado"] and not novo["copiado_por"] and not novo["dup_fotos"]


def test_no_mesmo_portal_sem_conta_nao_se_compara(inspetor_limpo):
    a, b = _par()
    for x in (a, b):
        x["plataforma"], x["conta_id"] = "Morizon", f"Morizon:{x['id']}"
    _correr(a, b)
    for x in (a, b):
        assert not (x["dup_fotos"] or x["copiado_por"] or x["dup_texto"])


def test_fotos_diferentes_nao_dao_alerta(inspetor_limpo):
    a, b = _par()
    b["hashes"] = [OUTRA, 0x5555_5555_AAAA_AAAA]
    _correr(a, b)
    for x in (a, b):
        assert not x["dup_fotos"] and not x["copiado_por"] and not x["mesmo_dono"]


def test_mesmo_telefone_e_mesmo_dono(inspetor_limpo):
    a, b = _correr(*_par("Kontakt: 601 202 303", "Zadzwoń +48 601-202-303"))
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


def test_pdq_apanha_foto_com_cor_e_contraste_mudados():
    """Uma cópia com brilho e contraste mexidos escapa ao dHash (mais de 6 bits) mas não ao PDQ."""
    import pytest
    pytest.importorskip("pdqhash")   # sem wheel para o Python do PC (3.15): o radar segue só com o dHash
    import random
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
    from radar import inspetor as I
    random.seed(1)
    im = Image.new("RGB", (400, 300), "white")
    d = ImageDraw.Draw(im)
    for _ in range(40):
        x, y = random.randint(0, 380), random.randint(0, 280)
        d.rectangle([x, y, x + random.randint(10, 120), y + random.randint(10, 90)],
                    fill=tuple(random.randint(0, 255) for _ in range(3)))
    im = im.filter(ImageFilter.GaussianBlur(2))
    copia = ImageEnhance.Contrast(ImageEnhance.Brightness(im).enhance(1.3)).enhance(0.6)
    outra = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(outra).ellipse([50, 50, 350, 250], fill="navy")
    outra = outra.filter(ImageFilter.GaussianBlur(2))
    a = {"hashes": [I._dhash_img(im)], "pdq": [I._pdq_img(im)]}
    b = {"hashes": [I._dhash_img(copia)], "pdq": [I._pdq_img(copia)]}
    c = {"hashes": [I._dhash_img(outra)], "pdq": [I._pdq_img(outra)]}
    assert bin(a["hashes"][0] ^ b["hashes"][0]).count("1") > 6      # o dHash sozinho não apanhava
    assert I.fotos_em_comum(a, b) == 1
    assert I.fotos_em_comum(a, c) == 0
