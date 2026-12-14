# -*- coding: utf-8 -*-
"""
Radar de casas – sincronização no PC (corre de 2 em 2 horas e ao iniciar sessão)

  1. Vai buscar os resultados mais recentes da nuvem (git pull).
     Se a nuvem estiver parada/bloqueada há mais de 6 h, faz ela própria a pesquisa (modo de reserva).
  2. Lê as cores que pintaste no "Radar_Casas_Cracovia.xlsx".
  3. Reescreve esse Excel, bem organizado, mantendo as tuas cores e notas.
  4. Passa para o teu Excel principal (folha Alojamentos) todas as casas que pintaste
     com uma das tuas cores – com a mesma cor – e atualiza o estado das casas do OLX
     que já lá estão (ativo / preço mudou). As que saem do OLX (ou deixam de ser verdes/azuis,
     se foi o radar a pô-las) saem da tabela e ficam na folha "Casas que saíram".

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


def _agora_lisboa():
    """Hora de Lisboa sem fuso: é a hora em que a nuvem escreve as datas (execucao.json, primeira_vez).
    Usar a hora do PC dava 1 h de erro quando o PC está noutro fuso (ex.: em Cracóvia)."""
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("Europe/Lisbon")).replace(tzinfo=None)
    except Exception:
        return dt.datetime.now()


AGORA_LX = _agora_lisboa()
HOJE = AGORA.strftime("%d/%m %H:%M")
PK = (50.07143, 19.94328)
DEST_PK = "Politechnika Krakowska, Warszawska 24, Kraków"


def log(msg):
    linha = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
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


def backup(caminho, antes_de_tirar=False):
    os.makedirs(BACKUPS, exist_ok=True)
    d = os.path.join(BACKUPS, (f"{AGORA:%Y-%m-%d_%Hh%M}_antes_de_tirar_" if antes_de_tirar else f"{AGORA:%Y-%m-%d}_")
                     + os.path.basename(caminho))
    if not os.path.exists(d):
        shutil.copy2(caminho, d)
    for f in sorted(glob.glob(os.path.join(BACKUPS, "*.xlsx")))[:-15]:
        os.remove(f)


def slug(url):
    m = re.search(r"-ID([0-9A-Za-z]+)\.html", url or "")
    return m.group(1) if m else None


# ------------------------------------------------------------------ 1. dados da nuvem
def copiar_memoria_da_nuvem():
    """Antes da pesquisa de reserva no PC: se a memória da nuvem (dados/) é mais recente do que a do PC (local/),
    copia-a. Antes só se copiava da primeira vez: numa segunda falha da nuvem o PC usava uma memória velha e
    voltava a avisar no grupo casas que a nuvem já tinha avisado."""
    nuvem, pc = os.path.join(PASTA, "dados", "estado.json"), os.path.join(LOCAL, "estado.json")
    if not os.path.exists(nuvem):
        return False
    q_nuvem = ler(nuvem, {}).get("ultima_execucao") or ""
    q_pc = ler(pc, {}).get("ultima_execucao") or "" if os.path.exists(pc) else ""
    if os.path.exists(pc) and q_pc >= q_nuvem:
        return False
    for f in ("estado.json", "geocodificacao.json", "osm.json", "dominios.json"):
        if os.path.exists(os.path.join(PASTA, "dados", f)):
            shutil.copy2(os.path.join(PASTA, "dados", f), os.path.join(LOCAL, f))
    log(f"Memória da nuvem ({q_nuvem}) copiada para o PC antes da pesquisa de reserva.")
    return True


def pesquisar_no_pc(nuvem_ok, idade_h, pediu_agora, ultimo_pedido, quando_nuvem, agora):
    """A pesquisa de reserva no PC só corre se a nuvem não responder. Antes, com a nuvem parada há mais de 6 h,
    o PC pedia uma pesquisa ao GitHub E pesquisava ao mesmo tempo: as duas avisavam as mesmas casas no grupo.
    Agora, se acabou de pedir (ou pediu há menos de 1,5 h e a nuvem ainda não respondeu), espera pela nuvem."""
    if not nuvem_ok:                     # a nuvem correu mas falhou (ex.: OLX bloqueado): o PC pesquisa
        return True
    if idade_h <= 6:
        return False
    a_espera = pediu_agora or (ultimo_pedido > quando_nuvem and (agora - ultimo_pedido).total_seconds() < 1.5 * 3600)
    return not a_espera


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
        idade_h = (AGORA_LX - dt.datetime.fromisoformat(nuvem["quando"])).total_seconds() / 3600
    except Exception:
        idade_h = 999
    marca = os.path.join(LOCAL, "ultimo_empurrao.txt")
    try:
        ultimo = dt.datetime.fromisoformat(open(marca).read().strip())
    except Exception:
        ultimo = dt.datetime(2000, 1, 1)
    pediu_agora = False
    if idade_h > 2.4:                              # o GitHub às vezes salta pesquisas agendadas: o PC dá um empurrão
        if (AGORA_LX - ultimo).total_seconds() > 2 * 3600:
            try:
                r = subprocess.run(["gh", "workflow", "run", "radar.yml"], cwd=PASTA, capture_output=True, text=True,
                                   timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                pediu_agora = r.returncode == 0
                if pediu_agora:
                    open(marca, "w").write(AGORA_LX.isoformat(timespec="minutes"))
                log(f"A nuvem não pesquisa há {idade_h:.1f} h – pedi uma pesquisa nova ao GitHub"
                    + ("." if pediu_agora else f" (falhou: {(r.stderr or '')[-150:]})"))
            except Exception as e:
                log(f"Não consegui pedir pesquisa ao GitHub: {e}")
    try:
        quando_nuvem = dt.datetime.fromisoformat(nuvem["quando"])
    except Exception:
        quando_nuvem = dt.datetime(2000, 1, 1)
    pasta = "dados"
    if pesquisar_no_pc(nuvem.get("ok"), idade_h, pediu_agora, ultimo, quando_nuvem, AGORA_LX):
        local = ler(os.path.join(LOCAL, "execucao.json"), {})
        try:
            idade_local = (AGORA_LX - dt.datetime.fromisoformat(local["quando"])).total_seconds() / 3600
        except Exception:
            idade_local = 999
        if idade_local > 1.9:
            log(f"A nuvem não está a funcionar (última execução há {idade_h:.0f} h, ok={nuvem.get('ok')}). "
                "Vou pesquisar a partir do PC.")
            copiar_memoria_da_nuvem()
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
            "maps": col("Ver trajeto", 9), "quartos": col("Quartos (", None), "disp": col("Quartos disp", None), "ver": col("Verificado", 10), "passe": col("Precisa de passe", 17),
            "desp": col("Despesas", 18), "contr": col("Contrato", 19), "meses": col("Meses", 20),
            "imin": col("Preço mín. (zł)", 38), "imax": col("Preço máx. (zł)", 39), "ienc": col("Encargos fixos (zł", 40),
            "icau": col("Caução (zł)", 41), "itax": col("Taxa inicial (zł)", 42)}


def _desloca_col(letras, idx):
    from openpyxl.utils import column_index_from_string as CI, get_column_letter as CL
    n = CI(letras)
    return CL(n + 1) if n >= idx else letras


def desloca_formula(f, idx):
    """Ajusta as referências de uma fórmula depois de inserir uma coluna na posição idx (fora das "aspas")."""
    partes = f.split('"')
    for i in range(0, len(partes), 2):
        partes[i] = re.sub(r"(?<![A-Za-z0-9_!.])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(])",
                           lambda m: m.group(1) + _desloca_col(m.group(2), idx) + m.group(3) + m.group(4), partes[i])
        partes[i] = re.sub(r"(?<![A-Za-z0-9_!.])(\$?)([A-Z]{1,3}):(\$?)([A-Z]{1,3})(?![A-Za-z0-9_(])",
                           lambda m: m.group(1) + _desloca_col(m.group(2), idx) + ":" + m.group(3) +
                           _desloca_col(m.group(4), idx), partes[i])
    return '"'.join(partes)


def desloca_intervalo(ref, idx):
    return " ".join(re.sub(r"([A-Z]{1,3})(\d+)", lambda m: _desloca_col(m.group(1), idx) + m.group(2), parte)
                    for parte in str(ref).split())


def inserir_coluna(ws, idx, titulo, largura=18):
    """Insere uma coluna na posição idx mantendo fórmulas, cores, links, filtros, formatação condicional e larguras."""
    import copy
    from openpyxl.formatting.formatting import ConditionalFormattingList
    from openpyxl.utils import get_column_letter as CL
    merges = [str(m) for m in ws.merged_cells.ranges]
    for m in merges:
        ws.unmerge_cells(m)
    links = {(c.row, c.column): c.hyperlink.target for row in ws.iter_rows() for c in row
             if c.hyperlink and c.hyperlink.target}
    larguras = {k: v.width for k, v in ws.column_dimensions.items()}
    cfs = [(str(cf.sqref), list(cf.rules)) for cf in ws.conditional_formatting]
    ws.insert_cols(idx)
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.startswith("="):
                c.value = desloca_formula(c.value, idx)
    for c in [c for row in ws.iter_rows() for c in row if c.hyperlink]:
        c.hyperlink = None
    for (r, col), alvo in links.items():
        ws.cell(r, col + 1 if col >= idx else col).hyperlink = alvo
    for m in merges:
        ws.merge_cells(desloca_intervalo(m, idx))
    ws.conditional_formatting = ConditionalFormattingList()
    for ref, regras in cfs:
        for regra in regras:
            if getattr(regra, "formula", None):
                regra.formula = [desloca_formula("=" + f, idx)[1:] for f in regra.formula]
            ws.conditional_formatting.add(desloca_intervalo(ref, idx), regra)
    for dv in ws.data_validations.dataValidation:
        dv.sqref = type(dv.sqref)(desloca_intervalo(dv.sqref, idx))
    if ws.auto_filter.ref:
        ws.auto_filter.ref = desloca_intervalo(ws.auto_filter.ref, idx)
    from openpyxl.utils import column_index_from_string as CI
    for k in list(ws.column_dimensions.keys()):
        del ws.column_dimensions[k]
    for k, w in larguras.items():
        try:
            ws.column_dimensions[_desloca_col(k, idx)].width = w
        except Exception:
            pass
    ws.column_dimensions[CL(idx)].width = largura
    # cabeçalho e estilos copiados da coluna da esquerda
    for r in range(1, ws.max_row + 1):
        a, b = ws.cell(r, idx + 1), ws.cell(r, idx)
        if a.has_style:
            b._style = copy.copy(a._style)
    ws.cell(5, idx).value = titulo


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
        novo = (AGORA_LX - dt.datetime.fromisoformat(a["primeira_vez"])).total_seconds() < 48 * 3600 and not a.get("base")
    except Exception:
        novo = False
    return "NOVO" if novo else ("reservado" if a.get("reservado") else "ativo")


def valores_casa(a, estado=None, cor=None):
    """Valores das colunas de entrada do Orçamento para uma casa do radar."""
    media = (a["total"] - a["preco"]) if a.get("total") and a.get("preco") and a.get("categoria") != 15 else 0
    site = a.get("plataforma") or ("Facebook" if a.get("fonte") else "OLX")
    v = {"nome": (f"[{site}] " if site not in ("OLX", "Facebook") else "") +
                 (a.get("rua") or a.get("distrito") or site) + " – " + a["titulo"][:55],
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
         "imax": None, "itax": 0, "quartos": a.get("quartos_txt"), "disp": a.get("disponiveis")}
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
        try:
            import radar_core as _rc
            p, lk_maps = _rc.precisao(a) if not a.get("precisao") else a["precisao"], _rc.link_maps(a)
        except Exception:
            p, lk_maps = None, None
        mp = ws.cell(r, C["maps"])
        mp.value = {"exata": "Ver trajeto", "rua": "Só a rua (sem nº)", "zona": "Zona aprox."}.get(p, "Ver trajeto")
        mp.hyperlink = lk_maps or (f"https://www.google.com/maps/dir/?api=1&origin={a['coord'][0]},{a['coord'][1]}"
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
    marcar_disp(ws, r)


def marcar_disp(ws, r):
    """Caixa 'Quartos disponíveis' a verde #00B050 quando dá para 2 ou mais pessoas."""
    from openpyxl.styles import PatternFill, Font, Alignment
    c = next((c for c in range(1, ws.max_column + 1)
              if str(ws.cell(5, c).value or "").lower().startswith("quartos disp")), None)
    if not c:
        return
    cell = ws.cell(r, c)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    try:
        n = int(cell.value)
    except (TypeError, ValueError):
        return
    if n >= 2:
        cell.fill = PatternFill("solid", fgColor="FF" + VERDE_DISP)
        cell.font = Font(name="Arial", bold=True, color="FFFFFF")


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
    pesquisa_ok = bool(ofertas.get("varredura_ok") and ativos)
    for idv, d in dec.items():           # casas com decisão tua que já não são candidatas (mas ainda existem)
        if d.get("manual") and idv not in vistos and idv in cache:
            if pesquisa_ok and str(idv) not in {str(x) for x in ativos}:
                continue                 # o anúncio saiu do OLX: sai também do Excel do radar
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
            if C.get(k) is None:
                continue
            ws.cell(r, C[k]).value = v
        escrever_links(ws, r, C, a)
        marcar_disp(ws, r)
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
    h["A10"] = "O que sai, sai mesmo: quando um anúncio desaparece do OLX (2 pesquisas seguidas) ou uma casa que o " \
               "radar pôs no Orçamento deixa de ser verde/azul, sai das duas tabelas e fica guardada na folha " \
               "'Casas que saíram' do Orçamento. As casas que meteste tu só saem se o anúncio desaparecer do OLX; " \
               "as das residências e do Facebook não são mexidas."
    h["A10"].alignment = Alignment(wrap_text=True); h.merge_cells("A10:B10"); h.row_dimensions[10].height = 48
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


FOLHA_SAIRAM = "Casas que saíram"
COL_QUARTOS = "Quartos (oferecidos de total)"
COL_DISP = "Quartos disponíveis"
VERDE_DISP = "00B050"
VAZIAS_MIN = 5            # linhas "(adiciona aqui uma casa)" que ficam sempre no fim da tabela


def ler_cor_linha(ws, r, tema):
    votos = {}
    for c in (2, 3, 4, 7):
        p = paleta_mais_proxima(cor_celula(ws.cell(r, c), tema))
        if p:
            votos[p] = votos.get(p, 0) + 1
    return max(votos, key=votos.get) if votos else None


def e_vazia(ws, r, C):
    v = ws.cell(r, C["nome"]).value
    return (v is None or str(v).startswith("(adiciona")) and ws.cell(r, C["imin"]).value in (None, "")


def link_da_linha(ws, r):
    for c in range(1, 13):
        h = ws.cell(r, c).hyperlink
        if h and h.target:
            return h.target
    return None


def molde_vazio(ws, C, ncol):
    """Estilos e fórmulas de uma linha '(adiciona aqui uma casa)': do próprio Orçamento ou de uma cópia de segurança."""
    import copy
    from openpyxl import load_workbook
    from openpyxl.styles import PatternFill

    def tirar(w, r):
        cols = []
        for c in range(1, ncol + 1):
            cell = w.cell(r, c)
            v = cell.value
            cols.append({"font": copy.copy(cell.font), "fill": copy.copy(cell.fill), "border": copy.copy(cell.border),
                         "alignment": copy.copy(cell.alignment), "number_format": cell.number_format,
                         "protection": copy.copy(cell.protection),
                         "formula": v if isinstance(v, str) and v.startswith("=") else None})
        return {"linha": r, "cols": cols, "altura": w.row_dimensions[r].height}

    for r in range(6, ws.max_row + 1):
        if str(ws.cell(r, C["nome"]).value or "").startswith("(adiciona"):
            return tirar(ws, r)
    for f in sorted(glob.glob(os.path.join(BACKUPS, "*Orcamento*.xlsx")), reverse=True):
        try:
            w2 = load_workbook(f)
            w2 = w2["Alojamentos"] if "Alojamentos" in w2.sheetnames else w2.worksheets[0]
            C2 = mapa_colunas(w2)
            if C.get("quartos") and not C2.get("quartos"):
                inserir_coluna(w2, C2["ver"], COL_QUARTOS)
                C2 = mapa_colunas(w2)
            if C.get("disp") and not C2.get("disp"):
                inserir_coluna(w2, C2["ver"], COL_DISP, largura=12)
            if w2.max_column < ncol:
                continue
            for r in range(6, w2.max_row + 1):
                if str(w2.cell(r, C["nome"]).value or "").startswith("(adiciona"):
                    return tirar(w2, r)
        except Exception:
            continue
    m = tirar(ws, ws.max_row)                          # último recurso: a última linha, sem cor
    for col in m["cols"]:
        col["fill"] = PatternFill(fill_type=None)
    return m


def escrever_vazia(ws, r, C, molde):
    import copy
    for c, col in enumerate(molde["cols"], 1):
        cell = ws.cell(r, c)
        cell.font, cell.fill, cell.border = copy.copy(col["font"]), copy.copy(col["fill"]), copy.copy(col["border"])
        cell.alignment, cell.protection = copy.copy(col["alignment"]), copy.copy(col["protection"])
        cell.number_format = col["number_format"]
        cell.value = renumerar(col["formula"], molde["linha"], r) if col["formula"] else None
        cell.hyperlink = None
    ws.cell(r, 1).value = r - 5
    ws.cell(r, C["nome"]).value = "(adiciona aqui uma casa)"
    ws.row_dimensions[r].height = molde["altura"]


def fechar_tabela(ws, fim):
    alargar_intervalos(ws, fim)
    if ws.auto_filter.ref:
        ws.auto_filter.ref = re.sub(r"\d+$", str(fim), ws.auto_filter.ref)


def compactar(ws, C, ncol, remover, molde):
    """Tira as linhas 'remover', sobe as de baixo (fórmulas, cores, links) e deixa linhas vazias no fim.
    Devolve {linha_antiga: linha_nova} das casas que ficam."""
    import copy
    ultima = ws.max_row
    dados = [r for r in range(6, ultima + 1) if r not in remover and not e_vazia(ws, r, C)]
    n_vazias = sum(1 for r in range(6, ultima + 1) if r not in remover and e_vazia(ws, r, C))
    mapa = {}
    for dst, src in enumerate(dados, 6):
        mapa[src] = dst
        if src == dst:
            continue
        for c in range(1, ncol + 1):
            a, b = ws.cell(src, c), ws.cell(dst, c)
            v = a.value
            b.value = renumerar(v, src, dst) if isinstance(v, str) and v.startswith("=") else v
            b._style = copy.copy(a._style)
            b.hyperlink = a.hyperlink.target if (a.hyperlink and a.hyperlink.target) else None
        if isinstance(ws.cell(dst, 1).value, (int, float)):
            ws.cell(dst, 1).value = dst - 5
        ws.row_dimensions[dst].height = ws.row_dimensions[src].height
    fim_dados = 5 + len(dados)
    fim = fim_dados + max(VAZIAS_MIN, n_vazias)
    for r in range(fim_dados + 1, fim + 1):
        escrever_vazia(ws, r, C, molde)
    for r in range(fim + 1, ultima + 1):              # linhas que sobram: apagadas de vez
        for c in range(1, ws.max_column + 1):
            ws._cells.pop((r, c), None)
        if r in ws.row_dimensions:
            del ws.row_dimensions[r]
    fechar_tabela(ws, max(fim, 6))
    return mapa


def garantir_vazias(ws, C, molde):
    """Depois de o radar acrescentar casas, volta a deixar linhas vazias no fim para as tuas."""
    ultima = ws.max_row
    vazias = 0
    for r in range(ultima, 5, -1):
        if not e_vazia(ws, r, C):
            break
        vazias += 1
    if vazias >= VAZIAS_MIN:
        return False
    for r in range(ultima + 1, ultima + 1 + VAZIAS_MIN - vazias):
        escrever_vazia(ws, r, C, molde)
    fechar_tabela(ws, ws.max_row)
    return True


def arquivar(wb, ws, C, saidas, tema):
    """Copia as casas que saem para a folha 'Casas que saíram' (histórico)."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as CL
    if FOLHA_SAIRAM in wb.sheetnames:
        aq = wb[FOLHA_SAIRAM]
    else:
        aq = wb.create_sheet(FOLHA_SAIRAM)
        aq["A1"] = "Casas que saíram do teu Orçamento"
        aq["A1"].font = Font(name="Arial", size=13, bold=True)
        aq["A2"] = ("Saem sozinhas quando o anúncio desaparece do OLX (2 pesquisas seguidas) ou quando uma casa que o "
                    "radar pôs deixa de ser verde/azul. Ficam aqui só como histórico: se voltarem a ser verdes/azuis, "
                    "o radar volta a pô-las no Orçamento.")
        aq["A2"].alignment = Alignment(wrap_text=True, vertical="top")
        aq.merge_cells("A2:K2")
        aq.row_dimensions[2].height = 30
        cab = (("Saiu em", 11), ("Motivo", 42), ("Nome", 44), ("Tipo", 18), ("Morada", 24), ("Preço mín. (zł)", 10),
               ("Preço máx. (zł)", 10), ("Encargos (zł)", 10), ("Cor que tinha", 24), ("Verificado / notas", 55),
               ("Anúncio", 10))
        for j, (n, w) in enumerate(cab, 1):
            c = aq.cell(4, j, n)
            c.font = Font(name="Arial", bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F3864")
            c.alignment = Alignment(wrap_text=True, vertical="center")
            aq.column_dimensions[CL(j)].width = w
        aq.freeze_panes = "A5"

    def val(c):
        v = ws.cell(r, c).value
        return None if isinstance(v, str) and v.startswith("=") else v
    for r, motivo in saidas:
        i = max(aq.max_row + 1, 5)
        cor = ler_cor_linha(ws, r, tema)
        link = link_da_linha(ws, r)
        vals = (AGORA.strftime("%d/%m/%Y"), motivo, val(C["nome"]), val(C["tipo"]), val(C["morada"]), val(C["imin"]),
                val(C["imax"]), val(C["ienc"]), PALETA.get(cor, "sem cor") if cor else "sem cor", val(C["ver"]),
                "Abrir" if link else None)
        for j, v in enumerate(vals, 1):
            c = aq.cell(i, j, v)
            c.font = Font(name="Arial", size=10)
            c.alignment = Alignment(wrap_text=True, vertical="top")
        if link:
            aq.cell(i, 11).hyperlink = link
            aq.cell(i, 11).font = Font(name="Arial", size=10, color="0563C1", underline="single")
        if cor:
            aq.cell(i, 3).fill = PatternFill("solid", fgColor="FF" + cor)
            if cor in ESCURAS:
                aq.cell(i, 3).font = Font(name="Arial", size=10, color="FFFFFF")


def completa(ofertas, cat):
    comp = ofertas.get("completas")
    if comp:
        return bool(comp.get(str(cat)))
    return str(cat) == "11"            # dados antigos: só os quartos eram lidos até ao fim


def atualizar_principal(caminho, dec, cache, ofertas, tab, ids_cand=frozenset()):
    import hashlib
    from openpyxl import load_workbook
    wb = load_workbook(caminho)
    ws = wb["Alojamentos"] if "Alojamentos" in wb.sheetnames else wb.worksheets[0]
    C = mapa_colunas(ws)
    mudou, avisos, novas = False, [], 0
    if not C.get("quartos"):                             # nova coluna entre "Ver trajeto" e "Verificado"
        inserir_coluna(ws, C["ver"], COL_QUARTOS)
        C = mapa_colunas(ws)
        mudou = True
        log("Coluna 'Quartos' acrescentada ao Orçamento.")
    if not C.get("disp"):                                # nº de quartos livres na mesma casa (para irem 2 ou 3)
        inserir_coluna(ws, C["ver"], COL_DISP, largura=12)
        C = mapa_colunas(ws)
        mudou = True
        log("Coluna 'Quartos disponíveis' acrescentada ao Orçamento.")
    ncol = ws.max_column
    tema = cores_tema(wb)
    if "Radar OLX" in wb.sheetnames:                     # folha da primeira versão do radar
        del wb["Radar OLX"]
        mudou = True
    molde = molde_vazio(ws, C, ncol)
    of = ofertas.get("ofertas") or {}
    pesquisa_ok = bool(ofertas.get("varredura_ok") and of)
    ativos = {str(v["id"]) for v in of.values()}
    id_por_slug = {slug(a.get("url")): k for k, a in cache.items() if slug(a.get("url"))}

    # 1. estado das casas do OLX que estão no Orçamento (e quais já saíram)
    remover = {}
    existentes = linhas_olx(ws)
    if pesquisa_ok:
        scan = ofertas.get("quando") or hashlib.md5(",".join(sorted(of)).encode()).hexdigest()[:12]
        ant = tab.get("__pesquisa__") or {}
        conta_faltas = not ant.get("n") or len(of) >= 0.7 * ant["n"]     # pesquisa muito mais pequena = suspeita
        if not conta_faltas:
            log(f"A pesquisa trouxe só {len(of)} anúncios (antes {ant['n']}) – não tiro nada desta vez.")
        tab["__pesquisa__"] = {"id": scan, "n": len(of)}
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
                t["preco"], t["reservado"], t["removido"], t["faltas"], t["visto"] = \
                    o["preco"], o.get("reservado"), None, [], True
                if o.get("cat"):
                    t["cat"] = o["cat"]
                if o.get("reservado"):
                    txt += " · título diz RESERVADO"
                kq = id_por_slug.get(sl)
                qt = (cache.get(kq) or {}).get("quartos_txt")
                cq = ws.cell(r, C["quartos"])
                if qt and cq.value != qt and (not cq.value or (dec.get(kq) or {}).get("criada_pelo_radar")):
                    cq.value = qt
                    mudou = True
                nd = (cache.get(kq) or {}).get("disponiveis")
                cd = ws.cell(r, C["disp"])
                if nd and cd.value != nd and (cd.value in (None, "") or (dec.get(kq) or {}).get("criada_pelo_radar")):
                    cd.value = nd
                    marcar_disp(ws, r)
                    mudou = True
            else:
                k = id_por_slug.get(sl)
                tipo = (str(ws.cell(r, C["tipo"]).value or "") + " " + str(ws.cell(r, C["nome"]).value or "")).lower()
                cat = (cache.get(k) or {}).get("categoria") or t.get("cat") or \
                    (11 if any(x in tipo for x in ("quarto", "pokój", "cama")) else
                     15 if any(x in tipo for x in ("apartamento", "mieszkanie", "inteiro", "estúdio")) else 11)
                verificavel = completa(ofertas, cat) and conta_faltas
                faltas = t.setdefault("faltas", [])
                if t.get("removido") and not faltas:
                    faltas.append("antes")             # já tinha faltado nas pesquisas da versão anterior
                if verificavel and scan not in faltas:
                    faltas.append(scan)
                t["removido"] = t.get("removido") or HOJE
                if verificavel and len(faltas) >= 2:
                    remover[r] = "o anúncio desapareceu do OLX (arrendado ou retirado pelo senhorio)"
                    continue
                txt = ("Radar: o anúncio não apareceu na última pesquisa do OLX – se faltar outra vez, sai do Orçamento"
                       if verificavel else "Radar: não consigo confirmar este anúncio (fora da pesquisa do radar) – confirma tu")
            if t.get("mudancas"):
                txt += " · " + "; ".join(t["mudancas"][-2:]) + " – confirma a renda"
            atual = str(ws.cell(r, C["ver"]).value or "")
            manual = re.split(r"\s*\|\s*(?:Auto|Radar):", atual)[0]
            manual = "" if manual.startswith(("Auto:", "Radar:")) else manual.strip()
            novo = f"{manual} | {txt}" if manual else txt
            if novo != atual:
                ws.cell(r, C["ver"]).value = novo
                mudou = True

        # casas que o radar pôs e que deixaram de ser verdes/azuis
        for k, d in dec.items():
            r = d.get("linha_principal")
            if not r or not d.get("criada_pelo_radar") or r in remover or d.get("manual") or d.get("tua"):
                continue
            a = cache.get(k) or {}
            if a.get("fonte"):                         # posts enviados por ti: só saem se tu quiseres
                continue
            lida = ler_cor_linha(ws, r, tema)
            if lida and d.get("aplicada") and lida != d["aplicada"]:
                d["tua"] = True                        # pintaste-a tu no Orçamento: passa a ser tua
                log(f"{str(ws.cell(r, C['nome']).value)[:40]}: pintaste-a no Orçamento – fica como tua.")
                continue
            if k not in ids_cand:
                if k in ativos:
                    remover[r] = "deixou de cumprir os teus critérios (preço, distância, contrato ou alertas mudaram)"
            elif a.get("cor") not in PARA_ORCAMENTO:
                remover[r] = f"o radar passou-a para {PALETA.get(a.get('cor'), a.get('cor'))}"

    # 2. tirar as que saíram (com travão de segurança)
    if remover and len(remover) > max(8, 0.4 * max(1, len(existentes))):
        log(f"Ia tirar {len(remover)} casas de uma vez – parece um erro da pesquisa, não tiro nada.")
        avisos.append(f"o radar ia tirar {len(remover)} casas de uma vez e travou (confirma o OLX)")
        remover = {}
    if remover:
        backup(caminho, antes_de_tirar=True)
        saidas = sorted(remover.items())
        arquivar(wb, ws, C, saidas, tema)
        for r, motivo in saidas:
            avisos.append(f"🗑 saiu: {str(ws.cell(r, C['nome']).value)[:45]} – {motivo}")
            log(f"Saiu do Orçamento (linha {r}): {str(ws.cell(r, C['nome']).value)[:50]} – {motivo}")
            sl = slug(link_da_linha(ws, r))
            if sl:
                tab.pop(sl, None)
        mapa = compactar(ws, C, ncol, set(remover), molde)
        for k, d in dec.items():
            r = d.get("linha_principal")
            if r in remover:
                for x in ("linha_principal", "criada_pelo_radar", "aplicada", "tua"):
                    d.pop(x, None)
                d["saiu"] = AGORA.strftime("%d/%m/%Y")
            elif r in mapa:
                d["linha_principal"] = mapa[r]
        mudou = True
        existentes = linhas_olx(ws)

    # 3. casas novas (verdes/azuis) e cores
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
            if not (idv in ids_cand or a.get("fonte") or d.get("manual")):
                continue                               # já não é candidata (dados antigos)
            if sl and pesquisa_ok and sl not in of:
                continue                               # o anúncio já não existe
            r = nova_linha(ws, C)
            for k, v in valores_casa(a, None, cor).items():
                if C.get(k) is None:
                    continue
                ws.cell(r, C[k]).value = v
            escrever_links(ws, r, C, a)
            marcar_disp(ws, r)
            if sl:
                existentes[sl] = r
            d["linha_principal"], d["criada_pelo_radar"] = r, True
            d.pop("saiu", None)
            pintar_linha(ws, r, ncol, cor)
            d["aplicada"] = cor
            novas += 1
            mudou = True
            log(f"Nova casa no teu Orçamento (linha {r}, {PALETA[cor]}): {a['titulo'][:50]}")
            continue
        # já está no Orçamento: só mudo a cor se a linha foi criada pelo radar ou se escolheste tu a cor
        if d.get("aplicada") != cor and (d.get("criada_pelo_radar") or d.get("manual")) and not d.get("tua"):
            if d.get("aplicada") is not None or d.get("manual"):
                pintar_linha(ws, r, ncol, cor)
                mudou = True
        d["aplicada"] = cor

    if garantir_vazias(ws, C, molde):
        mudou = True
    if mudou:
        backup(caminho)
        if not guardar_wb(wb, caminho):
            return [], False, 0
        log(f"Orçamento atualizado ({novas} casas novas, {len(remover)} saíram).")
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
        radar_core.calcular_disponiveis(radar.get("candidatos", []))
        for a in radar.get("candidatos", []) + radar.get("manuais", []):
            a["cor"] = radar_core.classificar(a)          # regras atuais (ex.: verde ≤ 20 min)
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
        ids_cand = {str(a["id"]) for a in radar.get("candidatos", [])}
        avisos, ok, novas = atualizar_principal(principal, dec, cache, ofertas, tab := ler(F_TAB, {}), ids_cand)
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
    try:
        reddit_pelo_pc()
    except Exception as e:
        log(f"Reddit pelo PC falhou: {e}")
    if avisos:
        try:
            import radar_core
            radar_core.telegram("🔔 <b>Mudanças nas casas do teu Orçamento</b>\n" +
                                "\n".join("• " + radar_core.esc(x) for x in avisos))
        except Exception as e:
            log(f"Aviso Telegram falhou: {e}")


def reddit_pelo_pc():
    """O Reddit bloqueia os servidores do GitHub, mas não a ligação de casa: o PC lê os posts de quem oferece
    quarto e manda-os para o grupo (com a inspeção de burlas)."""
    import radar_core as rc
    import fontes_extra
    if not fontes_extra.reddit_ligado():          # desligado por agora (precisa da API oficial do Reddit)
        return
    f = os.path.join(LOCAL, "reddit_vistos.json")
    vistos = ler(f, None)
    s = rc.sessao()
    rc.SESSAO["s"] = s
    rc.cambio_do_dia(s)
    posts, cods = fontes_extra.recolher_reddit(s, rc.CRITERIOS["cambio"], log)
    if not posts:
        return
    primeira = vistos is None
    vistos = set(vistos or [])
    novos = {k: a for k, a in posts.items() if k not in vistos}
    if primeira:                                   # primeira vez: só os 5 mais recentes, os outros ficam como vistos
        novos = dict(list(novos.items())[:5])
    for a in novos.values():
        rc.analisar(a)
        a["base"] = False
    rc.TG["grupo"] = ler(os.path.join(PASTA, "dados", "estado.json"), {}).get("tg_grupo")
    est = {"reddit_avisados": []}
    rc.avisar_reddit(novos, [], set(), est, rc.silencio())
    enviados = {k for k, a in novos.items() if a["id"] in set(est["reddit_avisados"])}
    # na primeira vez os posts antigos ficam como vistos; depois, só os que foram mesmo enviados (o avisar_reddit
    # manda no máximo 8 por vez: os outros ficam para a próxima sincronização em vez de se perderem)
    gravar(f, sorted(vistos | (set(posts) if primeira else enviados)))
    if enviados:
        log(f"Reddit: {len(enviados)} posts novos enviados para o grupo"
            + (f" ({len(novos) - len(enviados)} ficam para a próxima)." if len(novos) > len(enviados) else "."))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log("ERRO:\n" + traceback.format_exc())
        raise
