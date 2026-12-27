# -*- coding: utf-8 -*-
"""Execução completa do radar: recolhe, analisa, avalia, guarda e avisa."""
import datetime as dt
import os
import re
import sys
import time
import traceback

from . import saidas
from .config import (
    AGORA, AGORA_ISO, CRITERIOS, DADOS, DISTRITOS, EUR, F_ESTADO, F_EXEC, F_GEO, F_OFERTAS, F_RADAR, LOCAL,
    PASTA, SESSAO, log,
)
from .armazenamento import gravar_db, gravar_json, ler_json
from .privado import gravar_estado, ler_estado, limpar, esconder
from .limpeza import RX, analisar
from .fontes import cambio_do_dia, promocoes, sessao, varrer
from . import fontes as fontes_olx
from .localizacao import arredores, carregar_osm, em_cache, fora_da_rua, geocodificar, localizar, longe_do_mapa, minutos_a_pe, precisao
from .inspetor import detetar_duplicados, hashes_foto
from .avaliacao import avaliar, calcular_disponiveis, classificar, passa_filtros
from .saidas import (
    ORDEM_AVISO, TG, avisar_fontes_novas, avisar_reddit, boas_vindas_grupo, esc, escrever_readme, foto_url,
    linha_curta, lista_completa, mensagem, processar_telegram, resumo_diario, silencio, verificar_saude_fontes,
)


# ============================================================================ principal
INICIO = time.time()


def executar():
    global INICIO
    INICIO = time.time()
    s = sessao()
    SESSAO["s"] = s
    cambio_do_dia(s)
    est = ler_estado(F_ESTADO, {"anuncios": {}, "notificados": [], "promos": []})
    grupo = est.get("tg_grupo")
    if LOCAL and not grupo:   # pesquisa de reserva no PC: usa o mesmo grupo da nuvem (para o Gabriel também ver)
        grupo = ler_json(os.path.join(PASTA, "dados", "estado.json"), {}).get("tg_grupo")
    TG.update(grupo=grupo, novo=False, membros={})
    geo = ler_json(F_GEO, {})
    primeira = not est.get("ultima_execucao")
    execucao = {"quando": AGORA_ISO, "ok": False, "local": LOCAL}

    quartos, cod = varrer(s, 11)
    if len(quartos) < 50:
        execucao["erro"] = f"OLX devolveu só {len(quartos)} quartos (código {cod}) – possível bloqueio"
        log(execucao["erro"])
        if not est.get("aviso_bloqueio"):
            saidas.telegram("⚠️ O OLX não está a responder ao radar na nuvem (possível bloqueio). "
                     "O PC vai assumir as pesquisas quando estiver ligado.")
            est["aviso_bloqueio"] = AGORA_ISO
        gravar_json(F_EXEC, execucao)
        guardar_na_base(execucao, {"OLX": {"n": len(quartos), "codigos": [cod]}})
        gravar_estado(F_ESTADO, est)
        escrever_readme(ler_json(F_RADAR, {}), "Na última pesquisa o OLX não respondeu à nuvem.")
        return
    est.pop("aviso_bloqueio", None)
    apts, _ = varrer(s, 15, {"filter_float_price:to": 6200, "filter_enum_rooms[0]": "three",
                             "filter_enum_rooms[1]": "four"}, max_ofertas=1000)
    log(f"OLX: {len(quartos)} quartos e {len(apts)} apartamentos de 3+ quartos.")
    todos = {**quartos, **apts}
    fontes = {"OLX": {"n": len(todos), "codigos": [cod]}}

    # ofertas.json: todos os quartos ativos (para o PC rever a tua tabela)
    ofertas = {re.search(r"-ID([0-9A-Za-z]+)\.html", a["url"]).group(1): {"id": a["id"], "preco": a["preco"],
               "titulo": esconder(a["titulo"])[:90], "reservado": bool(RX["reservado"].search(a["titulo"])),
               "cat": a.get("categoria")}
               for a in todos.values() if re.search(r"-ID([0-9A-Za-z]+)\.html", a["url"])}
    # "completas": a pesquisa chegou ao fim da lista? (o OLX só mostra 1000 por pesquisa) – o PC só tira do
    # Orçamento os anúncios que faltam numa pesquisa completa
    gravar_json(F_OFERTAS, {"varredura_ok": True, "quando": AGORA_ISO, "ofertas": ofertas,
                            "completas": {"11": len(quartos) < 950 and fontes_olx.VARREDURA_COMPLETA.get(11, False),
                                          "15": len(apts) < 950 and fontes_olx.VARREDURA_COMPLETA.get(15, False)}},
               compacto=True)

    if CRITERIOS.get("fontes_extra"):
        try:
            import fontes_extra
            extras, ef = fontes_extra.recolher_tudo(s, CRITERIOS["cambio"], est, log)
            fontes.update(ef)
            for k, a in extras.items():
                todos.setdefault(k, a)
        except Exception:
            log("Fontes extra falharam:\n" + traceback.format_exc()[-800:])
    iniciadas = set(est.get("fontes_iniciadas") or ["OLX"])

    mem = est["anuncios"]
    for a in todos.values():
        analisar(a)
        if a.get("rua_fixa"):
            a["rua"] = a["rua_fixa"]
        k = str(a["id"])
        old = mem.get(k, {})
        a["primeira_vez"] = old.get("primeira_vez", AGORA_ISO)
        a["base"] = old.get("base", primeira or (a.get("plataforma") or "OLX") not in iniciadas)
        a["hashes"] = old.get("hashes")
        a["pdq"] = old.get("pdq")
        a["hist_preco"] = old.get("hist_preco", [])
        if old.get("preco") and a["preco"] and old["preco"] != a["preco"]:
            a["hist_preco"].append([AGORA.strftime("%d/%m"), old["preco"], a["preco"]])
        # localização
        coord = None
        if a.get("mapa_exato") and a.get("lat"):
            coord, a["local_exato"] = [a["lat"], a["lon"]], True
        else:
            coord = old.get("coord") if old.get("rua") == a["rua"] and old.get("local_exato") else None
            if coord and (longe_do_mapa(coord, a) or fora_da_rua(coord, a["rua"])):
                coord = None                 # volta a escolher entre a rua e o mapa do anúncio (localizar)
            a["local_exato"] = bool(coord and old.get("local_exato"))
        a["coord"] = coord
        a["min_pk"], a["min_rynek"] = old.get("min_pk"), old.get("min_rynek")
        a["m_pk"], a["min_aprox"] = old.get("m_pk"), old.get("min_aprox", False)

    # o mesmo anúncio publicado em vários sites: fica só o primeiro (o OLX vem primeiro)
    assin, repetidos = {}, []
    for k, a in todos.items():
        sig = a.get("assinatura") or ""
        if a.get("plataforma") == "Residência" or (len(sig) <= 80 and not re.search(r"\d", a.get("rua") or "")):
            continue
        chave_rp = (a.get("categoria"), (a.get("rua") or "").lower(), a.get("preco")) if re.search(r"\d", a.get("rua") or "") else None
        outro = assin.get(sig) or (assin.get(chave_rp) if chave_rp else None)
        if outro is not None and (outro.get("plataforma") or "OLX") != (a.get("plataforma") or "OLX"):
            repetidos.append(k)
        else:
            assin.setdefault(sig, a)
            if chave_rp:
                assin.setdefault(chave_rp, a)
    for k in repetidos:
        del todos[k]
    if repetidos:
        log(f"{len(repetidos)} anúncios repetidos noutros sites (já estavam no radar) – ignorados.")

    # pré-filtro barato (preço/bairro/preferências) antes dos pedidos de mapas
    # (as residências entram sempre, para saberes o preço e os minutos a pé de todas)
    pre = [a for a in todos.values() if a.get("plataforma") == "Residência" or (
           a.get("preco") and a.get("pref") != "women" and not a.get("so_mulheres") and not a.get("passagem")
           and (not a["distrito"] or a["distrito"] in DISTRITOS)
           and 350 <= a["total"] <= CRITERIOS["max_eur"] * CRITERIOS["cambio"])]
    # geocodificar as ruas (só as novas; cache)
    novos_geo = 0
    for a in pre:
        # orçamento de tempo: o resto das moradas fica para as próximas pesquisas
        if a["coord"] is None and a.get("rua") and (em_cache(geo, a["rua"]) or (novos_geo < 220 and time.time() - INICIO < 24 * 60)):
            novos_geo += not em_cache(geo, a["rua"])
            try:
                c = geocodificar(s, geo, a["rua"])
            except Exception as e:
                log(f"Morada '{a['rua']}' deu erro no mapa ({e}) – ignoro.")
                c = None
            c = localizar(a, c)
            if a.get("local_duvida"):
                log(esconder(f"Morada '{a['rua']}' ({a['titulo'][:40]}): {a['local_duvida']}."))   # os registos são públicos
            if c:
                a["coord"], a["local_exato"] = c, True
        if a["coord"] is None and a.get("lat"):
            a["coord"], a["local_exato"] = [a["lat"], a["lon"]], False
    gravar_json(F_GEO, geo, compacto=True)
    for a in todos.values():
        a["precisao"] = precisao(a)
    # minutos a pé (só para quem ainda não tem ou mudou de coordenadas)
    precisa = [a for a in pre if precisa_caminho(a, mem)]
    if precisa:
        log(f"A calcular caminhos a pé para {len(precisa)} anúncios...")
        for a, r in zip(precisa, minutos_a_pe(s, [tuple(a["coord"]) for a in precisa])):
            a["min_pk"], a["m_pk"], a["min_rynek"], _, a["min_aprox"] = r
    osm = carregar_osm(s)
    for a in pre:
        if a["coord"]:
            a.update(arredores(osm, a["coord"]))

    cand = [a for a in pre if passa_filtros(a)]
    calcular_disponiveis(cand)
    manuais = processar_telegram(s, est, geo, osm, todos)
    # fotos (só as novas; e, aos poucos, o PDQ das que já tinham só o dHash)
    falta = [a for a in cand if a.get("hashes") is None]
    falta += [a for a in cand if a.get("hashes") is not None and a.get("pdq") is None][:60]
    if falta:
        log(f"A comparar fotos de {len(falta)} anúncios...")
    for a in falta:
        if time.time() - INICIO > 30 * 60:
            log("Tempo de fotos esgotado nesta pesquisa – continuo na próxima.")
            break
        hs, pq = [], []
        for link in (a.get("fotos") or [])[:4]:
            try:
                h, p = hashes_foto(s, link)
                hs.append(h)
                pq.append(p)
            except Exception:
                pass
            time.sleep(0.25)
        if hs or a.get("hashes") is None:      # se a descarga falhar, não perde os hashes que já tinha
            a["hashes"], a["pdq"] = hs, pq
    detetar_duplicados(cand, todos, mem)
    for a in cand:
        a["alertas"], a["fortes"], a["pontos"] = avaliar(a, todos)
        if a.get("hist_preco"):
            d, x, y = a["hist_preco"][-1]
            a["alertas"].append(f"preço mudou a {d}: {x}→{y} zł")
        a["cor"] = classificar(a)

    # análise completa também dos anúncios fora dos teus critérios (para o site: outros critérios, outros sítios).
    # Não mexe nos candidatos, nos avisos do Telegram nem no radar.json.
    try:
        analisar_resto(s, todos, cand, geo, osm, mem, novos_geo)
    except Exception:
        log("Análise dos anúncios fora dos critérios falhou (os candidatos não são afetados):\n" +
            traceback.format_exc()[-800:])

    # memória (só o necessário)
    guardar = ("preco", "primeira_vez", "base", "hashes", "pdq", "hist_preco", "coord", "local_exato", "rua", "min_pk",
               "min_rynek", "m_pk", "min_aprox", "conta_id", "conta_nome", "id", "plataforma")
    vistos = set()
    for a in todos.values():
        k = str(a["id"]); vistos.add(k)
        mem[k] = {c: a.get(c) for c in guardar if a.get(c) is not None}
    for k in [k for k in mem if k not in vistos]:      # removidos: guardo 60 dias (fotos de fachadas voltam a aparecer)
        mem[k].setdefault("removido_em", AGORA_ISO[:10])
        if (AGORA.date() - dt.date.fromisoformat(mem[k]["removido_em"])).days > 60:
            del mem[k]

    # radar.json para o PC
    campos = ("id", "url", "titulo", "categoria", "distrito", "rua", "coord", "local_exato", "preco", "czynsz", "total",
              "total_base", "media", "kaucja", "min_pk", "m_pk", "min_rynek", "min_aprox", "tram_m", "tram_nome", "bus_m", "loja_m",
              "loja_nome", "lojas_500m", "cama", "quarto_m2", "cozinha", "aquecimento", "pessoas", "quartos_casa",
              "quartos_txt", "quartos_oferecidos", "quartos_total",
              "n_quartos", "curto", "longo", "prefere_longo", "disponiveis", "mesma_casa", "marco", "empresa", "conta_nome", "conta_desde", "criado", "primeira_vez",
              "pontos", "alertas", "fortes", "fotos", "tipo_quarto", "reservado", "hist_preco", "base", "fonte", "cor",
              "plataforma", "residencia", "risco", "inspecao", "verificacao", "precisao", "local_duvida", "mapa_exato", "lat", "lon")
    cand.sort(key=lambda a: -a["pontos"])
    if not est.get("promos_v2"):                    # nova deteção: volta a avisar as promoções atuais uma vez
        est["promos_vistas"], est["promos"], est["promos_v2"] = {}, [], True
        primeira_promos = True
    else:
        primeira_promos = False
    promos_novas = promocoes(s, est)
    est["promos"] = (promos_novas + est.get("promos", []))[:30]
    radar = {"gerado_em": AGORA_ISO[:10], "criterios": CRITERIOS, "fontes": fontes,
             "candidatos": [{c: a.get(c) for c in campos} for a in cand], "promocoes": est["promos"],
             "manuais": est.get("manuais", [])}
    for c in radar["candidatos"]:
        c["fotos"] = (c.get("fotos") or [])[:6]
    radar = limpar(radar)            # o repositório é público: sem telefones nem emails
    gravar_json(F_RADAR, radar)
    escrever_readme(radar)

    # Telegram
    notif = set(est.get("notificados", []))
    if not est.get("avisos_v2"):      # nova versão: as casas que já existiam vão na lista completa, não uma a uma
        notif |= {str(a["id"]) for a in cand}
        est["avisos_v2"] = AGORA_ISO
    if not est.get("ruas_v1"):        # moradas corrigidas: uma casa antiga que mudou de cor não é uma novidade para o grupo
        notif |= {str(a["id"]) for a in cand if a.get("primeira_vez") != AGORA_ISO}
        est["ruas_v1"] = AGORA_ISO
    avisar = CRITERIOS.get("cores_avisar") or ("99FF33", "8DB4E2")
    bons = [a for a in cand if str(a["id"]) not in notif and not a.get("base") and a.get("cor") in avisar]
    bons.sort(key=lambda a: (ORDEM_AVISO.get(a["cor"], 9), -a["pontos"]))
    ja_quedas = est.get("quedas_avisadas", [])
    quedas = [a for a in cand if a.get("hist_preco") and a["hist_preco"][-1][2] < a["hist_preco"][-1][1]
              and f"{a['id']}:{a['preco']}" not in ja_quedas and a.get("cor") in ("99FF33", "8DB4E2")]
    # Só contam como avisadas as casas cujo aviso saiu mesmo: as que ficam de fora (limite por pesquisa,
    # Telegram em baixo) vão na pesquisa seguinte, em vez de se perderem.
    avisadas, quedas_feitas = set(), []
    sil = silencio()
    if primeira:
        top = [a for a in cand if not any("⚠" in x for x in a["alertas"])][:5]
        txt = [f"✅ <b>Radar ligado.</b> Há <b>{len(cand)}</b> quartos dentro dos teus critérios em Cracóvia. Os 5 melhores agora:"]
        for a in top:
            txt.append(f"• {a['pontos']} pts · {a['total']} zł ({EUR(a['total'])} €) · "
                       f"PK {a.get('min_pk', '?')} min · {esc(a['titulo'][:60])}\n  {a['url']}")
        txt.append("A partir de agora aviso-te só dos novos. O Excel do radar atualiza-se quando ligares o PC.")
        saidas.telegram("\n".join(txt), silencioso=sil, para="grupo")
    if primeira and primeira_promos:
        for p in promos_novas[:6]:
            saidas.telegram(f"🎁 <b>Promoção numa residência – {esc(p['residencia'])}</b>\n“{esc(p['texto'])}”\n🔗 {p['url']}",
                     silencioso=sil, para="grupo")
    if TG.get("novo") and TG.get("grupo"):          # acabaste de criar o grupo: apresentação + melhores atuais
        boas_vindas_grupo(cand, est, excluir={a["id"] for a in bons[:CRITERIOS["max_alertas_por_execucao"]]})
    if not primeira:
        mx = CRITERIOS["max_alertas_por_execucao"]
        for a in bons[:mx]:
            tit = {"99FF33": "💚 Quarto novo VERDE (excelente)", "8DB4E2": "💙 Quarto novo AZUL (muito interessante)",
                   "D9D9D9": "⚪ Quarto novo (razoável – há melhores)"}.get(a["cor"], "🏠 Quarto novo")
            if a.get("categoria") == 15:
                tit = tit.replace("Quarto novo", "Apartamento para grupo")
            if saidas.telegram(mensagem(a, tit), foto_url(a), silencioso=sil, para="grupo"):
                avisadas.add(str(a["id"]))
            time.sleep(1)
        if len(bons) > mx:
            lote = bons[mx:mx + 40]
            resto = ["… e mais estes anúncios novos (sem foto, para não encher o grupo):"]
            resto += [linha_curta(a) for a in lote]
            if len(bons) > mx + 40:
                resto.append(f"(Há mais {len(bons) - mx - 40}: seguem na próxima pesquisa.)")
            if saidas.telegram("\n".join(resto), silencioso=sil, para="grupo"):
                avisadas |= {str(a["id"]) for a in lote}
        for a in quedas[:3]:
            if saidas.telegram(mensagem(a, "📉 Baixou de preço"), foto_url(a), silencioso=sil, para="grupo"):
                quedas_feitas.append(f"{a['id']}:{a['preco']}")
    else:
        # primeira pesquisa: as que já existiam entram no resumo de arranque, não uma a uma
        avisadas = {str(a["id"]) for a in bons}
        quedas_feitas = [f"{a['id']}:{a['preco']}" for a in quedas]
    est["quedas_avisadas"] = juntar_ordenado(ja_quedas, quedas_feitas, maximo=1000)
    if not primeira:
        for p in promos_novas[:6]:
            saidas.telegram(f"🎁 <b>Promoção numa residência – {esc(p['residencia'])}</b>\n“{esc(p['texto'])}”\n🔗 {p['url']}",
                     silencioso=sil, para="grupo")
    if not primeira:
        avisar_reddit(todos, cand, notif, est, sil)
        if not est.get("dicas_seguranca_v1"):
            from . import inspetor
            if saidas.telegram(inspetor.DICAS_SEGURANCA, para="grupo"):
                est["dicas_seguranca_v1"] = AGORA_ISO
        avisar_fontes_novas(fontes, iniciadas, todos, cand, sil)
        if not est.get("lista_completa_v2"):
            lista_completa(cand)
            est["lista_completa_v2"] = AGORA_ISO
    est["fontes_iniciadas"] = sorted(iniciadas | {p for p, e in fontes.items() if e.get("n")})
    est["fontes_ultimas"] = fontes
    try:
        verificar_saude_fontes(fontes, est, silencio())
    except Exception as e:
        log(f"Verificação da saúde das fontes falhou: {e}")
    est["tg_grupo"] = TG.get("grupo")
    resumo_diario(est, cand, bons)
    est["notificados"] = juntar_ordenado(est.get("notificados", []), sorted(notif),
                                         [str(a["id"]) for a in bons if str(a["id"]) in avisadas], maximo=3000)
    est["ultima_execucao"] = AGORA_ISO
    try:
        from . import inspetor
        inspetor.gravar(DADOS)
    except Exception:
        pass
    gravar_estado(F_ESTADO, est)
    execucao.update(ok=True, candidatos=len(cand), novos_avisados=len(bons), quartos=len(quartos),
                    fontes={p: e.get("n", 0) for p, e in fontes.items()})
    gravar_json(F_EXEC, execucao)
    guardar_na_base(execucao, fontes, todos, cand)
    log(f"Fim: {len(cand)} candidatos, {len(bons)} avisados.")


MAX_CAMINHOS_RESTO = 300   # anúncios fora dos critérios com caminho a pé (OSRM) por pesquisa
PRAZO_RESTO = 33           # minutos depois do início: a partir daqui nada de pedidos para os de fora


def precisa_caminho(a, mem):
    """Calcular os minutos a pé? Sim se ainda não há, se a localização mudou ou se o último valor foi uma
    estimativa em linha reta (o OSRM tinha falhado)."""
    return bool(a.get("coord")) and (a.get("min_pk") is None or a.get("min_aprox")
                                     or mem.get(str(a["id"]), {}).get("coord") != a["coord"])


def analisar_resto(s, todos, cand, geo, osm, mem, novos_geo=0, limite_geo=220):
    """Dá a todos os anúncios que não são candidatos a mesma análise dos candidatos: localização (com o que sobrar
    do orçamento de moradas desta pesquisa), minutos a pé, arredores, pontos e cor. O inspetor corre só com o
    texto (sem pedidos à internet) e não há comparação de fotos. Marca cada anúncio com nos_criterios."""
    ids_cand = {str(a["id"]) for a in cand}
    for a in cand:
        a["nos_criterios"] = True
    outros = [a for a in todos.values() if str(a["id"]) not in ids_cand]
    for a in outros:
        a["nos_criterios"] = False
    for a in outros:
        if a.get("coord") is None and a.get("rua") and (em_cache(geo, a["rua"]) or (
                novos_geo < limite_geo and time.time() - INICIO < 24 * 60)):
            novos_geo += not em_cache(geo, a["rua"])
            try:
                c = geocodificar(s, geo, a["rua"])
            except Exception:
                c = None
            c = localizar(a, c)
            if c:
                a["coord"], a["local_exato"] = c, True
        if a.get("coord") is None and a.get("lat"):
            a["coord"], a["local_exato"] = [a["lat"], a["lon"]], False
        a["precisao"] = precisao(a)
    gravar_json(F_GEO, geo, compacto=True)
    # caminhos a pé: no máximo MAX_CAMINHOS_RESTO por pesquisa e só até PRAZO_RESTO minutos depois do início
    # (a pesquisa na nuvem morre aos 45 min); os outros ficam com a estimativa em linha reta, marcada como
    # aproximada, e são calculados nas pesquisas seguintes
    precisa = [a for a in outros if precisa_caminho(a, mem)]
    if precisa:
        agora_osrm, depois = precisa[:MAX_CAMINHOS_RESTO], precisa[MAX_CAMINHOS_RESTO:]
        log(f"Fora dos critérios: a calcular caminhos a pé para {len(agora_osrm)} anúncios"
            + (f" (+{len(depois)} nas próximas pesquisas)..." if depois else "..."))
        prazo = INICIO + PRAZO_RESTO * 60
        for a, r in zip(agora_osrm, minutos_a_pe(s, [tuple(a["coord"]) for a in agora_osrm], prazo=prazo)):
            a["min_pk"], a["m_pk"], a["min_rynek"], _, a["min_aprox"] = r
        for a, r in zip(depois, minutos_a_pe(s, [tuple(a["coord"]) for a in depois], prazo=0)):
            a["min_pk"], a["m_pk"], a["min_rynek"], _, a["min_aprox"] = r
    sessao_antes = SESSAO.get("s")
    SESSAO["s"] = None                     # inspetor só com o texto: sem RDAP nem ktoto.info para 1000+ anúncios
    try:
        for a in outros:
            if a.get("coord"):
                a.update(arredores(osm, a["coord"]))
            a["alertas"], a["fortes"], a["pontos"] = avaliar(a, todos)
            if a.get("hist_preco"):
                d, x, y = a["hist_preco"][-1]
                a["alertas"].append(f"preço mudou a {d}: {x}→{y} zł")
            a["cor"] = classificar(a)
    finally:
        SESSAO["s"] = sessao_antes
    log(f"Análise completa de {len(outros)} anúncios fora dos teus critérios.")
    return outros


def juntar_ordenado(*listas, maximo):
    """Junta listas sem repetidos, pela ordem em que chegaram, e fica com as `maximo` mais recentes.
    (Antes juntava-se um set: a ordem era ao acaso e, ao cortar, podiam sair ids recentes → avisos repetidos.)"""
    return list(dict.fromkeys(x for lst in listas for x in lst))[-maximo:]


def guardar_na_base(execucao, fontes, todos=None, cand=None):
    """Histórico em SQLite (em paralelo com os JSON). Um erro aqui nunca estraga a pesquisa."""
    try:
        gravar_db(execucao, fontes, todos, cand, duracao_s=time.time() - INICIO)
    except Exception as e:
        log(f"Base de dados SQLite falhou ({e}); os JSON foram gravados normalmente.")


def main():
    if "--teste-telegram" in sys.argv:
        ok = saidas.telegram("✅ Teste do radar de casas: as mensagens estão a chegar.")
        print("Telegram OK" if ok else "Telegram FALHOU")
        sys.exit(0 if ok else 1)
    try:
        executar()
    except Exception:
        log("ERRO:\n" + traceback.format_exc())
        gravar_json(F_EXEC, {"quando": AGORA_ISO, "ok": False, "erro": traceback.format_exc()[-500:], "local": LOCAL})
        raise
