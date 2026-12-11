# -*- coding: utf-8 -*-
"""Rotulagem: amostra estratificada, Excel e cálculo de precisão/recall do inspetor (Excel sintético)."""
from openpyxl import load_workbook

from rotulagem import avaliar_inspetor as av
from rotulagem import criar_rotulagem as cr


def _a(i, **k):
    a = {"id": i, "url": f"https://www.olx.pl/d/oferta/x-ID{i}.html", "titulo": f"Pokój {i}", "cor": "D9D9D9",
         "risco": "baixo", "alertas": [], "inspecao": [], "total": 1300, "fotos": ["f"] * 4}
    a.update(k)
    return a


def _anuncios():
    out = [_a(i) for i in range(100)]
    out += [_a(200, risco="alto", cor="C00000", alertas=["🚨 golpe provável: pede dinheiro antes de veres a casa"]),
            _a(201, cor="C00000", alertas=["⚠ fotos iguais às de outra conta, que publicou primeiro: 9"]),
            _a(202, cor="C00000", alertas=["o título diz reservado/arrendado"]),           # vermelho mas não é burla
            _a(203, cor="808080", alertas=["⚠ CONTAS DIFERENTES com as mesmas fotos: 201"]),
            _a(204, risco="médio", inspecao=["faz pressão para decidires depressa"]),
            _a(205, plataforma="Residência")]
    return out


def test_radar_diz_burla():
    a = {x["id"]: x for x in _anuncios()}
    assert cr.radar_diz_burla(a[200]) and cr.radar_diz_burla(a[201])
    assert not cr.radar_diz_burla(a[202]) and not cr.radar_diz_burla(a[203]) and not cr.radar_diz_burla(a[0])


def test_amostra_estratificada_e_fixa():
    anuncios = [a for a in _anuncios() if a.get("plataforma") != "Residência"]
    amostra, cont = cr.escolher(anuncios, n=20)
    ids = {a["id"] for a in amostra}
    assert len(amostra) == 20 and {200, 201, 203, 204} <= ids
    assert cont == {"burla segundo o radar": 2, "fotos iguais noutra conta": 1, "risco médio": 1, "ao acaso": 16}
    assert [a["id"] for a in cr.escolher(anuncios, n=20)[0]] == [a["id"] for a in amostra]   # semente fixa


def test_excel_avaliacao_e_relatorio(tmp_path):
    anuncios = [a for a in _anuncios() if a.get("plataforma") != "Residência"]
    amostra, _ = cr.escolher(anuncios, n=12)
    xl = tmp_path / "r.xlsx"
    cr.escrever_excel(amostra, str(xl))
    wb = load_workbook(xl)
    ws = wb["Rotular"]
    assert ws.column_dimensions["O"].hidden                     # opinião do radar escondida
    assert ws["F3"].hyperlink is not None and ws["B3"].value is None
    # o Diogo rotula: 200 burla (acerto), 201 verdadeiro (falso alarme), 204 burla (escapou), resto verdadeiro
    for r in range(3, ws.max_row + 1):
        i = ws.cell(row=r, column=20).value
        ws.cell(row=r, column=2, value={"200": "burla", "201": "verdadeiro", "204": "burla",
                                        "0": "não sei"}.get(i, "verdadeiro" if r % 2 else None))
    wb.save(xl)
    m = av.calcular(av.ler_linhas(str(xl)))
    assert (len(m["vp"]), len(m["fp"]), len(m["fn"])) == (1, 1, 1)
    assert m["precisao"] == 0.5 and m["recall"] == 0.5 and m["f1"] == 0.5
    assert 0 < m["falsos_alarmes"] < 1
    md = av.relatorio(m)
    assert "Matriz de confusão" in md and "Falsos alarmes" in md and "50.0 %" in md


def test_sem_rotulos_nao_rebenta():
    m = av.calcular([{"n": 1, "rotulo": "", "radar_burla": True, "titulo": "x", "risco": "alto", "motivos": "",
                      "notas": ""}])
    assert m["rotulados"] == 0 and m["precisao"] is None
    assert "—" in av.relatorio(m)
