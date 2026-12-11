# -*- coding: utf-8 -*-
"""Cria rotulagem/Rotulagem_anuncios.xlsx: ~150 anúncios reais para o Diogo marcar como verdadeiro / burla / não sei.

Amostra estratificada (semente fixa, para ser sempre a mesma):
  1. todos os que o radar diz serem burla (risco alto do inspetor, ou vermelho por motivo de burla);
  2. todos os que têm fotos iguais noutra conta (cópia, original ou mesmo dono);
  3. todos os de risco médio;
  4. o resto, ao acaso, entre os verdes, azuis e cinzentos, até chegar a ~150.
As residências ficam de fora. As linhas ficam baralhadas e a opinião do radar vai numa área escondida
à direita (colunas agrupadas), para não enviesar quem rotula.

Uso:  py -3 rotulagem/criar_rotulagem.py [--n 150] [--substituir]
"""
import argparse
import json
import os
import random

PASTA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAIDA = os.path.join(PASTA, "rotulagem", "Rotulagem_anuncios.xlsx")
SEMENTE = 20261211
CAMBIO = 4.40
ROTULOS = ("verdadeiro", "burla", "não sei")
MOTIVOS_BURLA = ("golpe provável", "fora do OLX", "fotos iguais", "mesmo texto")
SINAIS_FOTOS = ("fotos iguais", "CONTAS DIFERENTES", "MESMO telefone", "mesmas fotos")

COLUNAS = [  # (título, largura)
    ("Nº", 5), ("Rótulo", 13), ("Notas", 30), ("Título", 52), ("Plataforma", 14), ("Link", 15),
    ("Preço total zł", 13), ("Preço total €", 12), ("Rua", 24), ("Precisão da morada", 16), ("Conta", 26),
    ("Conta desde", 12), ("Nº de fotos", 8), ("", 3),
    ("Radar: cor", 12), ("Radar: pontos", 9), ("Radar: risco", 11), ("Radar diz burla?", 10),
    ("Radar: motivos e alertas", 90), ("ID", 14),
]
COR_TXT = {"99FF33": "verde", "8DB4E2": "azul", "D9D9D9": "cinzento claro", "808080": "cinzento escuro",
           "C00000": "vermelho"}


def ler(p, padrao):
    try:
        with open(p, encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return padrao


def radar_diz_burla(a):
    """O que conta como "o radar diz burla": risco alto do inspetor ou vermelho por motivo de burla
    (não conta o vermelho por estar reservado ou ser quarto de passagem)."""
    if a.get("risco") == "alto":
        return True
    return a.get("cor") == "C00000" and any(m in x for x in a.get("alertas") or [] for m in MOTIVOS_BURLA)


def tem_fotos_partilhadas(a):
    return any(s in x for x in (a.get("alertas") or []) + (a.get("inspecao") or []) for s in SINAIS_FOTOS)


def carregar_anuncios(pasta=PASTA):
    """Candidatos do radar (dados/radar.json) + os que o PC ainda tem em cache (local/cache_casas.json)."""
    todos = {}
    cache = ler(os.path.join(pasta, "local", "cache_casas.json"), {})
    for a in (cache.values() if isinstance(cache, dict) else cache):
        if isinstance(a, dict) and a.get("id") is not None:
            todos[str(a["id"])] = a
    for a in ler(os.path.join(pasta, "dados", "radar.json"), {}).get("candidatos", []):
        todos[str(a["id"])] = a                          # o radar.json é o mais recente: manda
    return [a for a in todos.values() if a.get("plataforma") != "Residência" and a.get("url") and a.get("titulo")]


def escolher(anuncios, n=150, semente=SEMENTE):
    """Devolve (amostra baralhada, contagem por estrato)."""
    rnd = random.Random(semente)
    ordem = sorted(anuncios, key=lambda a: str(a["id"]))
    estratos = {"burla segundo o radar": [], "fotos iguais noutra conta": [], "risco médio": [], "ao acaso": []}
    for a in ordem:
        if radar_diz_burla(a):
            estratos["burla segundo o radar"].append(a)
        elif tem_fotos_partilhadas(a):
            estratos["fotos iguais noutra conta"].append(a)
        elif a.get("risco") == "médio":
            estratos["risco médio"].append(a)
    usados = {id(a) for v in estratos.values() for a in v}
    resto = [a for a in ordem if id(a) not in usados and a.get("cor") in ("99FF33", "8DB4E2", "D9D9D9", "808080")]
    rnd.shuffle(resto)
    falta = max(0, n - len(usados))
    estratos["ao acaso"] = resto[:falta]
    amostra = [a for v in estratos.values() for a in v]
    rnd.shuffle(amostra)
    return amostra, {k: len(v) for k, v in estratos.items()}


def escrever_excel(amostra, caminho):
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as L
    from openpyxl.worksheet.datavalidation import DataValidation

    base = Font(name="Arial", size=10)
    wb = Workbook()
    ws = wb.active
    ws.title = "Rotular"
    ultima = len(COLUNAS)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=13)
    ws["A1"] = ("Avalia cada anúncio SEM ver a opinião do radar (colunas O–T, escondidas de propósito: não as abras "
                "antes de acabar). Escolhe o rótulo na coluna B. Regras na folha \"Como rotular\".")
    ws["A1"].font = Font(name="Arial", size=10, bold=True, color="9C0006")
    ws["A1"].fill = PatternFill("solid", fgColor="FFF2CC")
    ws["A1"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[1].height = 32
    for j, (tit, larg) in enumerate(COLUNAS, 1):
        c = ws.cell(row=2, column=j, value=tit)
        c.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="305496" if j < 15 else "7F7F7F")
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[L(j)].width = larg
    ws.row_dimensions[2].height = 30
    for i, a in enumerate(amostra, 1):
        tot = a.get("total")
        linha = [i, None, None, (a.get("titulo") or "")[:150], a.get("plataforma") or "OLX", "Abrir anúncio",
                 tot, round(tot / CAMBIO) if tot else None, a.get("rua") or a.get("distrito") or "",
                 a.get("precisao") or "não sei", (a.get("conta_nome") or "")[:60], a.get("conta_desde") or "",
                 len(a.get("fotos") or []), None,
                 COR_TXT.get(a.get("cor"), a.get("cor") or "?"), a.get("pontos"), a.get("risco") or "?",
                 "sim" if radar_diz_burla(a) else "não",
                 " | ".join((a.get("inspecao") or []) + [x for x in a.get("alertas") or []
                                                          if x not in (a.get("inspecao") or [])])[:1500],
                 str(a["id"])]
        r = i + 2
        for j, v in enumerate(linha, 1):
            c = ws.cell(row=r, column=j, value=v)
            c.font = base
            c.alignment = Alignment(vertical="top", wrap_text=j in (3, 4, 19))
        lk = ws.cell(row=r, column=6)
        lk.hyperlink = a["url"]
        lk.font = Font(name="Arial", size=10, color="0563C1", underline="single")
    fim = len(amostra) + 2
    dv = DataValidation(type="list", formula1='"' + ",".join(ROTULOS) + '"', allow_blank=True,
                        showErrorMessage=True, error="Escolhe verdadeiro, burla ou não sei")
    ws.add_data_validation(dv)
    dv.add(f"B3:B{max(fim, 3)}")
    for txt, cor in (("verdadeiro", "C6EFCE"), ("burla", "FFC7CE"), ("não sei", "FFEB9C")):
        ws.conditional_formatting.add(f"B3:B{max(fim, 3)}", CellIsRule(operator="equal", formula=[f'"{txt}"'],
                                                                       fill=PatternFill("solid", fgColor=cor)))
    ws.column_dimensions.group("O", L(ultima), hidden=True, outline_level=1)
    ws.sheet_properties.outlinePr.summaryRight = False
    ws.freeze_panes = "E3"
    ws.auto_filter.ref = f"A2:{L(13)}{max(fim, 3)}"
    ws.cell(row=1, column=15, value="Feitos:").font = Font(name="Arial", size=10, bold=True)
    ws.cell(row=1, column=16, value=f'=COUNTA(B3:B{fim})&" / {len(amostra)}"').font = base

    guia = wb.create_sheet("Como rotular", 0)
    texto = [
        ("Como rotular os anúncios", True),
        ("Objetivo: saber se o inspetor de burlas do radar acerta. Tu dizes o que achas de cada anúncio; "
         "no fim comparo com o que o radar disse.", False),
        ("", False),
        ("Para cada linha da folha \"Rotular\":", True),
        ("1. Clica em \"Abrir anúncio\" (coluna F). Lê o texto, vê as fotos e o perfil de quem publica.", False),
        ("2. Se houver telefone, podes pesquisá-lo em https://www.ktoto.info/ (queixas de outras pessoas) e no Google.", False),
        ("3. Podes pesquisar as fotos no Google Lens / Google Imagens.", False),
        ("4. Escolhe o rótulo na coluna B e, se quiseres, escreve o porquê nas Notas (coluna C).", False),
        ("", False),
        ("burla – marca quando houver pelo menos um destes sinais claros:", True),
        ("• pede dinheiro (caução, reserva, 1.º mês) antes de veres a casa ou de assinares contrato;", False),
        ("• o senhorio diz que está no estrangeiro e não pode mostrar a casa / manda as chaves pelo correio;", False),
        ("• fotos roubadas: aparecem noutro anúncio com outro nome, outra cidade ou outro preço;", False),
        ("• link para um site externo falso (imita OLX, Airbnb, Booking…) ou encurtador de links;", False),
        ("• preço impossível para a zona (muito abaixo dos outros quartos parecidos);", False),
        ("• pagamento por Western Union, cripto, cartões-presente, \"pagamento pelo Airbnb\" fora do site;", False),
        ("• telefone com várias queixas negativas no ktoto.info.", False),
        ("", False),
        ("verdadeiro – parece um quarto real, de um senhorio ou agência normal, sem nenhum dos sinais acima.", True),
        ("", False),
        ("não sei – usa sem medo quando houver dúvida, o anúncio já não existir (escreve \"removido\" nas Notas) "
         "ou não deres para ver o suficiente. Os \"não sei\" não contam na avaliação: é melhor do que adivinhar.", True),
        ("", False),
        ("Muito importante: não abras as colunas cinzentas O–T (a opinião do radar) antes de acabares, "
         "senão a avaliação fica enviesada. A ordem das linhas é aleatória.", True),
        ("Dá para fazer aos poucos: 15 minutos por dia, uns 10–15 anúncios de cada vez. O contador \"Feitos\" "
         "está no topo da folha Rotular.", False),
        ("Quando quiseres ver o resultado: py -3 rotulagem\\avaliar_inspetor.py  → cria rotulagem\\resultados.md", False),
    ]
    for i, (t, negrito) in enumerate(texto, 1):
        c = guia.cell(row=i, column=1, value=t)
        c.font = Font(name="Arial", size=13 if i == 1 else 10, bold=negrito)
        c.alignment = Alignment(wrap_text=True, vertical="top")
    guia.column_dimensions["A"].width = 120
    wb.active = 1
    wb.save(caminho)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=150)
    ap.add_argument("--substituir", action="store_true", help="apaga um Excel já existente (perdes os rótulos!)")
    args = ap.parse_args()
    if os.path.exists(SAIDA) and not args.substituir:
        raise SystemExit(f"{SAIDA} já existe (pode ter rótulos teus). Usa --substituir para o recriar.")
    amostra, contagem = escolher(carregar_anuncios(), args.n)
    escrever_excel(amostra, SAIDA)
    print(f"{len(amostra)} anúncios → {SAIDA}")
    for k, v in contagem.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
