# -*- coding: utf-8 -*-
"""
Radar de casas – sincronização no PC (corre de 2 em 2 horas e ao iniciar sessão)

  1. Vai buscar os resultados mais recentes da nuvem (git pull).
     Se a nuvem estiver parada/bloqueada há mais de 6 h, faz ela própria a pesquisa (modo de reserva).
  2. Lê as cores que pintaste no "Radar_Casas_Cracovia.xlsx".
  3. Reescreve esse Excel, bem organizado, mantendo as tuas cores e notas.
  4. Passa para o teu Excel principal (folha Alojamentos) todas as casas que pintaste
     com uma das tuas cores – com a mesma cor – e atualiza o estado das casas do OLX
     que já lá estão (ativo / removido / preço mudou).

Uso: python pc_sync.py [--verbose]
"""
import colorsys
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from urllib.parse import quote_plus

PASTA = os.path.dirname(os.path.abspath(__file__))
LOCAL = os.path.join(PASTA, "local")
os.makedirs(LOCAL, exist_ok=True)
F_DEC = os.path.join(LOCAL, "decisoes.json")
F_CACHE = os.path.join(LOCAL, "cache_casas.json")
F_TAB = os.path.join(LOCAL, "estado_tabela.json")
F_LOG = os.path.join(LOCAL, "sync_log.txt")
RADAR_XLSX = os.path.join(PASTA, "Radar_Casas_Cracovia.xlsx")
FOLHA_FB = "Facebook (enviados por ti)"
BACKUPS = os.path.join(PASTA, "backups_excel")
VERBOSE = "--verbose" in sys.argv

PALETA = {  # as tuas cores → significado (ordem = preferência)
    "99FF33": "Verde – excelente",
    "8DB4E2": "Azul – muito interessante (quase verde)",
    "D9D9D9": "Cinzento claro – não é má, há melhor",
    "808080": "Cinzento escuro – fora dos critérios",
    "C00000": "Vermelho – fora de questão",
}
PARA_ORCAMENTO = ("99FF33", "8DB4E2")     # estas cores passam sozinhas para o teu Orçamento
ORDEM_COR = {c: i for i, c in enumerate(PALETA)}
ESCURAS = {"808080", "C00000"}
ALIAS = {  # cores parecidas da paleta do Excel que também aceito
    "92D050": "99FF33", "00FF00": "99FF33", "00B050": "99FF33", "C6EFCE": "99FF33", "A9D08E": "99FF33",
    "9BC2E6": "8DB4E2", "BDD7EE": "8DB4E2", "B4C6E7": "8DB4E2", "8EA9DB": "8DB4E2", "ADB9CA": "8DB4E2", "558ED5": "8DB4E2",
    "BFBFBF": "D9D9D9", "F2F2F2": "D9D9D9", "E7E6E6": "D9D9D9",
    "A6A6A6": "808080", "7F7F7F": "808080", "595959": "808080",
    "FF0000": "C00000", "C0504D": "C00000", "E6B8B7": None,
}
AGORA = dt.datetime.now()
HOJE = AGORA.strftime("%d/%m %H:%M")
PK = (50.07143, 19.94328)
DEST_PK = "Politechnika Krakowska, Warszawska 24, Kraków"


def log(msg):
    linha = f"[{AGORA:%Y-%m-%d %H:%M}] {msg}"
    if VERBOSE:
        print(linha, flush=True)
    try:
        with open(F_LOG, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
    except OSError:
        pass


def ler(p, padrao):
    try:
        with open(p, encoding="utf-8-sig") as f:   # aceita ficheiros com BOM (PowerShell)
            return json.load(f)
    except Exception:
        return padrao


def gravar(p, obj):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def excel_principal():
    c = [f for f in glob.glob(os.path.join(PASTA, "Orcamento_Alojamento*.xlsx")) if not os.path.basename(f).startswith("~")]
    return max(c, key=os.path.getmtime) if c else None


def livre(caminho):
    if not os.path.exists(caminho):
        return True
    if os.path.exists(os.path.join(os.path.dirname(caminho), "~$" + os.path.basename(caminho))):
        return False
    try:
        with open(caminho, "r+b"):
            return True
    except OSError:
        return False


def guardar_wb(wb, destino):
    try:
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass
    tmp = os.path.join(PASTA, "~sync_tmp.xlsx")
    wb.save(tmp)
    try:
        os.replace(tmp, destino)
        return True
    except OSError as e:
        log(f"Não consegui gravar {os.path.basename(destino)} ({e}).")
        os.remove(tmp)
        return False


def backup(caminho):
    os.makedirs(BACKUPS, exist_ok=True)
    d = os.path.join(BACKUPS, f"{AGORA:%Y-%m-%d}_" + os.path.basename(caminho))
    if not os.path.exists(d):
        shutil.copy2(caminho, d)
    for f in sorted(glob.glob(os.path.join(BACKUPS, "*.xlsx")))[:-15]:
        os.remove(f)


def slug(url):
    m = re.search(r"-ID([0-9A-Za-z]+)\.html", url or "")
    return m.group(1) if m else None


# ------------------------------------------------------------------ 1. dados da nuvem
def obter_dados():
    if os.path.isdir(os.path.join(PASTA, ".git")):
        try:
            r = subprocess.run(["git", "pull", "--ff-only", "--quiet"], cwd=PASTA, capture_output=True, text=True,
                               timeout=90, creationflags=0x08000000 if os.name == "nt" else 0)
            if r.returncode != 0:
                # os ficheiros da nuvem (dados/ e README.md) nunca são editados no PC: repõe-nos e tenta outra vez
                subprocess.run(["git", "checkout", "--", "dados", "README.md"], cwd=PASTA, capture_output=True,
                               timeout=60, creationflags=0x08000000 if os.name == "nt" else 0)
                r = subprocess.run(["git", "pull", "--ff-only", "--quiet"], cwd=PASTA, capture_output=True, text=True,
                                   timeout=90, creationflags=0x08000000 if os.name == "nt" else 0)
            if r.returncode != 0:
                log("git pull falhou: " + (r.stderr or r.stdout)[-300:])
        except Exception as e:
            log(f"git pull falhou: {e}")
    nuvem = ler(os.path.join(PASTA, "dados", "execucao.json"), {})
    try:
        idade_h = (AGORA - dt.datetime.fromisoformat(nuvem["quando"])).total_seconds() / 3600
    except Exception:
        idade_h = 999
    pasta = "dados"
    if not nuvem.get("ok") or idade_h > 6:
        local = ler(os.path.join(LOCAL, "execucao.json"), {})
        try:
            idade_local = (AGORA - dt.datetime.fromisoformat(local["quando"])).total_seconds() / 3600
        except Exception:
            idade_local = 999
        if idade_local > 1.9:
            log(f"A nuvem não está a funcionar (última execução há {idade_h:.0f} h, ok={nuvem.get('ok')}). "
                "Vou pesquisar a partir do PC.")
            if not os.path.exists(os.path.join(LOCAL, "estado.json")) and os.path.exists(os.path.join(PASTA, "dados", "estado.json")):
                for f in ("estado.json", "geocodificacao.json", "osm.json"):
                    if os.path.exists(os.path.join(PASTA, "dados", f)):
                        shutil.copy2(os.path.join(PASTA, "dados", f), os.path.join(LOCAL, f))
            try:
                subprocess.run([sys.executable, os.path.join(PASTA, "radar_core.py"), "--local"], cwd=PASTA,
                               timeout=2400, creationflags=0x08000000 if os.name == "nt" else 0)
            except Exception as e:
                log(f"Pesquisa local falhou: {e}")
        if ler(os.path.join(LOCAL, "execucao.json"), {}).get("ok"):
            pasta = "local"
    base = os.path.join(PASTA, pasta) if pasta == "dados" else LOCAL
    return ler(os.path.join(base, "radar.json"), {}), ler(os.path.join(base, "ofertas.json"), {}), pasta


# ------------------------------------------------------------------ 2. cores
def cores_tema(wb):
    """Lê as cores do tema do Excel (para cores escolhidas na paleta do Excel)."""
    padrao = ["FFFFFF", "000000", "EEECE1", "1F497D", "4F81BD", "C0504D", "9BBB59", "8064A2", "4BACC6", "F79646",
              "0000FF", "800080"]
    try:
        xml = wb.loaded_theme.decode("utf-8") if isinstance(wb.loaded_theme, bytes) else wb.loaded_theme
        esq = re.search(r"<a:clrScheme.*?</a:clrScheme>", xml, re.S).group(0)
        cores = []
        for nome in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
                     "hlink", "folHlink"):
            bloco = re.search(rf"<a:{nome}>(.*?)</a:{nome}>", esq, re.S).group(1)
            m = re.search(r'srgbClr val="([0-9A-Fa-f]{6})"', bloco) or re.search(r'lastClr="([0-9A-Fa-f]{6})"', bloco)
            cores.append(m.group(1).upper() if m else "000000")
        # no Excel o índice 0 é lt1 e o 1 é dk1 (e 2/3 trocados)
        cores[0], cores[1], cores[2], cores[3] = cores[1], cores[0], cores[3], cores[2]
        return cores
    except Exception:
        return padrao


def aplicar_tint(hexcor, tint):
    r, g, b = (int(hexcor[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    l = l * (1 + tint) if tint < 0 else l * (1 - tint) + tint
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return "".join(f"{round(x * 255):02X}" for x in (r, g, b))


def cor_celula(cell, tema):
    f = cell.fill
    if not f or f.fill_type != "solid":
        return None
    c = f.fgColor
    try:
        if c.type == "rgb" and isinstance(c.rgb, str):
            return c.rgb[-6:].upper()
        if c.type == "theme":
            return aplicar_tint(tema[c.theme], c.tint or 0)
        if c.type == "indexed":
            from openpyxl.styles.colors import COLOR_INDEX
            return COLOR_INDEX[c.indexed][-6:].upper()
    except Exception:
        return None
    return None


def paleta_mais_proxima(hexcor):
    if not hexcor or hexcor in ("FFFFFF", "000000"):
        return None
    if hexcor in ALIAS:
        return ALIAS[hexcor]
    r, g, b = (int(hexcor[i:i + 2], 16) for i in (0, 2, 4))
    melhor, dist = None, 1e9
    for p in PALETA:
        pr, pg, pb = (int(p[i:i + 2], 16) for i in (0, 2, 4))
        d = ((r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2) ** 0.5
        if d < dist:
            melhor, dist = p, d
    return melhor if dist <= 45 else None


def ler_decisoes(dec):
    """Lê o Excel do radar: se uma linha tem uma cor diferente da que o radar pôs, essa cor é a TUA (manda)."""
    if not os.path.exists(RADAR_XLSX):
        return
    from openpyxl import load_workbook
    try:
        wb = load_workbook(RADAR_XLSX)
    except Exception as e:
        log(f"Não consegui ler o Excel do radar: {e}")
        return
    tema = cores_tema(wb)
    if "Quartos" in wb.sheetnames:            # formato antigo (primeira versão do radar)
        folhas = [(wb[n], 3) for n in ("Quartos", "Apartamentos para grupo", FOLHA_FB) if n in wb.sheetnames]
    else:
        folhas = [(wb["Alojamentos"], 5)] if "Alojamentos" in wb.sheetnames else []
    for ws, lcab in folhas:
        cab = {str(ws.cell(lcab, c).value or "").strip(): c for c in range(1, ws.max_column + 1)}
        ci, cn = cab.get("ID"), cab.get("A tua nota")
        if not ci:
            continue
        for r in range(lcab + 1, ws.max_row + 1):
            idv = ws.cell(r, ci).value
            if not idv:
                continue
            idv = str(idv)
            votos = {}
            for c in (2, 3, 4, 7):
                p = paleta_mais_proxima(cor_celula(ws.cell(r, c), tema))
                if p:
                    votos[p] = votos.get(p, 0) + 1
            lida = max(votos, key=votos.get) if votos else None
            d = dec.setdefault(idv, {})
            escrita = d.get("escrita")
            if lcab == 3:                      # formato antigo: qualquer cor é decisão tua
                if lida and lida != d.get("manual"):
                    d["manual"] = lida
            elif lida != escrita:
                if lida is None:
                    if d.get("manual"):
                        log(f"{idv}: tiraste a cor – volta à cor do radar.")
                    d["manual"] = None
                elif lida != d.get("manual"):
                    d["manual"] = lida
                    log(f"{idv}: escolheste {PALETA[lida]} (manda sobre a cor do radar).")
            nota = ws.cell(r, cn).value if cn else None
            if nota or d.get("nota"):
                d["nota"] = nota


def cor_final(a, dec):
    d = dec.get(str(a["id"])) or {}
    return d.get("manual") or a.get("cor") or "D9D9D9"


# ------------------------------------------------------------------ 3. Excel do radar (igual ao Orçamento)
EXTRA = [("Cor do radar", 20), ("Pontos", 7), ("A pé até à PK (min)", 9), ("A pé até ao Rynek (min)", 9),
         ("Elétrico mais perto (m)", 9), ("Supermercado mais perto", 18), ("Cama", 11), ("Quarto m²", 7),
         ("Cozinha", 10), ("Aquecimento", 11), ("Pontos fortes", 34), ("Alertas", 40), ("Estado", 11),
         ("Particular / empresa", 10), ("Conta desde", 10), ("Visto 1.ª vez", 10), ("A tua nota", 26), ("ID", 11)]


def mapa_colunas(ws):
    cab = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(5, c).value
        if isinstance(v, str):
            cab[v.strip().lower()] = c

    def col(prefixo, padrao):
        return next((c for k, c in cab.items() if k.startswith(prefixo.lower())), padrao)
    return {"n": 1, "nome": col("Nome", 2), "tipo": col("Tipo", 3), "morada": col("Morada", 4),
            "dist": col("Distância", 5), "tempo": col("Tempo", 6), "desc": col("Descrição", 7), "link": col("Anúncio", 8),
            "maps": col("Ver trajeto", 9), "ver": col("Verificado", 10), "passe": col("Precisa de passe", 17),
            "desp": col("Despesas", 18), "contr": col("Contrato", 19), "meses": col("Meses", 20),
            "imin": col("Preço mín. (zł)", 38), "imax": col("Preço máx. (zł)", 39), "ienc": col("Encargos fixos (zł", 40),
            "icau": col("Caução (zł)", 41), "itax": col("Taxa inicial (zł)", 42)}


def linha_modelo(ws, C):
    """Linha vazia '(adiciona aqui uma casa)' do Orçamento: dá os estilos e as fórmulas."""
    for r in range(6, ws.max_row + 1):
        if str(ws.cell(r, C["nome"]).value or "").startswith("(adiciona"):
            return r
    return ws.max_row


def formulas_modelo(ws, r0, ncol):
    f = {}
    for c in range(1, ncol + 1):
        v = ws.cell(r0, c).value
        if isinstance(v, str) and v.startswith("="):
            f[c] = v
    return f


def renumerar(formula, de, para):
    return re.sub(rf"(?<![A-Za-z0-9_])([A-Z]{{1,3}}){de}(?!\d)", lambda m: f"{m.group(1)}{para}", formula)


def estado_de(a, ids_cand, ativos):
    if a.get("fonte"):
        pv = a.get("primeira_vez") or ""
        return f"enviado {pv[8:10]}/{pv[5:7]}"
    if str(a["id"]) not in ids_cand:
        return "removido" if a["id"] not in ativos else "fora dos critérios agora"
    try:
        novo = (AGORA - dt.datetime.fromisoformat(a["primeira_vez"])).total_seconds() < 48 * 3600 and not a.get("base")
    except Exception:
        novo = False
    return "NOVO" if novo else ("reservado" if a.get("reservado") else "ativo")


def valores_casa(a, estado=None, cor=None):
    """Valores das colunas de entrada do Orçamento para uma casa do radar."""
    media = (a["total"] - a["preco"]) if a.get("total") and a.get("preco") and a.get("categoria") != 15 else 0
    v = {"nome": (a.get("rua") or a.get("distrito") or ("Facebook" if a.get("fonte") else "OLX")) + " – " + a["titulo"][:55],
         "tipo": "Apartamento inteiro (grupo)" if a.get("categoria") == 15 else
                 ("Cama em quarto duplo" if a.get("tipo_quarto") == "two" else "Quarto em apartamento"),
         "morada": ", ".join(x for x in (a.get("rua"), a.get("distrito")) if x),
         "dist": round((a.get("m_pk") or 0) / 1000, 1) or None,
         "tempo": (f"~{a['min_pk']} min a pé (Rynek {a['min_rynek']} min)" if a.get("min_pk") is not None else ""),
         "desc": resumo_pt(a),
         "ver": f"Radar: {PALETA.get(cor, '')} · {a.get('pontos')} pts · {estado or 'ativo'} ({HOJE})",
         "passe": "Não" if (a.get("min_pk") or 99) <= 20 else "Sim", "desp": 0,
         "contr": ((f"Aceita: “{a['curto']}”" if a.get("curto") else "") +
                   (f" ⚠ {a['longo']}" if a.get("longo") else "")) or "Não indica – pedir 1/03 a 30/06",
         "meses": 12 if a.get("longo") and "12" in a["longo"] else None,
         "imax": None, "itax": 0}
    if a.get("categoria") == 15:
        v.update(imin=a.get("total"), ienc=0)
    else:
        v.update(imin=a.get("preco") if a.get("total") else None, ienc=max(0, media))
    if a.get("kaucja"):
        v["icau"] = a["kaucja"]
    return v


def escrever_links(ws, r, C, a):
    from openpyxl.styles import Font
    if a.get("url"):
        lk = ws.cell(r, C["link"]); lk.value = "Abrir anúncio"; lk.hyperlink = a["url"]
        lk.font = Font(name="Arial", color="0563C1", underline="single")
    if a.get("coord"):
        mp = ws.cell(r, C["maps"]); mp.value = "Ver trajeto"
        mp.hyperlink = (f"https://www.google.com/maps/dir/?api=1&origin={a['coord'][0]},{a['coord'][1]}"
                        f"&destination={quote_plus(DEST_PK)}&travelmode=walking")
        mp.font = Font(name="Arial", color="0563C1", underline="single")


def pintar_linha(ws, r, ncol, cor):
    from openpyxl.styles import PatternFill, Font
    import copy
    for c in range(1, ncol + 1):
        cell = ws.cell(r, c)
        cell.fill = PatternFill("solid", fgColor="FF" + cor)
        if cor in ESCURAS:
            f = copy.copy(cell.font)
            cell.font = Font(name=f.name or "Arial", size=f.size, bold=f.bold, italic=f.italic,
                             underline=f.underline, color="FFFFFF")


def alargar_intervalos(ws, fim):
    from openpyxl.formatting.formatting import ConditionalFormattingList
    antigo = ws.conditional_formatting
    ws.conditional_formatting = ConditionalFormattingList()
    for cf in antigo:
        rng = " ".join(re.sub(r"\d+$", str(fim), p) for p in str(cf.sqref).split())
        for regra in cf.rules:
            ws.conditional_formatting.add(rng, regra)
    for dv in ws.data_validations.dataValidation:
        dv.sqref = type(dv.sqref)(" ".join(re.sub(r"\d+$", str(fim), p) for p in str(dv.sqref).split()))


def escrever_radar(radar, ofertas, dec, cache, principal):
    """Copia o teu Orçamento (mesmas colunas, fórmulas, bolsa e parâmetros) e enche-o com as casas do radar."""
    import copy
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as CL
    wb = load_workbook(principal)
    ws = wb["Alojamentos"] if "Alojamentos" in wb.sheetnames else wb.worksheets[0]
    C = mapa_colunas(ws)
    ncol = ws.max_column
    r0 = linha_modelo(ws, C)
    estilos = [copy.copy(ws.cell(r0, c)._style) for c in range(1, ncol + 1)]
    forms = formulas_modelo(ws, r0, ncol)
    altura = 41.4

    cand = radar.get("candidatos", []) + radar.get("manuais", [])
    ids_cand = {str(a["id"]) for a in radar.get("candidatos", [])}
    ativos = {v["id"] for v in (ofertas.get("ofertas") or {}).values()}
    vistos = {str(a["id"]) for a in cand}
    for idv, d in dec.items():           # casas com decisão tua que já não são candidatas
        if d.get("manual") and idv not in vistos and idv in cache:
            cand.append(cache[idv])
    lista = sorted(cand, key=lambda a: (ORDEM_COR.get(cor_final(a, dec), 9), -(a.get("pontos") or 0)))

    # limpar a tabela antiga
    for r in range(6, ws.max_row + 1):
        for c in range(1, ncol + len(EXTRA) + 1):
            cell = ws.cell(r, c)
            cell.value = None
            cell.hyperlink = None
            if c <= ncol:
                cell._style = copy.copy(estilos[c - 1])
    # cabeçalhos extra do radar
    ws.cell(4, ncol + 1, "RADAR – critérios, alertas e a tua decisão")
    ws.cell(4, ncol + 1).font = Font(name="Arial", bold=True, color="FFFFFF")
    ws.cell(4, ncol + 1).fill = PatternFill("solid", fgColor="1F3864")
    ws.merge_cells(start_row=4, start_column=ncol + 1, end_row=4, end_column=ncol + len(EXTRA))
    for j, (n, w) in enumerate(EXTRA, ncol + 1):
        c = ws.cell(5, j, n)
        c._style = copy.copy(ws.cell(5, C["nome"])._style)
        ws.column_dimensions[CL(j)].width = w
    ws["A1"] = f"Radar de casas em Cracóvia – {len(lista)} alojamentos encontrados (atualizado a {AGORA:%d/%m/%Y %H:%M})"
    ws["A2"] = ("Mesma estrutura do teu Orçamento (preços em zł e €, renda, caução, bolsa). Cores postas pelo radar: "
                "verde = excelente, azul = muito interessante, cinzento claro = há melhor, cinzento escuro = fora dos "
                "critérios, vermelho = fora de questão. Se pintares uma linha com outra destas cores, a TUA cor manda. "
                "Verdes e azuis passam sozinhos para o teu Orçamento. Os parâmetros (bolsa, câmbio…) vêm do Orçamento.")
    ws["A2"].alignment = Alignment(wrap_text=True, vertical="top")

    for i, a in enumerate(lista):
        r = 6 + i
        for c in range(1, ncol + 1):
            ws.cell(r, c)._style = copy.copy(estilos[c - 1])
        for c, f in forms.items():
            ws.cell(r, c).value = renumerar(f, r0, r)
        ws.cell(r, 1).value = i + 1
        cor = cor_final(a, dec)
        estado = estado_de(a, ids_cand, ativos)
        for k, v in valores_casa(a, estado, cor).items():
            ws.cell(r, C[k]).value = v
        escrever_links(ws, r, C, a)
        loja = f"{a.get('loja_nome') or 'loja'} – {a['loja_m']} m" if a.get("loja_m") is not None else ""
        d = dec.get(str(a["id"])) or {}
        extra = [PALETA.get(cor, "") + (" (tua)" if d.get("manual") else ""), a.get("pontos"), a.get("min_pk"),
                 a.get("min_rynek"), a.get("tram_m"), loja, a.get("cama"), a.get("quarto_m2"), a.get("cozinha"),
                 a.get("aquecimento"), "; ".join(a.get("fortes") or []), "; ".join(a.get("alertas") or []), estado,
                 "empresa" if a.get("empresa") else "particular", a.get("conta_desde"),
                 (a.get("primeira_vez") or "")[:10], d.get("nota"), str(a["id"])]
        for j, v in enumerate(extra, ncol + 1):
            c = ws.cell(r, j, v)
            c.font = Font(name="Arial", size=10, bold=(j == ncol + 1), color="FFFFFF" if cor in ESCURAS else "000000")
            c.alignment = Alignment(wrap_text=j in (ncol + 11, ncol + 12), vertical="top")
        pintar_linha(ws, r, ncol + len(EXTRA), cor)
        ws.row_dimensions[r].height = altura
        dec.setdefault(str(a["id"]), {})["escrita"] = cor
        cache[str(a["id"])] = a
    fim = 6 + len(lista) + 7
    for r in range(6 + len(lista), fim + 1):            # linhas vazias para acrescentares casas
        for c in range(1, ncol + 1):
            ws.cell(r, c)._style = copy.copy(estilos[c - 1])
        for c, f in forms.items():
            ws.cell(r, c).value = renumerar(f, r0, r)
        ws.cell(r, 1).value = r - 5
        ws.cell(r, C["nome"]).value = "(adiciona aqui uma casa)"
    alargar_intervalos(ws, fim)
    ws.auto_filter.ref = f"A5:{CL(ncol + len(EXTRA))}{fim}"
    ws.freeze_panes = "C6"

    # folhas extra: promoções e ajuda
    ps = wb.create_sheet("Residências – promoções")
    ps["A1"] = "Promoções e ofertas de grupo nos sites das residências (também chegam ao Telegram)"
    ps["A1"].font = Font(name="Arial", size=13, bold=True)
    for j, n in enumerate(("Residência", "O que diz o site", "Visto a", "Link"), 1):
        c = ps.cell(3, j, n); c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
    for i, p in enumerate(radar.get("promocoes", []), 4):
        for j, v in enumerate((p["residencia"], p["texto"], p["visto"][:10], "Abrir"), 1):
            c = ps.cell(i, j, v); c.font = Font(name="Arial", size=10); c.alignment = Alignment(wrap_text=True, vertical="top")
        ps.cell(i, 4).hyperlink = p["url"]
    for col, w in zip("ABCD", (24, 90, 11, 10)):
        ps.column_dimensions[col].width = w
    h = wb.create_sheet("Cores do radar")
    h["A1"] = "Como o radar escolhe as cores"; h["A1"].font = Font(name="Arial", size=14, bold=True)
    regras = {
        "99FF33": "≥ 85 pontos, morada exata, até 25 min a pé da PK e do Rynek, até 325 €/mês com despesas, "
                  "quarto só teu, sem alertas de fachada e sem contrato longo.",
        "8DB4E2": "≥ 75 pontos, sem alertas de fachada (ou apartamento para grupo / post do Facebook bom).",
        "D9D9D9": "55–74 pontos, ou cama em quarto partilhado, ou conta nova / poucas fotos.",
        "808080": "Acima de 350 €, mais de 35 min a pé, contrato de 12 meses ou menos de 55 pontos.",
        "C00000": "Sinais de fachada (fotos ou texto copiados de outra conta, pagamento fora do OLX), reservado "
                  "ou quarto de passagem.",
    }
    for i, (cor, txt) in enumerate(regras.items(), 3):
        c = h.cell(i, 1, PALETA[cor]); c.fill = PatternFill("solid", fgColor="FF" + cor)
        c.font = Font(name="Arial", bold=True, color="FFFFFF" if cor in ESCURAS else "000000")
        c2 = h.cell(i, 2, txt); c2.font = Font(name="Arial", size=10); c2.alignment = Alignment(wrap_text=True, vertical="top")
        h.row_dimensions[i].height = 36
    h["A9"] = "A tua cor manda: pinta a linha (pelo menos o Nome) com outra destas cores e o radar respeita-a. " \
              "Verdes e azuis vão para o teu Orçamento; se mudares uma casa do Orçamento para outra cor aqui, " \
              "a linha de lá também muda de cor (não é apagada)."
    h["A9"].alignment = Alignment(wrap_text=True); h.merge_cells("A9:B9"); h.row_dimensions[9].height = 48
    h.column_dimensions["A"].width = 42; h.column_dimensions["B"].width = 100
    wb.active = 0
    return wb


# ------------------------------------------------------------------ 4. Excel principal (Orçamento)
def linhas_olx(ws):
    res = {}
    for r in range(6, ws.max_row + 1):
        for c in range(1, 13):
            h = ws.cell(r, c).hyperlink
            if h and h.target and "olx.pl" in h.target:
                res[slug(h.target)] = r
                break
    return res


def nova_linha(ws, C):
    """Primeira linha livre '(adiciona aqui uma casa)'; se não houver, cria uma copiando a última."""
    import copy
    for r in range(6, ws.max_row + 1):
        v = ws.cell(r, C["nome"]).value
        if v is None or str(v).startswith("(adiciona"):
            if ws.cell(r, C["imin"]).value in (None, ""):
                return r
    ult = ws.max_row
    novo = ult + 1
    for c in range(1, ws.max_column + 1):
        src, dst = ws.cell(ult, c), ws.cell(novo, c)
        dst._style = copy.copy(src._style)
        v = src.value
        if isinstance(v, str) and v.startswith("="):
            dst.value = renumerar(v, ult, novo)
        elif c == 1 and isinstance(v, (int, float)):
            dst.value = v + 1
    ws.row_dimensions[novo].height = ws.row_dimensions[ult].height
    alargar_intervalos(ws, novo)
    if ws.auto_filter.ref:
        ws.auto_filter.ref = re.sub(r"\d+$", str(novo), ws.auto_filter.ref)
    return novo


def resumo_pt(a):
    p = [f"RADAR {AGORA:%d/%m}: " + (f"{a['total']} zł/mês ({a.get('total_base')})." if a.get("total") else "preço não indicado.")]
    if a.get("min_pk") is not None:
        p.append(f"A pé: PK {a['min_pk']} min, Rynek {a['min_rynek']} min.")
    if a.get("tram_m") is not None:
        p.append(f"Elétrico a {a['tram_m']} m.")
    if a.get("loja_m") is not None:
        p.append(f"{a.get('loja_nome') or 'Supermercado'} a {a['loja_m']} m.")
    p.append(f"Cama: {a.get('cama')}; cozinha: {a.get('cozinha')}; aquecimento: {a.get('aquecimento')}.")
    if a.get("fortes"):
        p.append("Pontos fortes: " + "; ".join(a["fortes"][:5]) + ".")
    if a.get("alertas"):
        p.append("Alertas: " + "; ".join(a["alertas"][:5]) + ".")
    p.append(f"Título original: {a.get('titulo')}")
    return " ".join(p)


def atualizar_principal(caminho, dec, cache, ofertas, tab):
    from openpyxl import load_workbook
    wb = load_workbook(caminho)
    ws = wb["Alojamentos"] if "Alojamentos" in wb.sheetnames else wb.worksheets[0]
    C = mapa_colunas(ws)
    ncol = ws.max_column
    mudou, avisos, novas = False, [], 0

    if "Radar OLX" in wb.sheetnames:                     # folha da primeira versão do radar
        del wb["Radar OLX"]
        mudou = True

    existentes = linhas_olx(ws)
    ordem = sorted(cache.items(), key=lambda kv: (ORDEM_COR.get(cor_final(kv[1], dec), 9), -(kv[1].get("pontos") or 0)))
    for idv, a in ordem:
        d = dec.setdefault(idv, {})
        cor = cor_final(a, dec)
        sl = slug(a.get("url"))
        r = existentes.get(sl) if sl else d.get("linha_principal")
        if r is not None and not sl and str(ws.cell(r, C["nome"]).value or "").startswith("(adiciona"):
            r = None
        if r is None:
            if cor not in PARA_ORCAMENTO:
                continue
            r = nova_linha(ws, C)
            for k, v in valores_casa(a, None, cor).items():
                ws.cell(r, C[k]).value = v
            escrever_links(ws, r, C, a)
            if sl:
                existentes[sl] = r
            d["linha_principal"], d["criada_pelo_radar"] = r, True
            pintar_linha(ws, r, ncol, cor)
            d["aplicada"] = cor
            novas += 1
            mudou = True
            log(f"Nova casa no teu Orçamento (linha {r}, {PALETA[cor]}): {a['titulo'][:50]}")
            continue
        # já está no Orçamento: só mudo a cor se a linha foi criada pelo radar ou se escolheste tu a cor
        if d.get("aplicada") != cor and (d.get("criada_pelo_radar") or d.get("manual")):
            if d.get("aplicada") is not None or d.get("manual"):
                pintar_linha(ws, r, ncol, cor)
                mudou = True
        d["aplicada"] = cor

    # estado das casas do OLX que estão no Orçamento
    of = ofertas.get("ofertas") or {}
    if ofertas.get("varredura_ok"):
        for sl, r in existentes.items():
            if not sl:
                continue
            o = of.get(sl)
            t = tab.setdefault(sl, {})
            nome = str(ws.cell(r, C["nome"]).value)[:40]
            if o:
                txt = f"Radar: ativo a {HOJE}"
                if t.get("preco") and o["preco"] and o["preco"] != t["preco"]:
                    t.setdefault("mudancas", []).append(f"preço no OLX {t['preco']}→{o['preco']} zł ({AGORA:%d/%m})")
                    avisos.append(f"{nome}: preço {t['preco']}→{o['preco']} zł")
                if o.get("reservado") and not t.get("reservado"):
                    avisos.append(f"{nome}: agora diz RESERVADO")
                t["preco"], t["reservado"], t["removido"] = o["preco"], o.get("reservado"), None
                if o.get("reservado"):
                    txt += " · título diz RESERVADO"
            else:
                if not t.get("removido"):
                    t["removido"] = HOJE
                    avisos.append(f"{nome}: saiu do OLX")
                txt = f"Radar: ANÚNCIO REMOVIDO do OLX (desde {t['removido']})"
            if t.get("mudancas"):
                txt += " · " + "; ".join(t["mudancas"][-2:]) + " – confirma a renda"
            atual = str(ws.cell(r, C["ver"]).value or "")
            manual = re.split(r"\s*\|\s*(?:Auto|Radar):", atual)[0]
            manual = "" if manual.startswith(("Auto:", "Radar:")) else manual.strip()
            novo = f"{manual} | {txt}" if manual else txt
            if novo != atual:
                ws.cell(r, C["ver"]).value = novo
                mudou = True
    if mudou:
        backup(caminho)
        if not guardar_wb(wb, caminho):
            return [], False, 0
        log(f"Orçamento atualizado ({novas} casas novas).")
    return avisos, True, novas


# ------------------------------------------------------------------ principal
def main():
    sys.path.insert(0, PASTA)
    radar, ofertas, origem = obter_dados()
    if not radar:
        log("Ainda não há resultados do radar (a primeira pesquisa na nuvem ainda não terminou?).")
        return
    dec = ler(F_DEC, {})
    for d in dec.values():                       # decisões da versão anterior
        if "cor" in d and "manual" not in d:
            d["manual"] = d.pop("cor")
    cache = ler(F_CACHE, {})
    try:                                          # cor automática para dados antigos sem cor
        import radar_core
        for a in radar.get("candidatos", []) + radar.get("manuais", []):
            if not a.get("cor"):
                a["cor"] = radar_core.classificar(a)
    except Exception as e:
        log(f"Classificação local falhou: {e}")
    for a in radar.get("candidatos", []) + radar.get("manuais", []):
        cache[str(a["id"])] = a
    ids = {str(a["id"]) for a in radar.get("candidatos", []) + radar.get("manuais", [])} | \
          {k for k, d in dec.items() if d.get("manual") or d.get("linha_principal")}
    cache = {k: v for k, v in cache.items() if k in ids}

    ler_decisoes(dec)
    principal = excel_principal()
    if not principal:
        log("Não encontrei o teu Orçamento (Orcamento_Alojamento...xlsx) nesta pasta.")
        return
    avisos = []
    if livre(principal):
        avisos, ok, novas = atualizar_principal(principal, dec, cache, ofertas, tab := ler(F_TAB, {}))
        gravar(F_TAB, tab)
    else:
        log("O teu Orçamento está aberto – fica para a próxima sincronização.")
    if livre(RADAR_XLSX):
        try:
            wb = escrever_radar(radar, ofertas, dec, cache, principal)
            if guardar_wb(wb, RADAR_XLSX):
                log(f"Excel do radar atualizado ({len(radar.get('candidatos', []))} casas, dados: {origem}).")
        except Exception:
            log("Excel do radar falhou:\n" + traceback.format_exc())
    else:
        log("O Excel do radar está aberto – não o reescrevo agora (as tuas cores serão lidas da próxima vez).")
    gravar(F_DEC, dec); gravar(F_CACHE, cache)
    if avisos:
        try:
            import radar_core
            radar_core.telegram("🔔 <b>Mudanças nas casas do teu Orçamento</b>\n" +
                                "\n".join("• " + radar_core.esc(x) for x in avisos))
        except Exception as e:
            log(f"Aviso Telegram falhou: {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("ERRO:\n" + traceback.format_exc())
        raise
