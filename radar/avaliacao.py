# -*- coding: utf-8 -*-
"""Pontos, alertas, filtros e cor de cada anúncio."""
import datetime as dt
import re

from .config import AGORA, CRITERIOS, DADOS, DISTRITOS, EUR, SESSAO, log
from .limpeza import _rua_base
from .localizacao import precisao


# ============================================================================ avaliação
def avaliar(a, ofertas_todas):
    C = CRITERIOS
    al, fortes, pts = [], [], 40
    lo, hi = C["ideal_eur"]
    eur = a["total"] / C["cambio"] if a.get("total") else None
    if eur is None:
        al.append("o post não diz o preço – pergunta o total com despesas")
    elif eur > C["max_eur"]:
        al.append(f"acima do teu máximo ({EUR(a['total'])} €)"); pts -= 25
    elif lo <= eur <= hi:
        pts += 15; fortes.append(f"preço ideal ({EUR(a['total'])} €)")
    elif eur < lo:
        pts += 10; fortes.append(f"barato ({EUR(a['total'])} €) – confirma a qualidade")
    else:
        pts += 4
    if (a.get("total_base") or "").startswith("despesas estimadas"):
        al.append("despesas não indicadas (estimei 300 zł)"); pts -= 3
    # localização
    mp, mr = a.get("min_pk"), a.get("min_rynek")
    if mp is not None:
        pior = max(mp, mr)
        if pior <= C["min_a_pe_ideal"]:
            pts += 20; fortes.append(f"a pé: PK {mp} min, Rynek {mr} min" + ("" if precisao(a) == "exata" else " (aprox.)"))
        elif pior <= C["min_a_pe_aceitavel"]:
            pts += 8
        else:
            pts -= 5
        if a.get("local_duvida"):
            al.append(a["local_duvida"])
        if not a.get("local_exato"):
            al.append("localização aproximada (só o bairro) – confirma a rua"); pts -= 4
        elif precisao(a) == "rua":
            al.append("o anúncio só diz a rua, sem número – pergunta a morada exata")
    if a.get("tram_m") is not None and a["tram_m"] <= C["tram_perto_m"]:
        pts += 5; fortes.append(f"elétrico a {a['tram_m']} m")
    elif a.get("bus_m") is not None and a["bus_m"] <= C["bus_perto_m"]:
        pts += 2
    if a.get("loja_m") is not None:
        if a["loja_m"] <= C["loja_perto_m"]:
            pts += 5; fortes.append(f"{a['loja_nome'] or 'supermercado'} a {a['loja_m']} m")
        elif a["loja_m"] > 800:
            al.append(f"supermercado mais perto a {a['loja_m']} m"); pts -= 3
    # quarto
    if a["cama"] == "larga":
        pts += 5; fortes.append("cama larga")
    elif a["cama"] == "sofá-cama":
        al.append("só fala em sofá – pergunta pela cama"); pts -= 15
    elif a["cama"] == "estreita/beliche":
        al.append("cama estreita ou beliche"); pts -= 15
    if a.get("quarto_m2"):
        if a["quarto_m2"] < C["quarto_min_m2"]:
            al.append(f"quarto pequeno ({a['quarto_m2']:g} m²)"); pts -= 8
        elif a["quarto_m2"] >= 12:
            pts += 4; fortes.append(f"quarto de {a['quarto_m2']:g} m²")
    if a["cozinha"] == "má":
        al.append("cozinha fraca/sem cozinha"); pts -= 15
    elif a["cozinha"] == "equipada":
        pts += 4; fortes.append("cozinha equipada")
    if a["aquecimento"] == "bom":
        pts += 5; fortes.append("bom aquecimento/isolamento")
    elif a["aquecimento"] == "risco":
        al.append("aquecimento caro/variável no inverno"); pts -= 6
    elif a["aquecimento"] == "prédio antigo":
        al.append("prédio antigo (kamienica): pergunta pelo aquecimento"); pts -= 2
    if a.get("media_variaveis"):
        al.append("despesas pagas pelo consumo (sobem no inverno)"); pts -= 3
    elif a.get("incl") or "stał" in (a.get("descricao") or "").lower():
        pts += 3
    # casa
    n = a.get("pessoas") or a.get("quartos_casa")
    if n and n >= 2:
        pts += 3
    if n and n > C["max_pessoas"] and not (n == 6 and a.get("duas_wc")):
        al.append(f"apartamento com {n} pessoas/quartos"); pts -= 5
    for k, txt, p in (("fechadura", "quarto fecha à chave", 2), ("lavar", "máquina de lavar", 2), ("internet", "internet", 2)):
        if a.get(k):
            pts += p; fortes.append(txt)
    if a.get("festas"):
        al.append("proíbe festas"); pts -= 3
    if a.get("pref") == "student":
        pts += 2
    # contrato
    if a.get("curto"):
        pts += 8; fortes.append(f"aceita poucos meses ('{a['curto']}')")
    if a.get("marco"):
        pts += 3
    if a.get("longo"):
        al.append(f"contrato longo ('{a['longo'][:35]}')"); pts -= 15
    elif a.get("prefere_longo") and not a.get("curto"):
        al.append("prefere contrato longo – pergunta se aceita março–junho"); pts -= 8
    # fachada
    so_contacto = a.get("plataforma") and re.fullmatch(r"(?i)whats ?app|telegram", (a.get("suspeito") or "").strip())
    if a.get("suspeito") and not so_contacto:     # fora do OLX, falar de WhatsApp é normal; pagar antes não
        al.append(f"⚠ pede contacto/pagamento fora do OLX ('{a['suspeito']}')"); pts -= 40
    if a.get("dup_fotos"):
        al.append("⚠ fotos iguais às de outra conta, que publicou primeiro: " + ", ".join(a["dup_fotos"][:2]) +
                  " – este pode ser cópia. Pergunta aos dois se são a mesma pessoa, "
                  "compara o nº de telefone e só avança com visita/videochamada"); pts -= 25
    if a.get("copiado_por"):
        al.append("⚠ CONTAS DIFERENTES com as mesmas fotos: " + ", ".join(a["copiado_por"][:2]) +
                  " publicou depois – pode ser o mesmo senhorio com 2 contas ou alguém a copiar. "
                  "Confirma por videochamada antes de pagar"); pts -= 6
    if a.get("republicado"):
        al.append("⚠ as fotos já estiveram num anúncio de outra conta, entretanto apagado: " + ", ".join(a["republicado"][:2]) +
                  " – pode ser o mesmo senhorio com conta nova ou uma cópia. Confirma por videochamada antes de pagar"); pts -= 15
    if a.get("mesmo_dono"):
        al.append("outra conta com as mesmas fotos e o MESMO telefone (" + ", ".join(a["mesmo_dono"][:2]) +
                  ") – é o mesmo senhorio, não é cópia")
    if a.get("dup_texto"):
        al.append("⚠ o mesmo texto noutra conta: " + ", ".join(a["dup_texto"][:2])); pts -= 15
    try:
        if a.get("fonte") or a.get("plataforma"):
            raise ValueError  # post enviado por ti / outro site: não há dados da conta
        idade = (AGORA.date() - dt.date.fromisoformat(a["conta_desde"])).days
        if idade < 90:
            al.append(f"⚠ conta criada há {idade} dias"); pts -= 10
    except Exception:
        pass
    if len(a.get("fotos") or []) < 3 and not a.get("fonte") and not a.get("plataforma"):
        al.append("⚠ poucas fotos"); pts -= 8
    if a.get("reservado"):
        al.append("o título diz reservado/arrendado"); pts -= 30
    if a.get("taxa_agencia"):
        al.append("taxa de agência"); pts -= 5
    if a.get("categoria") == 15:
        al.append(f"apartamento inteiro: precisas de {a.get('n_quartos', '?')} pessoas")
    # inspetor de burlas (todas as fontes)
    try:
        from . import inspetor
        nivel, fz, fr = inspetor.inspecionar(a, ofertas_todas, SESSAO.get("s"), DADOS, log)
    except Exception as e:
        log(f"Inspetor falhou em {a.get('id')}: {e}")
        nivel, fz, fr = "?", [], []
    if (a.get("dup_fotos") or a.get("copiado_por") or a.get("republicado")) and nivel in ("baixo", "?"):
        nivel = "médio"                      # fotos partilhadas entre contas: nunca "risco baixo"
        fr = fr + ["as mesmas fotos aparecem noutra conta de OLX"]   # sem "fotos iguais": isso é só para a cópia (vermelho)
    tel = None
    try:
        if a.get("telefones"):
            tel = inspetor.avaliar_telefone(SESSAO.get("s"), a["telefones"][0], DADOS, log)
            if tel[0] == "ok":
                fortes.append(tel[1])
    except Exception:
        pass
    # telefone só como impressão digital (o site encontra o anúncio pelo número sem o número ficar guardado)
    import hashlib
    a["tel_hash"] = [hashlib.sha256(("48" + n).encode()).hexdigest()[:16] for n in a.get("telefones") or []]
    # verificação critério a critério (o site mostra-a na ficha da casa)
    try:
        from . import verificacao
        a["verificacao"] = verificacao.verificar(a, ofertas_todas, fz, fr, tel, AGORA.date())
        extra = [x for x in verificacao.novos_fracos(a["verificacao"]) if x not in fr]
        if extra:
            fr = fr + extra
            if nivel in ("baixo", "médio", "?"):
                nivel = "alto" if fz or len(fr) >= 3 else "médio"
    except Exception as e:
        log(f"Verificação falhou em {a.get('id')}: {e}")
    a["risco"], a["inspecao"] = nivel, fz + fr
    for x in reversed(fz):
        al.insert(0, "🚨 golpe provável: " + x); pts -= 40
    for x in fr:
        al.append("🔎 " + x); pts -= 5
    return al, fortes, max(0, min(100, pts))


CORES = {"99FF33": "💚 verde – excelente", "8DB4E2": "💙 azul – muito interessante",
         "D9D9D9": "⚪ cinzento claro – não é má, há melhor", "808080": "⚫ cinzento escuro – fora dos critérios",
         "C00000": "🔴 vermelho – fora de questão"}

ALERTAS_FORTES = ("fora do OLX", "fotos iguais", "mesmo texto", "quarto de passagem", "golpe provável")


def calcular_disponiveis(cand):
    """Quantos quartos podes alugar na MESMA casa (para ires com amigos):
    apartamento inteiro = nº de quartos; vários anúncios do mesmo senhorio na mesma rua = provavelmente a mesma casa."""
    grupos = {}
    for a in cand:
        cama_partilhada = a.get("tipo_quarto") == "two" or re.search(r"miejsce w pokoju|dwuosobow|2-osobow|"
                                                                      r"dquosobow", (a.get("titulo") or "").lower())
        if a.get("categoria") != 15 and a.get("conta_nome") and a.get("rua") and not cama_partilhada:
            grupos.setdefault((a["conta_nome"].strip().lower(), _rua_base(a["rua"])), []).append(a)
    for a in cand:
        a["mesma_casa"] = []
        if a.get("categoria") == 15:
            tit = (a.get("titulo") or "").lower()
            so_um_quarto = re.match(r"\W*(?:\w+\s){0,2}pok[oó]j\b", tit) and not re.search(
                r"\d\s*pokoje|\d-?pokojow|pokoi\b|\bm[2-5]\b|całe mieszkanie|cale mieszkanie", tit)
            a["disponiveis"] = None if so_um_quarto else (a.get("n_quartos") or None)   # anúncio de 1 quarto mal arrumado
            continue
        g = grupos.get(((a.get("conta_nome") or "").strip().lower(), _rua_base(a.get("rua")))) or [a]
        if a not in g:
            g = [a]
        a["mesma_casa"] = [b["id"] for b in g if b["id"] != a["id"]]
        a["disponiveis"] = max(a.get("quartos_oferecidos") or 1, len(g))
    return cand


def classificar(a):
    """Cor automática do radar (as tuas cores). Verdes e azuis passam para o teu Orçamento."""
    C = CRITERIOS
    al = a.get("alertas") or []
    if any(any(f in x for f in ALERTAS_FORTES) for x in al) or a.get("reservado") or a.get("passagem"):
        return "C00000"
    eur = a["total"] / C["cambio"] if a.get("total") else None
    mp, mr = a.get("min_pk"), a.get("min_rynek")
    pior = max(mp, mr) if mp is not None and mr is not None else None
    if a.get("longo") or (eur is not None and eur > C["max_eur"]) or \
            (pior is not None and pior > C["min_a_pe_aceitavel"] and a.get("local_exato")):
        return "808080"
    fraco = any("⚠" in x for x in al)                     # conta nova / poucas fotos: nunca verde nem azul
    partilhado = a.get("tipo_quarto") == "two" or "miejsce w pokoju" in (a.get("titulo") or "").lower()
    grupo = a.get("categoria") == 15                       # precisa de juntar pessoas: no máximo azul
    pts = a.get("pontos") or 0
    if eur is None:                                        # post sem preço
        return "8DB4E2" if pts >= 75 and not fraco else "D9D9D9"
    if not (fraco or partilhado or grupo) and pts >= 85 and a.get("local_exato") and pior is not None \
            and pior <= C["min_a_pe_ideal"] and eur <= C["ideal_eur"][1]:
        return "99FF33"
    if not (fraco or partilhado) and pts >= 75 and (a.get("local_exato") or pts >= 85) and \
            (pior is None or not a.get("local_exato") or pior <= C["min_a_pe_azul"]):
        return "8DB4E2"
    if pts >= 55:
        return "D9D9D9"
    return "808080"


def passa_filtros(a):
    C = CRITERIOS
    if not a.get("preco") or a.get("pref") == "women" or a.get("so_mulheres") or a.get("passagem"):
        return False
    if a["distrito"] and a["distrito"] not in DISTRITOS:
        return False
    if a["total"] > C["max_eur"] * C["cambio"] or a["total"] < 350:
        return False
    if a.get("categoria") == 15 and (a.get("n_quartos", 0) < 3 or a.get("mobilado") == "no"):
        return False
    mp, mr = a.get("min_pk"), a.get("min_rynek")
    if mp is not None and (a.get("local_exato") or a.get("plataforma")):   # nos outros sites o mapa do anúncio conta
        pior = max(mp, mr)
        if pior > C["min_a_pe_max"]:
            return False
        if pior > C["min_a_pe_aceitavel"] and not (a.get("tram_m") or 9e9) <= C["tram_perto_m"]:
            return False
    return True
