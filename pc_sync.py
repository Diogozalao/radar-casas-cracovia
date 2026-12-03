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
    "99FF33": "Adorei",
    "8DB4E2": "Interessante (quase verde)",
    "D9D9D9": "Não é má – manter em vista",
    "808080": "Fora dos meus critérios",
    "C00000": "Fora de questão",
}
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
    """Lê as cores e notas que puseste no Excel do radar."""
    if not os.path.exists(RADAR_XLSX):
        return
    from openpyxl import load_workbook
    try:
        wb = load_workbook(RADAR_XLSX)
    except Exception as e:
        log(f"Não consegui ler o Excel do radar: {e}")
        return
    tema = cores_tema(wb)
    for nome in ("Quartos", "Apartamentos para grupo", FOLHA_FB):
        if nome not in wb.sheetnames:
            continue
        ws = wb[nome]
        cab = {str(ws.cell(3, c).value or ""): c for c in range(1, ws.max_column + 1)}
        ci, cn = cab.get("ID"), cab.get("A tua nota")
        if not ci:
            continue
        for r in range(4, ws.max_row + 1):
            idv = ws.cell(r, ci).value
            if not idv:
                continue
            idv = str(idv)
            votos = {}
            for c in range(1, ws.max_column + 1):
                p = paleta_mais_proxima(cor_celula(ws.cell(r, c), tema))
                if p:
                    votos[p] = votos.get(p, 0) + 1
            cor = max(votos, key=votos.get) if votos else None
            d = dec.setdefault(idv, {})
            if d.get("cor") != cor:
                d["cor"], d["mudou_em"] = cor, AGORA.strftime("%Y-%m-%d %H:%M")
                log(f"Decisão {idv}: {PALETA.get(cor, 'sem cor')}")
            nota = ws.cell(r, cn).value if cn else None
            if nota or d.get("nota"):
                d["nota"] = nota


# ------------------------------------------------------------------ 3. Excel do radar
COLS = [("A tua decisão", 17), ("Pontos", 7), ("Estado", 10), ("Título do anúncio", 42), ("Rua / bairro", 22),
        ("Total €/mês", 9), ("Total zł/mês", 9), ("Como calculei o total", 20), ("Renda zł", 8), ("Caução zł", 8),
        ("A pé até à PK (min)", 9), ("A pé até ao Rynek (min)", 9), ("Elétrico mais perto (m)", 10),
        ("Supermercado mais perto", 18), ("Cama", 11), ("Quarto m²", 7), ("Cozinha", 10), ("Aquecimento", 11),
        ("Pessoas/quartos na casa", 9), ("Contrato / aceita poucos meses?", 24), ("Pontos fortes", 36),
        ("Alertas", 40), ("Particular / empresa", 10), ("Conta desde", 10), ("Publicado", 10),
        ("Visto 1.ª vez", 10), ("Anúncio", 9), ("Mapa", 8), ("A tua nota", 28), ("ID", 11)]


def linha_valores(a, estado, dec):
    cor = (dec.get(str(a["id"])) or {}).get("cor")
    contrato = []
    if a.get("curto"):
        contrato.append(f"sim: “{a['curto']}”")
    if a.get("marco"):
        contrato.append("fala em fevereiro/março")
    if a.get("longo"):
        contrato.append(f"⚠ longo: “{a['longo'][:30]}”")
    pessoas = a.get("pessoas") or a.get("quartos_casa") or (a.get("n_quartos") if a.get("categoria") == 15 else None)
    loja = f"{a.get('loja_nome') or 'loja'} – {a['loja_m']} m" if a.get("loja_m") is not None else ""
    rua = ", ".join(x for x in (a.get("rua"), a.get("distrito")) if x)
    mapa = (f"https://www.google.com/maps/dir/?api=1&origin={a['coord'][0]},{a['coord'][1]}"
            f"&destination={quote_plus(DEST_PK)}&travelmode=walking") if a.get("coord") else ""
    return [PALETA.get(cor, ""), a.get("pontos"), estado, a.get("titulo"), rua,
            round(a["total"] / 4.40) if a.get("total") else None, a.get("total"), a.get("total_base"), a.get("preco"),
            a.get("kaucja"), a.get("min_pk"), a.get("min_rynek"), a.get("tram_m"), loja, a.get("cama"),
            a.get("quarto_m2"), a.get("cozinha"), a.get("aquecimento"), pessoas, "; ".join(contrato) or "não diz",
            "; ".join(a.get("fortes") or []), "; ".join(a.get("alertas") or []),
            "empresa" if a.get("empresa") else "particular", a.get("conta_desde"), a.get("criado"),
            (a.get("primeira_vez") or "")[:10], a.get("url"), mapa, (dec.get(str(a["id"])) or {}).get("nota"),
            str(a["id"])]


def escrever_radar(radar, ofertas, dec, cache):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
    from openpyxl.utils import get_column_letter as CL

    wb = Workbook()
    A10 = Font(name="Arial", size=10)
    cand = radar.get("candidatos", [])
    ids_cand = {str(a["id"]) for a in cand}
    ativos = {v["id"] for v in (ofertas.get("ofertas") or {}).values()}
    # casas decididas que já não são candidatas
    extra = []
    for idv, d in dec.items():
        if d.get("cor") and idv not in ids_cand and idv in cache and not cache[idv].get("fonte"):
            extra.append(cache[idv])

    def estado_de(a):
        if a.get("fonte"):
            return f"enviado {(a.get('primeira_vez') or '')[8:10]}/{(a.get('primeira_vez') or '')[5:7]}"
        if str(a["id"]) not in ids_cand:
            return "removido" if a["id"] not in ativos else "fora dos critérios agora"
        try:
            novo = (AGORA - dt.datetime.fromisoformat(a["primeira_vez"])).total_seconds() < 48 * 3600 and not a.get("base")
        except Exception:
            novo = False
        return "NOVO" if novo else ("reservado" if a.get("reservado") else "ativo")

    # Folha de ajuda
    h = wb.active
    h.title = "Como usar"
    h["A1"] = "Radar de casas em Cracóvia"; h["A1"].font = Font(name="Arial", size=16, bold=True)
    h["A2"] = f"Atualizado a {AGORA:%d/%m/%Y %H:%M} (pesquisa na nuvem a {radar.get('gerado_em', '?')})."
    h["A4"] = "Pinta a linha (ou só a célula do título) com uma destas cores. Na próxima sincronização "\
              "(de 2 em 2 horas, ou já com o sincronizar_agora.bat) a casa passa para o teu Excel com a mesma cor."
    h["A4"].alignment = Alignment(wrap_text=True)
    h.merge_cells("A4:D4"); h.row_dimensions[4].height = 45
    for i, (cor, sig) in enumerate(PALETA.items(), 6):
        h.cell(i, 1, f"#{cor}").fill = PatternFill("solid", fgColor="FF" + cor)
        h.cell(i, 1).font = Font(name="Arial", bold=True, color="FFFFFF" if cor in ESCURAS else "000000")
        h.cell(i, 2, sig).font = A10
    h["A12"] = "Critérios usados"; h["A12"].font = Font(name="Arial", bold=True)
    crit = radar.get("criterios", {})
    linhas = [
        f"Máximo {crit.get('max_eur', 350)} €/mês com despesas; ideal {crit.get('ideal_eur', [275, 325])[0]}–{crit.get('ideal_eur', [275, 325])[1]} €.",
        f"Ideal: até {crit.get('min_a_pe_ideal', 25)} min a pé da PK e do Rynek; até {crit.get('min_a_pe_aceitavel', 35)} min ou com elétrico perto também entra.",
        "Valoriza: elétrico perto, supermercado a menos de 500 m, cama larga, quarto ≥ 12 m², cozinha equipada, "
        "aquecimento central/prédio isolado, quarto com chave, máquina de lavar, internet, aceitar poucos meses.",
        "Penaliza/alerta: sofá-cama, cama estreita, quarto < 9 m², cozinha fraca, aquecimento elétrico/a gás pago à parte, "
        "quarto de passagem (excluído), mais de 5 pessoas, contrato de 12 meses, proibição de festas, taxa de agência.",
        "Fachadas (⚠): fotos iguais às de outra conta, mesmo texto noutra conta, conta com menos de 90 dias, poucas fotos, "
        "pedidos de pagamento/contacto fora do OLX.",
        "Estado NOVO = apareceu nas últimas 48 h. 'fora dos critérios agora' = mudou o preço/texto. 'removido' = saiu do OLX.",
        "Os totais com 'despesas estimadas' precisam de confirmação. A pé = caminho real a pé (OpenStreetMap).",
    ]
    for i, t in enumerate(linhas, 13):
        c = h.cell(i, 1, "• " + t); c.font = A10; c.alignment = Alignment(wrap_text=True, vertical="top")
        h.merge_cells(start_row=i, start_column=1, end_row=i, end_column=4); h.row_dimensions[i].height = 42
    h.column_dimensions["A"].width = 30; h.column_dimensions["B"].width = 40
    h.column_dimensions["C"].width = 30; h.column_dimensions["D"].width = 30

    fino = Side(style="thin", color="BFBFBF")

    def folha(nome, lista, titulo):
        ws = wb.create_sheet(nome)
        ws["A1"] = titulo; ws["A1"].font = Font(name="Arial", size=13, bold=True)
        ws["A2"] = "Ordenado por pontos. Pinta as linhas com as tuas cores (ver 'Como usar'). " \
                   "As colunas 'A tua decisão' e 'A tua nota' são tuas."
        ws["A2"].font = Font(name="Arial", size=9, italic=True)
        for j, (n, w) in enumerate(COLS, 1):
            c = ws.cell(3, j, n)
            c.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3864")
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
            ws.column_dimensions[CL(j)].width = w
        ws.row_dimensions[3].height = 42
        ordem = {"NOVO": 0, "ativo": 1, "reservado": 2, "fora dos critérios agora": 3, "removido": 4}
        lista = sorted(lista, key=lambda a: (ordem.get(estado_de(a), 5) >= 3, -(a.get("pontos") or 0)))
        for i, a in enumerate(lista, 4):
            vals = linha_valores(a, estado_de(a), dec)
            cor = (dec.get(str(a["id"])) or {}).get("cor")
            for j, v in enumerate(vals, 1):
                c = ws.cell(i, j, v)
                c.font = Font(name="Arial", size=10, color="FFFFFF" if cor in ESCURAS else "000000",
                              bold=(j == 4))
                c.alignment = Alignment(wrap_text=j in (4, 5, 8, 14, 20, 21, 22, 29), vertical="top")
                c.border = Border(bottom=fino)
                if cor:
                    c.fill = PatternFill("solid", fgColor="FF" + cor)
            for j, txt in ((27, "Abrir"), (28, "Mapa")):
                c = ws.cell(i, j)
                if c.value:
                    c.hyperlink = c.value
                    c.value = txt
                    c.font = Font(name="Arial", size=10, underline="single",
                                  color="FFFFFF" if cor in ESCURAS else "0563C1")
            if any("⚠" in x for x in (a.get("alertas") or [])):
                ws.cell(i, 22).font = Font(name="Arial", size=10, bold=True,
                                           color="FFFFFF" if cor in ESCURAS else "C00000")
            ws.row_dimensions[i].height = 48
        fim = max(4, 3 + len(lista))
        ws.freeze_panes = "E4"
        ws.auto_filter.ref = f"A3:{CL(len(COLS))}{fim}"
        return ws

    quartos = [a for a in cand if a.get("categoria") != 15] + [a for a in extra if a.get("categoria") != 15]
    grupo = [a for a in cand if a.get("categoria") == 15] + [a for a in extra if a.get("categoria") == 15]
    folha("Quartos", quartos, f"Quartos em Cracóvia dentro dos teus critérios ({len(quartos)})")
    folha("Apartamentos para grupo", grupo,
          f"Apartamentos inteiros (3+ quartos) para dividir com amigos – preço por pessoa ({len(grupo)})")
    fb = radar.get("manuais", [])
    folha(FOLHA_FB, fb, f"Posts do Facebook (e outros) que mandaste ao bot do Telegram ({len(fb)}) – "
                        "copia o texto do post + link e envia ao bot; a análise chega em até 2 h")
    ps = wb.create_sheet("Residências – promoções")
    ps["A1"] = "Promoções e ofertas de grupo encontradas nos sites das residências"
    ps["A1"].font = Font(name="Arial", size=13, bold=True)
    for j, n in enumerate(("Residência", "O que diz o site", "Visto a", "Site"), 1):
        c = ps.cell(3, j, n); c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1F3864")
    for i, p in enumerate(radar.get("promocoes", []), 4):
        for j, v in enumerate((p["residencia"], p["texto"], p["visto"][:10], p["url"]), 1):
            c = ps.cell(i, j, v); c.font = A10; c.alignment = Alignment(wrap_text=True, vertical="top")
        ps.cell(i, 4).hyperlink = p["url"]
    for col, w in zip("ABCD", (16, 90, 11, 30)):
        ps.column_dimensions[col].width = w
    wb.active = 1
    return wb


# ------------------------------------------------------------------ 4. Excel principal
def mapa_colunas(ws):
    cab = {}
    for c in range(1, ws.max_column + 1):
        v = ws.cell(5, c).value
        if isinstance(v, str):
            cab[v.strip().lower()] = c

    def col(prefixo, padrao):
        return next((c for k, c in cab.items() if k.startswith(prefixo.lower())), padrao)
    return {"nome": col("Nome", 2), "tipo": col("Tipo", 3), "morada": col("Morada", 4), "dist": col("Distância", 5),
            "tempo": col("Tempo", 6), "desc": col("Descrição", 7), "link": col("Anúncio", 8), "maps": col("Ver trajeto", 9),
            "ver": col("Verificado", 10), "passe": col("Precisa de passe", 17), "desp": col("Despesas", 18),
            "contr": col("Contrato", 19), "meses": col("Meses", 20), "imin": col("Preço mín. (zł)", 38),
            "imax": col("Preço máx. (zł)", 39), "ienc": col("Encargos fixos (zł", 40), "icau": col("Caução (zł)", 41),
            "itax": col("Taxa inicial (zł)", 42)}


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
            dst.value = re.sub(rf"(?<![A-Za-z0-9_])([A-Z]{{1,3}}){ult}(?!\d)", lambda m: f"{m.group(1)}{novo}", v)
        elif c == 1 and isinstance(v, (int, float)):
            dst.value = v + 1
    ws.row_dimensions[novo].height = ws.row_dimensions[ult].height
    # alargar formatação condicional, validações e filtro
    from openpyxl.formatting.formatting import ConditionalFormattingList
    antigo = ws.conditional_formatting
    ws.conditional_formatting = ConditionalFormattingList()
    for cf in antigo:
        rng = " ".join(re.sub(rf"{ult}$", str(novo), p) for p in str(cf.sqref).split())
        for regra in cf.rules:
            ws.conditional_formatting.add(rng, regra)
    for dv in ws.data_validations.dataValidation:
        dv.sqref = type(dv.sqref)(" ".join(re.sub(rf"{ult}$", str(novo), p) for p in str(dv.sqref).split()))
    if ws.auto_filter.ref:
        ws.auto_filter.ref = re.sub(rf"{ult}$", str(novo), ws.auto_filter.ref)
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
    from openpyxl.styles import Font, PatternFill
    wb = load_workbook(caminho)
    ws = wb["Alojamentos"] if "Alojamentos" in wb.sheetnames else wb.worksheets[0]
    C = mapa_colunas(ws)
    ncol = ws.max_column
    mudou = False
    avisos = []

    # migrar a folha antiga "Radar OLX" (versão anterior do radar)
    if "Radar OLX" in wb.sheetnames:
        old = wb["Radar OLX"]
        hdr = [c.value for c in old[3]]
        if "ID" in hdr and "A tua nota" in hdr:
            for r in range(4, old.max_row + 1):
                i, n = old.cell(r, hdr.index("ID") + 1).value, old.cell(r, hdr.index("A tua nota") + 1).value
                if i and n:
                    dec.setdefault(str(i), {}).setdefault("nota", n)
        del wb["Radar OLX"]
        mudou = True

    existentes = linhas_olx(ws)
    # a) casas que pintaste no radar
    for idv, d in dec.items():
        cor = d.get("cor")
        if not cor or d.get("aplicada") == cor:
            continue
        a = cache.get(idv)
        if not a:
            continue
        sl = slug(a.get("url"))
        r = existentes.get(sl) if sl else d.get("linha_principal")
        if r is not None and not sl and str(ws.cell(r, C["nome"]).value or "").startswith("(adiciona"):
            r = None
        if r is None:
            r = nova_linha(ws, C)
            nome = (a.get("rua") or a.get("distrito") or ("Facebook" if a.get("fonte") else "OLX")) + " – " + a["titulo"][:55]
            vals = {"nome": nome, "tipo": "Apartamento inteiro (grupo)" if a.get("categoria") == 15 else
                    ("Cama em quarto duplo" if a.get("tipo_quarto") == "two" else "Quarto em apartamento"),
                    "morada": ", ".join(x for x in (a.get("rua"), a.get("distrito")) if x),
                    "dist": round((a.get("m_pk") or 0) / 1000, 1) or None,
                    "tempo": (f"~{a['min_pk']} min a pé (Rynek {a['min_rynek']} min)" if a.get("min_pk") is not None else ""),
                    "desc": resumo_pt(a), "ver": (f"{a['fonte']} a {HOJE}" if a.get("fonte") else f"Radar: ativo a {HOJE}"),
                    "passe": "Não" if (a.get("min_pk") or 99) <= 20 else "Sim", "desp": 0,
                    "contr": (f"Aceita: “{a['curto']}”" if a.get("curto") else "") +
                             (f" ⚠ {a['longo']}" if a.get("longo") else "") or "Não indica – pedir 1/03 a 30/06",
                    "meses": 12 if a.get("longo") and "12" in a["longo"] else None}
            if a.get("categoria") == 15:
                vals.update(imin=a["total"], ienc=0)
            else:
                media = a["total"] - a["preco"] if a.get("total") and a.get("preco") else 0
                vals.update(imin=a.get("preco"), ienc=max(0, media))
            vals.update(imax=None, itax=0)
            if a.get("kaucja"):
                vals["icau"] = a["kaucja"]
            for k, v in vals.items():
                ws.cell(r, C[k]).value = v
            if a.get("url"):
                lk = ws.cell(r, C["link"]); lk.value = "Abrir anúncio"; lk.hyperlink = a["url"]
                lk.font = Font(name="Arial", color="0563C1", underline="single")
            if a.get("coord"):
                mp = ws.cell(r, C["maps"]); mp.value = "Ver trajeto"
                mp.hyperlink = (f"https://www.google.com/maps/dir/?api=1&origin={a['coord'][0]},{a['coord'][1]}"
                                f"&destination={quote_plus(DEST_PK)}&travelmode=transit")
                mp.font = Font(name="Arial", color="0563C1", underline="single")
            if sl:
                existentes[sl] = r
            d["linha_principal"] = r
            log(f"Nova casa no teu Excel (linha {r}): {nome[:50]}")
        for c in range(1, ncol + 1):
            ws.cell(r, c).fill = PatternFill("solid", fgColor="FF" + cor)
        d["aplicada"] = cor
        mudou = True

    # b) estado das casas do OLX que estão na tabela
    of = ofertas.get("ofertas") or {}
    if ofertas.get("varredura_ok"):
        for sl, r in existentes.items():
            if not sl:
                continue
            o = of.get(sl)
            t = tab.setdefault(sl, {})
            if o:
                txt = f"Radar: ativo a {HOJE}"
                if t.get("preco") and o["preco"] and o["preco"] != t["preco"]:
                    t.setdefault("mudancas", []).append(f"preço no OLX {t['preco']}→{o['preco']} zł ({AGORA:%d/%m})")
                    avisos.append(f"{str(ws.cell(r, C['nome']).value)[:40]}: preço {t['preco']}→{o['preco']} zł")
                if o.get("reservado") and not t.get("reservado"):
                    avisos.append(f"{str(ws.cell(r, C['nome']).value)[:40]}: agora diz RESERVADO")
                t["preco"], t["reservado"], t["removido"] = o["preco"], o.get("reservado"), None
                if o.get("reservado"):
                    txt += " · título diz RESERVADO"
            else:
                if not t.get("removido"):
                    t["removido"] = HOJE
                    avisos.append(f"{str(ws.cell(r, C['nome']).value)[:40]}: saiu do OLX")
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
        if guardar_wb(wb, caminho):
            log("Excel principal atualizado.")
        else:
            return [], False
    return avisos, True


# ------------------------------------------------------------------ principal
def main():
    sys.path.insert(0, PASTA)
    radar, ofertas, origem = obter_dados()
    if not radar:
        log("Ainda não há resultados do radar (a primeira pesquisa na nuvem ainda não terminou?).")
        return
    dec = ler(F_DEC, {})
    cache = ler(F_CACHE, {})
    tab = ler(F_TAB, {})
    for a in radar.get("candidatos", []) + radar.get("manuais", []):
        cache[str(a["id"])] = a
    # a cache só guarda o que é preciso: candidatos atuais + casas com decisão
    ids = {str(a["id"]) for a in radar.get("candidatos", []) + radar.get("manuais", [])} | \
          {k for k, d in dec.items() if d.get("cor")}
    cache = {k: v for k, v in cache.items() if k in ids}

    ler_decisoes(dec)
    if livre(RADAR_XLSX):
        wb = escrever_radar(radar, ofertas, dec, cache)
        if guardar_wb(wb, RADAR_XLSX):
            log(f"Excel do radar atualizado ({len(radar.get('candidatos', []))} candidatos, dados: {origem}).")
    else:
        log("O Excel do radar está aberto – não o reescrevo agora (as tuas cores serão lidas da próxima vez).")

    principal = excel_principal()
    avisos = []
    if principal and livre(principal):
        avisos, ok = atualizar_principal(principal, dec, cache, ofertas, tab)
    elif principal:
        log("O teu Excel principal está aberto – fica para a próxima sincronização.")
    else:
        log("Não encontrei o teu Excel principal (Orcamento_Alojamento...xlsx) nesta pasta.")
    gravar(F_DEC, dec); gravar(F_CACHE, cache); gravar(F_TAB, tab)
    if avisos:
        try:
            import radar_core
            radar_core.telegram("🔔 <b>Mudanças nas casas da tua tabela</b>\n" + "\n".join("• " + radar_core.esc(x) for x in avisos))
        except Exception as e:
            log(f"Aviso Telegram falhou: {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("ERRO:\n" + traceback.format_exc())
        raise
