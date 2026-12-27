# -*- coding: utf-8 -*-
"""
Verificação de burla, critério a critério.

O inspetor (inspetor.py) e a deteção de fotos/textos repetidos já encontram os sinais. Aqui junta-se tudo numa
lista fixa de critérios, cada um com um estado que o site mostra na ficha da casa:
  "ok"       – verifiquei e não encontrei nada;
  "suspeito" – sinal de alerta: sozinho não chega para dizer que é burla;
  "falha"    – sinal forte de burla;
  "?"        – não consegui verificar (o site não dá esses dados, ou o serviço não respondeu).

Nunca dá certezas: o veredito é "sinais fortes" (provavel), "atenção", "sem sinais" ou, se as
fotos ficaram por comparar, "verificação incompleta". Nunca "seguro".
"""
import datetime as dt
import re
import statistics

from . import inspetor
from .localizacao import precisao as _precisao

OK, SUSP, FALHA, NS = "ok", "suspeito", "falha", "?"

# (id, grupo, nome) – a ordem é a que o site mostra
CRITERIOS = [
    ("fotos_outra_conta", "conta", "Fotos iguais noutra conta"),
    ("fotos_anuncio_apagado", "conta", "Fotos de um anúncio apagado que voltou com outra conta"),
    ("texto_copiado", "conta", "Mesmo texto noutra conta"),
    ("conta_nova", "conta", "Idade da conta"),
    ("conta_espalhada", "conta", "Conta de particular com casas espalhadas pela cidade"),
    ("telefone_estrangeiro", "conta", "Telefone estrangeiro"),
    ("telefone_queixas", "conta", "Queixas do telefone na internet"),
    ("poucas_fotos", "anuncio", "Número de fotos"),
    ("preco_bairro", "anuncio", "Preço comparado com o bairro"),
    ("preco_desce", "anuncio", "Preço que não para de descer"),
    ("morada", "anuncio", "Morada que existe no mapa"),
    ("contacto_fora", "anuncio", "Contacto fora do site"),
    ("dinheiro_antes", "anuncio", "Dinheiro antes de ver a casa"),
    ("sem_visita", "anuncio", "Senhorio no estrangeiro, chaves pelo correio ou sem visita"),
    ("links_falsos", "anuncio", "Links falsos ou escondidos"),
    ("pressao_documentos", "anuncio", "Pressa ou pedido de documentos"),
]

# índices das expressões do inspetor (ver inspetor.FORTES / inspetor.FRACOS)
_F = inspetor.FORTES
_W = inspetor.FRACOS
SEM_VISITA = (_F[0][0], _F[1][0], _F[5][0])          # estrangeiro, chaves pelo correio, não dá para ver
DINHEIRO = (_F[2][0], _F[3][0], _F[4][0])            # WU/cripto, pagar antes, "pelo Airbnb"
CONTACTO = (_W[2][0],)
PRESSAO_DOCS = (_W[0][0], _W[1][0])
# +44 7700 900123, 0044…, +234 …: números com indicativo que não é o polaco
TEL_ESTRANGEIRO = re.compile(r"(?<![\d])(?:\+|00)\s?(?!48)([1-9]\d{0,2})[\s.-]?\d[\d\s.-]{6,12}\d")
# o próprio anúncio pede o que só um burlão pede: um destes chega. Os outros sinais são indiretos (fotos ou texto
# repetidos, preço baixo) e têm explicações honestas, por isso sozinhos só dão "atenção"
DIRETOS = {"telefone_queixas", "contacto_fora", "dinheiro_antes", "sem_visita", "links_falsos"}
_MED_BAIRRO = {}


def _texto(a):
    return (a.get("titulo") or "") + "\n" + (a.get("descricao") or "")


def _algum(rxs, t):
    return any(rx.search(t) for rx in rxs)


def _mediana_bairro(todos, a):
    """Mediana do total dos quartos parecidos no mesmo bairro (ou None se houver poucos)."""
    d, cat, part = a.get("distrito") or "", a.get("categoria"), a.get("tipo_quarto") == "two"
    k = (id(todos), d, cat, part)
    if k not in _MED_BAIRRO:
        vs = [x.get("total") for x in todos.values() if x.get("total") and x.get("categoria") == cat == 11
              and (x.get("distrito") or "") == d and (x.get("tipo_quarto") == "two") == part]
        _MED_BAIRRO[k] = statistics.median(vs) if d and len(vs) >= 8 else None
    return _MED_BAIRRO[k]


def _idade_conta(a, hoje):
    try:
        return (hoje - dt.date.fromisoformat(a["conta_desde"])).days
    except Exception:
        return None


def verificar(a, todos, fortes_inspetor=(), fracos_inspetor=(), telefone=None, hoje=None):
    """Lista de critérios [{id, grupo, nome, estado, detalhe}] e o veredito, para guardar em a['verificacao']."""
    hoje = hoje or dt.date.today()
    t = _texto(a)
    olx = not a.get("plataforma") and not a.get("fonte")   # só o OLX dá dados da conta
    r = {}

    # 1 e 2. fotos iguais noutra conta (e se a outra conta já foi apagada, é um anúncio que voltou)
    apagados = a.get("republicado") or []
    if a.get("dup_fotos"):
        r["fotos_outra_conta"] = (FALHA, "As mesmas fotos estão noutra conta que as publicou primeiro: "
                                  + ", ".join(a["dup_fotos"][:2]) + ". Este anúncio pode ser uma cópia.")
    elif a.get("copiado_por"):
        r["fotos_outra_conta"] = (SUSP, "Outra conta publicou depois as mesmas fotos: " + ", ".join(a["copiado_por"][:2])
                                  + ". Ou é o mesmo senhorio com duas contas, ou alguém copiou. Não é prova de que seja a mesma pessoa.")
    elif a.get("mesmo_dono"):
        r["fotos_outra_conta"] = (SUSP, "As mesmas fotos estão noutra conta com o mesmo telefone ("
                                  + ", ".join(a["mesmo_dono"][:2]) + "). Parece o mesmo senhorio, mas confirma ao telefone.")
    elif a.get("hashes"):
        r["fotos_outra_conta"] = (OK, "Comparei as fotos com todos os anúncios ativos que o radar conhece e não estão noutra conta.")
    else:
        r["fotos_outra_conta"] = (NS, "Não consegui descarregar as fotos para as comparar.")
    if apagados:
        r["fotos_anuncio_apagado"] = (FALHA, "As fotos já estiveram num anúncio de outra conta, entretanto apagado ("
                                      + ", ".join(apagados[:2]) + "). Pode ser o mesmo senhorio com uma conta nova ou "
                                      "alguém a usar fotos que não são suas: não sei qual. Pede uma videochamada.")
    elif a.get("hashes"):
        r["fotos_anuncio_apagado"] = (OK, "As fotos não aparecem em anúncios apagados.")
    else:
        r["fotos_anuncio_apagado"] = (NS, "Não consegui descarregar as fotos para as comparar.")

    # 3. texto copiado
    r["texto_copiado"] = (FALHA, "O mesmo texto está noutra conta: " + ", ".join(a["dup_texto"][:2])) if a.get("dup_texto") \
        else (OK, "O texto não aparece noutra conta.") if inspetor.conta_real(a) \
        else (NS, "Este site não diz que conta publicou o anúncio: um texto repetido pode ser só a mesma agência.")

    # 4. idade da conta
    idade = _idade_conta(a, hoje) if olx else None
    if idade is None:
        r["conta_nova"] = (NS, "Este site não mostra quando a conta foi criada.")
    elif idade < 30:
        r["conta_nova"] = (SUSP, f"A conta foi criada há {idade} dias. É pouco tempo para confiar só na conta.")
    elif idade < 90:
        r["conta_nova"] = (SUSP, f"A conta é recente (criada há {idade} dias).")
    else:
        anos = idade // 365
        r["conta_nova"] = (OK, f"A conta existe há {anos} ano{'s' if anos != 1 else ''}." if anos else f"A conta existe há {idade} dias.")

    # 5. conta de particular com casas espalhadas pela cidade (agência disfarçada ou burla em série)
    cid = inspetor.conta_real(a)
    if cid is None:
        r["conta_espalhada"] = (NS, "Este site não diz que conta publicou o anúncio.")
    else:
        da_conta = [x for x in todos.values() if x.get("conta_id") == cid]
        bairros = {x.get("distrito") for x in da_conta if x.get("distrito")}
        if len(da_conta) >= 20 or a.get("empresa"):
            # dezenas de casas ao mesmo tempo é uma agência ou um gestor de imóveis, não um burlão
            r["conta_espalhada"] = (OK, f"A conta tem {len(da_conta)} anúncios ativos: é uma agência ou um gestor de imóveis. "
                                    "Pergunta se há taxa de agência.")
        elif len(da_conta) >= 5 and len(bairros) >= 4:
            r["conta_espalhada"] = (SUSP, f"Esta conta de particular tem {len(da_conta)} casas em {len(bairros)} bairros. "
                                    "Pode ser uma agência que não o diz, ou alguém a publicar casas que não são suas.")
        else:
            r["conta_espalhada"] = (OK, f"A conta tem {len(da_conta)} anúncio{'s' if len(da_conta) != 1 else ''} ativo{'s' if len(da_conta) != 1 else ''}"
                                    + (" e é uma empresa." if a.get("empresa") else "."))

    # 6 e 7. telefone
    est = TEL_ESTRANGEIRO.search(t)
    r["telefone_estrangeiro"] = (SUSP, f"O anúncio traz um número estrangeiro (+{est.group(1)}). Um senhorio em Cracóvia "
                                 "costuma ter número polaco.") if est else (OK, "Nenhum número estrangeiro no anúncio.")
    if telefone:
        g, txt = telefone
        r["telefone_queixas"] = ({"forte": FALHA, "fraco": SUSP, "ok": OK}.get(g, NS), txt)
    else:
        r["telefone_queixas"] = (NS, "O anúncio não mostra o telefone (no OLX está atrás do botão 'Pokaż numer').")

    # 8. fotos
    n = len(a.get("fotos") or [])
    if not olx and not n:
        r["poucas_fotos"] = (NS, "Não sei quantas fotos tem.")
    elif n < 3:
        r["poucas_fotos"] = (SUSP, f"Só {n} foto{'s' if n != 1 else ''}. Pede mais fotos ou uma videochamada.")
    else:
        r["poucas_fotos"] = (OK, f"{n} fotos.")

    # 9. preço comparado com o bairro (e com a cidade, se o bairro tiver poucos)
    tot = a.get("total")
    med = _mediana_bairro(todos, a) if tot else None
    onde = f"em {a.get('distrito')}"
    if tot and med is None:
        med = inspetor._mediana(todos, a.get("categoria"), a.get("tipo_quarto") == "two")
        onde = "em Cracóvia"
    if a.get("categoria") == 15:
        r["preco_bairro"] = (NS, "Apartamento inteiro: o preço por pessoa é uma estimativa, por isso não o comparo.")
    elif not tot or not med:
        r["preco_bairro"] = (NS, "Não há quartos parecidos suficientes para comparar o preço.")
    elif tot < 0.65 * med and a.get("tipo_quarto") in ("two", "three"):
        r["preco_bairro"] = (SUSP, f"{tot} zł, abaixo do normal {onde} (~{round(med)} zł). O quarto é partilhado e o preço "
                             "pode ser só por pessoa: pergunta.")
    elif tot < 0.45 * med:
        r["preco_bairro"] = (FALHA, f"{tot} zł, menos de metade do normal {onde} (~{round(med)} zł). É barato demais para não perguntar porquê.")
    elif tot < 0.65 * med:
        r["preco_bairro"] = (SUSP, f"{tot} zł, bem abaixo do normal {onde} (~{round(med)} zł). Pode ser sorte, mas confirma tudo.")
    else:
        r["preco_bairro"] = (OK, f"{tot} zł, dentro do normal {onde} (~{round(med)} zł).")

    # 10. preço que não para de descer
    hist = a.get("hist_preco") or []
    if len(hist) >= 2 and hist[0][1] and hist[-1][2] and hist[-1][2] < 0.75 * hist[0][1]:
        r["preco_desce"] = (SUSP, f"O preço desceu {len(hist)} vezes, de {hist[0][1]} para {hist[-1][2]} zł. Pergunta porquê.")
    else:
        r["preco_desce"] = (OK, "O preço não tem descido de forma estranha.")

    # 11. morada
    tem_rua, tem_mapa = bool(a.get("rua")), bool(a.get("lat") or a.get("coord"))
    prec = a.get("precisao") or _precisao(a)
    if not tem_rua and not tem_mapa:
        r["morada"] = (SUSP, "Não diz onde fica, nem rua nem mapa. Pede a morada antes de marcar visita.")
    elif tem_rua and prec == "zona":
        r["morada"] = (NS, f"Diz '{a['rua']}', mas não consegui confirmar essa rua no mapa. Pede a morada exata.")
    elif prec == "zona" or not tem_rua:
        r["morada"] = (OK, "Só diz o bairro. É normal no OLX, mas pede a morada exata antes de ir.")
    else:
        r["morada"] = (OK, f"A morada ({a['rua']}) existe no mapa.")

    # 12 a 16. o que o texto pede
    fora = a.get("suspeito") and olx and not re.fullmatch(r"(?i)whats ?app|telegram", (a.get("suspeito") or "").strip())
    if fora:
        r["contacto_fora"] = (FALHA, f"Pede para tratar fora do OLX ('{a['suspeito']}'), onde já não tens proteção.")
    elif _algum(CONTACTO, t):
        r["contacto_fora"] = (SUSP, "Quer o contacto só por email ou WhatsApp, fora do site.")
    else:
        r["contacto_fora"] = (OK, "Não pede para falar fora do site.")
    r["dinheiro_antes"] = (FALHA, next(txt for rx, txt in _F[2:5] if rx.search(t)).capitalize() + ".") if _algum(DINHEIRO, t) \
        else (SUSP, _W[3][1].capitalize() + ". Não pagues nada antes de ver a casa.") if _W[3][0].search(t) \
        else (OK, "Não pede dinheiro antes da visita.")
    r["sem_visita"] = (FALHA, next(txt for rx, txt in [_F[0], _F[1], _F[5]] if rx.search(t)).capitalize() + ".") \
        if _algum(SEM_VISITA, t) else (OK, "Nada de senhorio no estrangeiro, chaves pelo correio ou casa que não se pode ver.")
    links_f = [x for x in fortes_inspetor if x.startswith("link")]
    links_w = [x for x in fracos_inspetor if "outro site" in x and "fotos" not in x]
    r["links_falsos"] = (FALHA, links_f[0].capitalize() + ".") if links_f else \
        (SUSP, links_w[0].capitalize() + ".") if links_w else (OK, "Sem links para sites estranhos.")
    r["pressao_documentos"] = (SUSP, next(txt for rx, txt in _W[:2] if rx.search(t)).capitalize() + ".") \
        if _algum(PRESSAO_DOCS, t) else (OK, "Não faz pressão nem pede documentos antes de veres.")

    lista = [{"id": i, "grupo": g, "nome": nome, "estado": r[i][0], "detalhe": r[i][1]} for i, g, nome in CRITERIOS]
    return {"criterios": lista, **veredito(lista)}


def veredito(lista):
    """provavel, atencao, sem-sinais ou, quando não há sinais mas as fotos ficaram por comparar, incompleta."""
    def resumo(itens):
        f = sum(1 for x in itens if x["estado"] == FALHA)
        s = sum(1 for x in itens if x["estado"] == SUSP)
        ok = sum(1 for x in itens if x["estado"] == OK)
        return f, s, ok
    f, s, _ = resumo(lista)
    direto = any(x["estado"] == FALHA and x["id"] in DIRETOS for x in lista)
    burla = "provavel" if direto or f >= 2 or (f and s >= 2) or s >= 3 else ("atencao" if f or s else "sem-sinais")
    if burla == "sem-sinais" and any(x["id"] == "fotos_outra_conta" and x["estado"] == NS for x in lista):
        burla = "incompleta"
    cf, cs, cok = resumo([x for x in lista if x["grupo"] == "conta"])
    conta = "suspeita" if cf or cs >= 2 else ("atencao" if cs else ("parece-verdadeira" if cok >= 3 else "sem-dados"))
    return {"burla": burla, "conta": conta, "falhas": f, "suspeitos": s}


def novos_fracos(v):
    """Sinais novos (que o inspetor ainda não dava) para juntar ao risco do anúncio."""
    novos = {"conta_espalhada", "telefone_estrangeiro", "preco_desce", "fotos_anuncio_apagado"}
    return [x["detalhe"] for x in v["criterios"] if x["id"] in novos and x["estado"] in (SUSP, FALHA)]
