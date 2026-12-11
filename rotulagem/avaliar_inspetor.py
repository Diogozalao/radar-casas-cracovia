# -*- coding: utf-8 -*-
"""Lê o Excel de rotulagem preenchido e mede se o inspetor de burlas acerta.

"O radar diz burla" = risco alto do inspetor ou vermelho por motivo de burla (coluna "Radar diz burla?").
Os "não sei" e as linhas sem rótulo ficam de fora das contas.

Uso:  py -3 rotulagem/avaliar_inspetor.py [Excel] [resultados.md]
"""
import os
import sys

PASTA = os.path.dirname(os.path.abspath(__file__))
EXCEL = os.path.join(PASTA, "Rotulagem_anuncios.xlsx")
RESULTADOS = os.path.join(PASTA, "resultados.md")


def ler_linhas(caminho):
    from openpyxl import load_workbook
    ws = load_workbook(caminho, data_only=True)["Rotular"]
    cab = [c.value for c in ws[2]]
    ix = {nome: cab.index(nome) for nome in ("Nº", "Rótulo", "Notas", "Título", "Radar diz burla?",
                                            "Radar: risco", "Radar: motivos e alertas")}
    linhas = []
    for r in ws.iter_rows(min_row=3, values_only=True):
        if r[ix["Nº"]] is None:
            continue
        linhas.append({"n": r[ix["Nº"]], "rotulo": (str(r[ix["Rótulo"]] or "")).strip().lower(),
                       "notas": r[ix["Notas"]] or "", "titulo": r[ix["Título"]] or "",
                       "radar_burla": str(r[ix["Radar diz burla?"]] or "").strip().lower() == "sim",
                       "risco": r[ix["Radar: risco"]], "motivos": r[ix["Radar: motivos e alertas"]] or ""})
    return linhas


def calcular(linhas):
    feitos = [x for x in linhas if x["rotulo"] in ("verdadeiro", "burla", "não sei")]
    validos = [x for x in feitos if x["rotulo"] in ("verdadeiro", "burla")]
    vp = [x for x in validos if x["rotulo"] == "burla" and x["radar_burla"]]
    fp = [x for x in validos if x["rotulo"] == "verdadeiro" and x["radar_burla"]]
    fn = [x for x in validos if x["rotulo"] == "burla" and not x["radar_burla"]]
    vn = [x for x in validos if x["rotulo"] == "verdadeiro" and not x["radar_burla"]]
    div = lambda a, b: a / b if b else None
    precisao = div(len(vp), len(vp) + len(fp))
    recall = div(len(vp), len(vp) + len(fn))
    f1 = div(2 * precisao * recall, precisao + recall) if precisao is not None and recall is not None else None
    return {"total": len(linhas), "rotulados": len(feitos), "nao_sei": len(feitos) - len(validos),
            "validos": len(validos), "vp": vp, "fp": fp, "fn": fn, "vn": vn, "precisao": precisao,
            "recall": recall, "f1": f1, "falsos_alarmes": div(len(fp), len(fp) + len(vn)),
            "exatidao": div(len(vp) + len(vn), len(validos))}


def _pct(x):
    return "—" if x is None else f"{x * 100:.1f} %"


def relatorio(m):
    L = ["# Avaliação do inspetor de burlas", "",
         f"Rotulados: **{m['rotulados']} de {m['total']}** ({m['nao_sei']} \"não sei\", fora das contas) · "
         f"usados na avaliação: **{m['validos']}**", "",
         "## Matriz de confusão", "",
         "| | Tu dizes burla | Tu dizes verdadeiro |", "|---|---:|---:|",
         f"| **Radar diz burla** | {len(m['vp'])} (acertou) | {len(m['fp'])} (falso alarme) |",
         f"| **Radar diz que não** | {len(m['fn'])} (escapou) | {len(m['vn'])} (acertou) |", "",
         "## Números", "",
         f"- Precisão (quando o radar diz burla, acerta): **{_pct(m['precisao'])}**",
         f"- Recall (das burlas verdadeiras, quantas apanha): **{_pct(m['recall'])}**",
         f"- F1: **{_pct(m['f1'])}**",
         f"- Falsos alarmes (anúncios verdadeiros marcados como burla): **{_pct(m['falsos_alarmes'])}**",
         f"- Exatidão global: **{_pct(m['exatidao'])}**", ""]
    for chave, tit in (("fp", "Falsos alarmes (radar disse burla, tu disseste verdadeiro)"),
                       ("fn", "Burlas que escaparam (tu disseste burla, o radar não)")):
        L.append(f"## {tit}: {len(m[chave])}")
        L.append("")
        for x in m[chave]:
            L.append(f"- Nº {x['n']}: {x['titulo'][:80]} — radar: risco {x['risco']}; {x['motivos'][:200]}"
                     + (f" — notas: {x['notas']}" if x["notas"] else ""))
        L.append("")
    if m["validos"] < 30:
        L.append(f"_Ainda só há {m['validos']} rótulos úteis: os números vão mudar bastante até haver mais._")
    return "\n".join(L) + "\n"


def main():
    excel = sys.argv[1] if len(sys.argv) > 1 else EXCEL
    saida = sys.argv[2] if len(sys.argv) > 2 else RESULTADOS
    m = calcular(ler_linhas(excel))
    with open(saida, "w", encoding="utf-8") as f:
        f.write(relatorio(m))
    print(f"{m['rotulados']} rotulados ({m['validos']} úteis) · precisão {_pct(m['precisao'])} · "
          f"recall {_pct(m['recall'])} · F1 {_pct(m['f1'])} → {saida}")


if __name__ == "__main__":
    main()
