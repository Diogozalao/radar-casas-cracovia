# -*- coding: utf-8 -*-
"""Saídas: Telegram (avisos, mensagens recebidas pelo bot) e README.md com a lista para o telemóvel."""
import datetime as dt
import html
import os
import re
import time

from .config import AGORA, AGORA_ISO, CRITERIOS, DADOS, EUR, LOCAL, PASTA, SESSAO, _int, _ok, log
from .armazenamento import ler_json
from .limpeza import analisar
from .fontes import OUTRAS_CIDADES, PROMO_LIXO
from .localizacao import PRECISAO_TXT, arredores, geocodificar, link_maps, localizar, minutos_a_pe, precisao
from .avaliacao import avaliar, classificar


# ============================================================================ Telegram
TG = {"grupo": None, "novo": False, "membros": {}}   # grupo do Telegram (detetado quando o adicionas ao bot)


def _tg_cfg():
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        cfg = ler_json(os.path.join(PASTA, "config_local.json"), {})
        tok, chat = cfg.get("telegram_token"), cfg.get("telegram_chat_id")
    return tok, chat


# erros do Telegram que querem dizer "o bot já não está no grupo" (um 400 qualquer, ex. HTML partido, não é isso)
SAIU_DO_GRUPO = re.compile(r"chat not found|bot was kicked|not a member|bot is not a member|group chat was deactivated|"
                           r"have no rights to send|need administrator rights|chat_write_forbidden|chat was deleted", re.I)


TOKEN_RX = re.compile(r"bot\d+:[\w-]+")


def sem_token(texto):
    """Tira o token do bot de mensagens de erro (o requests põe o endereço, com o token, no texto do erro)."""
    return TOKEN_RX.sub("bot***", str(texto))


def _esperar_limite(r):
    """O Telegram aceita ~20 mensagens por minuto num grupo; num 429 diz quantos segundos esperar."""
    try:
        espera = int((r.json().get("parameters") or {}).get("retry_after") or 5)
    except Exception:
        espera = 5
    espera = max(1, min(espera, 60))
    log(f"Telegram pediu para esperar {espera} s (demasiadas mensagens seguidas).")
    time.sleep(espera)


def telegram(texto, foto=None, silencioso=False, para=None):
    """para=None -> o teu chat privado; para="grupo" -> o grupo (se existir); ou um chat_id."""
    tok, chat = _tg_cfg()
    if not tok or not chat:
        log("(Telegram não configurado) " + re.sub(r"<[^>]+>", "", texto)[:300])
        return False
    grupo = para == "grupo"
    destino = (TG.get("grupo") or chat) if grupo else (para or chat)
    import requests
    base = f"https://api.telegram.org/bot{tok}/"
    sem_html = False
    for _ in range(5):
        try:
            if foto:
                curto = len(texto) <= 1024        # legenda da foto: máx. 1024 letras; se for maior, foto + texto à parte
                legenda = texto if curto else texto.split("\n")[0]
                r = requests.post(base + "sendPhoto", data={"chat_id": destino, "photo": foto, "caption": legenda,
                                                            "parse_mode": "HTML", "disable_notification": silencioso},
                                  timeout=30)
                if _ok(r) and curto:
                    return True
                if r.status_code == 429:                # demasiadas mensagens seguidas: espera e tenta outra vez
                    _esperar_limite(r)
                    continue
                foto = None
            dados = {"chat_id": destino, "text": texto[:4000], "disable_web_page_preview": True,
                     "disable_notification": silencioso}
            if not sem_html:
                dados["parse_mode"] = "HTML"
            r = requests.post(base + "sendMessage", data=dados, timeout=30)
            if _ok(r):
                return True
            try:
                info = r.json()
            except Exception:
                info = {}
            if r.status_code == 429:
                _esperar_limite(r)
                continue
            novo_id = (info.get("parameters") or {}).get("migrate_to_chat_id")
            if grupo and novo_id:                       # o grupo passou a "supergrupo": muda de número
                TG["grupo"] = destino = novo_id
                continue
            desc = str(info.get("description") or "")
            if r.status_code == 400 and "parse entities" in desc and not sem_html:
                # HTML partido (ex.: texto cortado aos 4000 carateres a meio de uma etiqueta): vai como texto simples
                log(f"Telegram recusou o HTML ({desc}); envio como texto simples.")
                texto, sem_html = html.unescape(re.sub(r"<[^>]+>", "", texto)), True
                continue
            if grupo and destino != chat and (r.status_code == 403 or SAIU_DO_GRUPO.search(desc)):
                # o bot foi tirado do grupo / o grupo deixou de existir -> volta ao privado
                log(f"Grupo do Telegram deixou de aceitar mensagens ({desc}); volto ao chat privado.")
                TG["grupo"], destino = None, chat
                continue
            log(f"Telegram recusou a mensagem ({r.status_code}: {desc[:150]}).")
            return False
        except Exception as e:
            log(f"Telegram falhou: {sem_token(e)}")
            return False
    return False


def membro_do_grupo(s, tok, uid):
    """Quem está no grupo também pode mandar posts ao bot em privado."""
    if not TG.get("grupo") or not uid:
        return False
    if uid not in TG["membros"]:
        try:
            r = s.get(f"https://api.telegram.org/bot{tok}/getChatMember",
                      params={"chat_id": TG["grupo"], "user_id": uid}, timeout=20)
            st = (r.json().get("result") or {}) if _ok(r) else {}
            TG["membros"][uid] = st.get("status") in ("creator", "administrator", "member") or \
                (st.get("status") == "restricted" and st.get("is_member"))
        except Exception:
            TG["membros"][uid] = False
    return TG["membros"][uid]


def registar_grupo(c):
    if str(c.get("id")) != str(TG.get("grupo")):
        TG["grupo"], TG["novo"] = c["id"], True
        log(f"Telegram: grupo “{c.get('title', '')}” registado – os avisos passam a ir para lá.")


def silencio():
    h0, h1 = CRITERIOS["horas_silenciosas"]
    return h0 <= AGORA.hour < h1


def esc(t):
    return html.escape(str(t or ""), quote=False)


ORDEM_AVISO = {"99FF33": 0, "8DB4E2": 1, "D9D9D9": 2, "808080": 3, "C00000": 4}
BOLAS = {"99FF33": "💚", "8DB4E2": "💙", "D9D9D9": "⚪", "808080": "⚫", "C00000": "🔴"}


def linha_curta(a):
    preco = f"{a['total']} zł ({EUR(a['total'])} €)" if a.get("total") else "preço ?"
    pk = f"PK {a['min_pk']} min" if a.get("min_pk") is not None else "PK ?"
    return (f"{BOLAS.get(a.get('cor'), '•')} {preco} · {pk} · {esc(a.get('plataforma') or 'OLX')} · "
            f"{esc(a['titulo'][:55])}\n  {a['url']}")


def resumo_fontes(fontes):
    ok = [f"{p} {e.get('n', 0)}" for p, e in fontes.items() if e.get("n")]
    mal = [p for p, e in fontes.items() if not e.get("n")]
    return ", ".join(ok) + (f" · ❌ sem resposta: {', '.join(mal)}" if mal else "")


ZEROS_PARA_AVISO = 3   # pesquisas seguidas com 0 anúncios até avisar que uma fonte deixou de funcionar


def verificar_saude_fontes(fontes, est, sil=False):
    """Guarda quantas pesquisas seguidas cada fonte deu 0 anúncios. À 3.ª seguida manda UM aviso para o teu
    chat privado (nunca para o grupo) e não volta a avisar dessa fonte até ela voltar a dar resultados.
    Devolve a lista das fontes avisadas agora."""
    saude = est.setdefault("saude_fontes", {})
    novas = []
    for nome, e in fontes.items():
        cods = e.get("codigos") or []
        if cods and all(c == "sem tempo" for c in cods):
            continue                                   # não foi pesquisada (falta de tempo): não conta
        s = saude.setdefault(nome, {"zeros": 0, "avisado": False})
        if e.get("n"):
            if s.get("avisado"):
                log(f"Fonte {nome} voltou a dar resultados ({e['n']}).")
            s.update(zeros=0, avisado=False)
            continue
        s["zeros"] = s.get("zeros", 0) + 1
        s["codigos"] = [str(c) for c in cods][:5]
        if s["zeros"] >= ZEROS_PARA_AVISO and not s.get("avisado"):
            novas.append(nome)
    if novas:
        linhas = ["🛠 <b>Uma fonte do radar deixou de dar resultados</b>" if len(novas) == 1 else
                  f"🛠 <b>{len(novas)} fontes do radar deixaram de dar resultados</b>"]
        for nome in novas:
            s = saude[nome]
            linhas.append(f"• {esc(nome)}: 0 anúncios nas últimas {s['zeros']} pesquisas "
                          f"(respostas: {esc(', '.join(s['codigos']) or '?')})")
        linhas.append("Provavelmente o site mudou ou bloqueou o radar. As outras fontes continuam a funcionar. "
                      "Não volto a avisar destas até voltarem a dar resultados.")
        if telegram("\n".join(linhas), silencioso=sil, para=None):      # só para o teu chat privado
            for nome in novas:
                saude[nome]["avisado"] = True
            log(f"Aviso de fontes paradas enviado: {', '.join(novas)}.")
    return novas


def avisar_fontes_novas(fontes, iniciadas, todos, cand, sil):
    """Primeira vez que uma fonte nova responde: um resumo com o que lá está (sem encher o grupo)."""
    novas = [p for p, e in fontes.items() if e.get("n") and p not in iniciadas]
    if not novas:
        return
    linhas = ["🔎 <b>O radar passou a procurar em mais sítios.</b>", "Anúncios lidos agora por fonte:"]
    for p, e in fontes.items():
        estado = f"{e.get('n', 0)}" if e.get("n") else f"❌ sem resposta ({', '.join(map(str, e.get('codigos', [])[:3]))})"
        linhas.append(f"• {esc(p)}: {estado}")
    linhas.append("A partir de agora recebes cada casa nova destas fontes com toda a informação, como as do OLX.")
    telegram("\n".join(linhas), silencioso=sil, para="grupo")
    for p in novas:
        if p == "Residência":
            continue
        doP = sorted([a for a in cand if (a.get("plataforma") or "OLX") == p and a.get("cor") in ("99FF33", "8DB4E2", "D9D9D9")],
                     key=lambda a: (ORDEM_AVISO.get(a["cor"], 9), -a["pontos"]))
        if doP:
            txt = [f"🆕 <b>{esc(p)}</b>: {len(doP)} casas dentro dos teus critérios. As melhores:"]
            txt += [linha_curta(a) for a in doP[:12]]
            telegram("\n".join(txt), silencioso=sil, para="grupo")
    if "Residência" in novas:
        res = sorted([a for a in todos.values() if a.get("plataforma") == "Residência"], key=lambda a: a.get("total") or 9e9)
        txt = ["🏢 <b>Residências de estudantes em Cracóvia</b> (preço público 2026/27 por pessoa, despesas incluídas – "
               "confirma no site):"]
        for a in res:
            pk = f"PK {a['min_pk']} min a pé" if a.get("min_pk") is not None else "PK ?"
            txt.append(f"• <b>{esc(a['titulo'])}</b>: {a['preco']} zł ≈ {EUR(a['preco'])} € · {pk}\n  {a['url']}")
        txt.append("As camas em quarto duplo ficam no máximo a cinzento claro (partilhas o quarto).")
        telegram("\n".join(txt), silencioso=sil, para="grupo")


def avisar_reddit(todos, cand, notif, est, sil):
    """Todos os posts novos do Reddit de quem oferece casa, mesmo sem preço ou fora dos filtros."""
    ids_cand = {a["id"] for a in cand}
    vistos = set(est.get("reddit_avisados", []))
    novos = [a for a in todos.values() if a.get("plataforma") == "Reddit" and not a.get("base")
             and (a["id"] not in ids_cand or a.get("cor") not in (CRITERIOS.get("cores_avisar") or ()))
             and a["id"] not in vistos and str(a["id"]) not in notif]
    try:
        from . import inspetor
    except Exception:
        inspetor = None
    for a in novos[:8]:
        nivel, fz, fr = inspetor.inspecionar(a, todos, SESSAO.get("s"), DADOS, log) if inspetor else ("?", [], [])
        preco = f"{a['total']} zł ≈ {EUR(a['total'])} €/mês ({esc(a.get('total_base'))})" if a.get("preco") else "preço não indicado"
        risco = {"baixo": "🟢 baixo", "médio": "🟡 médio", "alto": "🔴 ALTO – não pagues nada"}.get(nivel, "?")
        txt = [f"<b>📣 Post no Reddit de quem oferece casa</b> ({esc(a.get('conta_nome', '').split(' · ')[0])})",
               esc(a["titulo"][:150]), f"💶 {preco}"]
        if a.get("rua"):
            txt.append(f"📍 {esc(a['rua'])}")
        txt.append("📝 " + esc(re.sub(r"\s+", " ", a.get("descricao") or "")[:450]))
        txt.append(f"🛡 inspeção: risco {risco}" + (": " + esc("; ".join((fz + fr)[:3])) if fz or fr else ""))
        txt.append(f"🔗 {a['url']}")
        telegram("\n".join(txt), silencioso=sil, para="grupo")
        vistos.add(a["id"])
    # pela ordem em que foram vistos (não alfabética), para nunca cortar os mais recentes
    from .recolha import juntar_ordenado
    est["reddit_avisados"] = juntar_ordenado(est.get("reddit_avisados", []), sorted(vistos - set(est.get("reddit_avisados", []))), maximo=500)


def lista_completa(cand):
    """Uma vez: todas as casas atuais dentro dos critérios (verdes, azuis e cinzento claro), em listas curtas."""
    boas = sorted([a for a in cand if a.get("cor") in ("99FF33", "8DB4E2", "D9D9D9")],
                  key=lambda a: (ORDEM_AVISO.get(a["cor"], 9), -a["pontos"]))
    if not boas:
        return
    telegram(f"📋 <b>Todas as casas que o radar tem agora dentro dos teus critérios: {len(boas)}</b> "
             f"(💚 {sum(a['cor'] == '99FF33' for a in boas)} · 💙 {sum(a['cor'] == '8DB4E2' for a in boas)} · "
             f"⚪ {sum(a['cor'] == 'D9D9D9' for a in boas)}). Vão em listas de 10.", silencioso=True, para="grupo")
    for i in range(0, len(boas), 10):
        telegram("\n".join(linha_curta(a) for a in boas[i:i + 10]), silencioso=True, para="grupo")
        time.sleep(1.5)


def mensagem(a, titulo="🏠 Quarto novo"):
    linhas = [f"<b>{titulo} · {a['pontos']} pts</b>", f"🌐 {esc(a.get('plataforma') or 'OLX')}", esc(a["titulo"][:120])]
    onde = ", ".join(x for x in (a.get("rua"), a.get("distrito")) if x)
    p = a.get("precisao") or precisao(a)
    if onde or p:
        linhas.append(f"📍 {esc(onde or 'sem morada')}" + (f" – {esc(PRECISAO_TXT[p])}" if p else " – ⚠ sem localização"))
    if a.get("total"):
        linhas.append(f"💶 <b>{a['total']} zł ≈ {EUR(a['total'])} €/mês</b> ({esc(a['total_base'])})")
    else:
        linhas.append("💶 preço não indicado")
    if a.get("min_pk") is not None:
        aprox = {"exata": "", "rua": " (aprox.: algures na rua)", "zona": " (aprox.: só a zona)"}.get(p, " (aprox.)")
        if a.get("min_aprox"):
            aprox += " (estimativa em linha reta: o mapa de caminhos falhou)"
        linhas.append(f"🚶 PK {a['min_pk']} min · Rynek {a['min_rynek']} min{aprox}")
    viz = []
    if a.get("tram_m") is not None:
        viz.append(f"🚋 elétrico {a['tram_m']} m")
    if a.get("loja_m") is not None:
        viz.append(f"🛒 {esc(a.get('loja_nome') or 'loja')} {a['loja_m']} m")
    if viz:
        linhas.append(" · ".join(viz))
    if a.get("quartos_txt"):
        linhas.append(f"🚪 quartos: {esc(a['quartos_txt'])}")
    linhas.append(f"🛏 cama: {a['cama']} · 🍳 cozinha: {a['cozinha']} · 🔥 {a['aquecimento']}")
    if a.get("kaucja"):
        linhas.append(f"🔐 caução: {a['kaucja']} zł ≈ {EUR(a['kaucja'])} €")
    if a.get("disponiveis") and a["disponiveis"] >= 2:
        if a.get("categoria") == 15:
            linhas.append(f"👥 <b>{a['disponiveis']} quartos livres</b> (casa inteira) – dá para ti e para o Gabriel")
        elif a.get("mesma_casa"):
            linhas.append(f"👥 <b>{a['disponiveis']} quartos livres</b> do mesmo senhorio nesta rua "
                          "(provavelmente a mesma casa – confirma)")
        else:
            linhas.append(f"👥 <b>{a['disponiveis']} quartos livres</b> neste anúncio")
    if a.get("curto"):
        linhas.append(f"📄 contrato: aceita poucos meses – “{esc(a['curto'])}”")
    elif a.get("longo"):
        linhas.append(f"📄 contrato: LONGO – “{esc(a['longo'][:60])}”")
    else:
        linhas.append("📄 contrato: o anúncio não diz a duração – pergunta se aceita 1 março – 30 junho (4 meses)")
    extra = []
    if a.get("quarto_m2"):
        extra.append(f"quarto {a['quarto_m2']:g} m²")
    if a.get("pessoas") or a.get("quartos_casa"):
        extra.append(f"casa de {a.get('pessoas') or a.get('quartos_casa')} pessoas/quartos")
    for k, t in (("lavar", "máquina de lavar"), ("internet", "internet"), ("fechadura", "quarto com chave")):
        if a.get(k):
            extra.append(t)
    if extra:
        linhas.append("ℹ️ " + esc(" · ".join(extra)))
    if a.get("fortes"):
        linhas.append("✅ " + esc("; ".join(a["fortes"][:5])))
    risco = {"baixo": "🟢 baixo", "médio": "🟡 médio – lê os motivos", "alto": "🔴 ALTO – não pagues nada"}.get(a.get("risco"))
    if risco:
        linhas.append(f"🛡 inspeção: risco {risco}")
    if a["alertas"]:
        linhas.append("⚠️ " + esc("; ".join(a["alertas"][:5])))
    lm = link_maps(a)
    if lm:
        rot = {"exata": "trajeto a pé até à PK", "rua": "a rua no mapa (sem número da porta)",
               "zona": "zona aproximada (não é a casa)"}.get(p, "mapa")
        linhas.append(f'🗺 <a href="{lm}">{rot}</a>')
    if a.get("url"):
        linhas.append(f"🔗 {a['url']}")
    return "\n".join(linhas)


def foto_url(a):
    f = (a.get("fotos") or [None])[0]
    return re.sub(r";s=\d+x\d+", ";s=640x480", f.replace("{width}", "640").replace("{height}", "480")) if f else None


# ============================================================================ posts enviados por ti (Facebook, etc.)
PRECO_TXT = re.compile(r"(\d[\d\s]{2,5})\s*(?:zł|zl|pln|złotych)", re.I)
PRECO_EUR = re.compile(r"(?:€\s*(\d{3,4})|(\d{3,4})\s*(?:€|eur))", re.I)
URL_RX = re.compile(r"https?://\S+")


def responder_numero(s, texto, cid):
    """Se a mensagem for só um número de telefone, verifica-o no ktoto.info e nos anúncios e responde."""
    t = re.sub(r"^/(?:numero|número|tel)\s*", "", (texto or "").strip(), flags=re.I)
    if not re.fullmatch(r"[+\d\s().-]{9,18}", t):
        return False
    try:
        from . import inspetor
        nums = inspetor.telefones(t)
        if not nums:
            return False
        num = nums[0]
        g, txt = inspetor.avaliar_telefone(s, num, DADOS, log)
    except Exception as e:
        log(f"Verificação de número falhou: {e}")
        return False
    icone = {"forte": "🔴", "fraco": "🟡", "ok": "🟢"}.get(g, "❔")
    linhas = [f"📞 <b>{num[:3]} {num[3:6]} {num[6:]}</b>", f"{icone} {esc(txt)}",
              f'🔗 <a href="https://www.ktoto.info/numer/{num}/">ktoto.info</a> · '
              f'<a href="https://www.google.com/search?q=%22{num}%22">Google</a>']
    if g == "ok":
        linhas.append("Sem queixas não quer dizer seguro: nunca pagues antes de ver a casa e assinar contrato.")
    telegram("\n".join(linhas), para=cid)
    return True


def processar_telegram(s, est, geo, osm, todos):
    """Lê as mensagens que mandaste ao bot (texto de posts do Facebook, links do OLX...) e analisa-as."""
    tok, chat = _tg_cfg()
    if not tok or not chat:
        return []
    try:
        r = s.get(f"https://api.telegram.org/bot{tok}/getUpdates",
                  params={"offset": est.get("tg_offset", 0), "timeout": 0}, timeout=30)
        updates = r.json().get("result", []) if _ok(r) else []
    except Exception as e:
        log(f"Telegram getUpdates falhou: {sem_token(e)}")
        return []
    manuais = est.setdefault("manuais", [])
    novos = []
    por_slug = {re.search(r"-ID([0-9A-Za-z]+)\.html", a["url"]).group(1): a for a in todos.values()
                if re.search(r"-ID([0-9A-Za-z]+)\.html", a["url"])}
    for u in updates:
        est["tg_offset"] = u["update_id"] + 1
        cm = u.get("my_chat_member")
        if cm:                                         # o bot foi adicionado / removido de um grupo
            c = cm.get("chat") or {}
            estado_bot = (cm.get("new_chat_member") or {}).get("status")
            if c.get("type") not in ("private", None):   # grupo, supergrupo, comunidade/fórum...
                if estado_bot in ("member", "administrator") and str((cm.get("from") or {}).get("id")) == str(chat):
                    registar_grupo(c)                  # só conta se foste TU a adicionar o bot
                elif estado_bot in ("left", "kicked") and str(c.get("id")) == str(TG.get("grupo")):
                    TG["grupo"] = None
                    log("Telegram: o bot saiu do grupo – os avisos voltam ao teu chat privado.")
            continue
        m = u.get("message") or {}
        c = m.get("chat") or {}
        cid, de = str(c.get("id")), (m.get("from") or {})
        texto = (m.get("text") or m.get("caption") or "").strip()
        if c.get("type") not in ("private", None):
            if m.get("migrate_to_chat_id") and cid == str(TG.get("grupo")):
                TG["grupo"] = m["migrate_to_chat_id"]
            elif str(de.get("id")) == str(chat) and re.match(r"/(start|radar)\b", texto) and cid != str(TG.get("grupo")):
                registar_grupo(c)                      # plano B: escreves /radar no grupo
            if cid == str(TG.get("grupo")) and responder_numero(s, texto, cid):
                continue
            continue                                   # conversa do grupo não é analisada
        if cid != str(chat) and not membro_do_grupo(s, tok, de.get("id")):
            continue                                   # desconhecidos são ignorados
        if responder_numero(s, texto, cid):
            continue
        quem = "ti" if cid == str(chat) else (de.get("first_name") or "alguém do grupo")
        if not texto or texto.startswith("/") or len(texto) < 15:
            if cid != str(chat) and texto.startswith("/start"):
                telegram("👋 Olá! Reencaminha-me o texto de um post do Facebook (com o link, se puderes) ou um "
                         "link do OLX e eu analiso-o na próxima pesquisa.", para=cid)
            continue
        urls = URL_RX.findall(texto)
        # link do OLX: analisa esse anúncio mesmo que esteja fora dos filtros
        olx = next((x for x in urls if "olx.pl" in x), None)
        if olx and len(texto) < 300:
            sl = re.search(r"-ID([0-9A-Za-z]+)\.html", olx)
            a = dict(por_slug.get(sl.group(1)) or {}) if sl else {}
            if not a:
                telegram("Não encontrei esse anúncio entre os quartos ativos do OLX em Cracóvia (pode ter sido removido).",
                         para=cid)
                continue
        else:
            if len(texto) < 40:
                telegram("📥 Recebi, mas preciso do TEXTO do post (no Facebook: ⋯ → Copiar texto) e, se puderes, do link.",
                         para=cid)
                continue
            preco = None
            for mm in PRECO_TXT.finditer(texto):
                v = _int(re.sub(r"\s", "", mm.group(1)))
                if v and 300 <= v <= 4000:
                    preco = v
                    break
            if preco is None:
                me = PRECO_EUR.search(texto)
                if me:
                    preco = round(int(me.group(1) or me.group(2)) * CRITERIOS["cambio"])
            fb = next((x for x in urls if "facebook" in x or "fb.com" in x or "fb.me" in x), urls[0] if urls else "")
            linhas = [l for l in texto.splitlines() if l.strip() and not URL_RX.fullmatch(l.strip())]
            a = {"id": f"tg{u['update_id']}", "url": fb, "titulo": (linhas[0] if linhas else texto)[:100],
                 "descricao": texto, "preco": preco, "categoria": 11, "distrito": "", "fotos": [], "conta_desde": "",
                 "empresa": False, "pref": None, "criado": AGORA_ISO[:10], "lat": None, "lon": None}
            a["fonte"] = (f"Facebook (enviado por {quem})" if "facebook" in fb or "fb." in fb else f"enviado por {quem}")
            analisar(a)
            if preco is None:
                a["total"], a["total_base"] = None, "o post não diz o preço"
            a["coord"] = localizar(a, geocodificar(s, geo, a["rua"])) if a.get("rua") else None
            a["local_exato"] = bool(a["coord"])
            if a["coord"]:
                (mp, dp, mr, dr, aprox), = minutos_a_pe(s, [tuple(a["coord"])])
                a["min_pk"], a["m_pk"], a["min_rynek"], a["min_aprox"] = mp, dp, mr, aprox
                a.update(arredores(osm, a["coord"]))
        a["primeira_vez"] = AGORA_ISO
        a["alertas"], a["fortes"], a["pontos"] = avaliar(a, todos)
        if not a.get("coord"):
            a["alertas"].insert(0, "não percebi a rua – escreve-a na mensagem (ex.: 'ul. Długa 84')")
        if a.get("passagem"):
            a["alertas"].insert(0, "⚠ é um quarto de passagem")
        a["cor"] = classificar(a)
        a["fotos"] = a.get("fotos", [])[:1]
        novos.append(a)
        if quem != "ti" and not a.get("fonte"):
            a["fonte"] = f"OLX (enviado por {quem})"
        telegram(mensagem(a, "📥 Analisei o que me enviaste"), foto_url(a), para=cid)
    if novos:
        campos = ("id", "url", "titulo", "categoria", "distrito", "rua", "coord", "local_exato", "preco", "total",
                  "total_base", "media", "kaucja", "min_pk", "m_pk", "min_rynek", "tram_m", "loja_m", "loja_nome", "cama",
                  "quarto_m2", "cozinha", "aquecimento", "pessoas", "quartos_casa", "quartos_txt", "curto", "longo", "prefere_longo", "disponiveis", "mesma_casa", "marco", "empresa",
                  "conta_nome", "conta_desde", "criado", "primeira_vez", "pontos", "alertas", "fortes", "fotos",
                  "tipo_quarto", "fonte", "cor")
        est["manuais"] = ([{c: a.get(c) for c in campos} for a in novos] + manuais)[:200]
        log(f"Telegram: analisei {len(novos)} mensagem(ns) que me enviaste.")
    return novos


# ============================================================================ lista no GitHub (README.md)
F_README = os.environ.get("RADAR_README") or os.path.join(PASTA, "README.md")


def _md(t):
    return str(t or "").replace("|", "/").replace("\n", " ").strip()


def escrever_readme(radar, aviso=None):
    """Página inicial do repositório: lista completa, para ver no telemóvel (app do GitHub) sem o PC."""
    if LOCAL:
        return
    C = CRITERIOS
    L = [f"# 🏠 Radar de casas em Cracóvia",
         f"Atualizado a **{AGORA:%d/%m/%Y %H:%M}** (Lisboa) · nova pesquisa de hora a hora · "
         f"máx. {C['max_eur']} €/mês com despesas (ideal {C['ideal_eur'][0]}–{C['ideal_eur'][1]} €) · "
         f"ideal ≤ {C['min_a_pe_ideal']} min a pé da PK e do Rynek.", ""]
    if aviso:
        L += [f"> ⚠️ **{aviso}** A lista abaixo é a da última pesquisa que funcionou.", ""]
    L += ["Legenda: 💚 excelente · 💙 muito interessante · ⚪ não é má, há melhor · ⚫ fora dos critérios · "
          "🔴 fora de questão · **Pts** = pontuação (0–100) · **A pé** = minutos até à PK / ao Rynek · "
          "🚋 elétrico · 🛒 supermercado · ⚠ = possível fachada.", ""]

    def tabela(lista, titulo, grupo=False):
        if not lista:
            return
        L.append(f"## {titulo} ({len(lista)})")
        L.append("| Cor | Pts | €/mês | A pé PK / Rynek | Anúncio | Cama · cozinha · aquec. | Alertas |")
        L.append("|:---:|---:|---:|:---:|---|---|---|")
        for a in lista:
            eur = f"**{round(a['total'] / C['cambio'])} €**<br>{a['total']} zł" if a.get("total") else "?"
            pe = f"{a['min_pk']} / {a['min_rynek']} min" if a.get("min_pk") is not None else "?"
            if a.get("min_pk") is not None and precisao(a) != "exata":
                pe += " (aprox.)"
            extra = []
            if a.get("tram_m") is not None:
                extra.append(f"🚋 {a['tram_m']} m")
            if a.get("loja_m") is not None:
                extra.append(f"🛒 {a['loja_m']} m")
            tit = _md(a.get("titulo"))[:70]
            link = f"[{tit}]({a['url']})" if a.get("url") else tit
            onde = _md(a.get("rua") or a.get("distrito"))
            anuncio = f"{link}<br>{onde}" + (f" · {' · '.join(extra)}" if extra else "")
            if grupo:
                anuncio += f"<br>apartamento para {a.get('n_quartos', '?')} pessoas"
            casa = f"{a.get('cama')} · {a.get('cozinha')} · {a.get('aquecimento')}"
            if a.get("curto"):
                casa += f"<br>📄 aceita: “{_md(a['curto'])}”"
            al = "; ".join(_md(x) for x in (a.get("alertas") or [])[:3]) or "—"
            emo = {"99FF33": "💚", "8DB4E2": "💙", "D9D9D9": "⚪", "808080": "⚫", "C00000": "🔴"}.get(a.get("cor"), "")
            L.append(f"| {emo} | {a.get('pontos', '')} | {eur} | {pe} | {anuncio} | {casa} | {al} |")
        L.append("")

    cand = radar.get("candidatos", [])
    agora = AGORA.replace(tzinfo=None)

    def novo(a):
        try:
            return not a.get("base") and (agora - dt.datetime.fromisoformat(a["primeira_vez"])).total_seconds() < 48 * 3600
        except Exception:
            return False
    quartos = [a for a in cand if a.get("categoria") != 15]
    ordem = {"99FF33": 0, "8DB4E2": 1, "D9D9D9": 2, "808080": 3, "C00000": 4}
    cand = sorted(cand, key=lambda a: (ordem.get(a.get("cor"), 5), -(a.get("pontos") or 0)))
    quartos = [a for a in cand if a.get("categoria") != 15]
    tabela([a for a in quartos if novo(a)], "🆕 Novos nas últimas 48 horas")
    tabela([a for a in quartos if a.get("cor") in ("99FF33", "8DB4E2")], "💚💙 Verdes e azuis (vão para o teu Orçamento)")
    tabela([a for a in quartos if a.get("cor") in ("D9D9D9", "808080")], "⚪⚫ Os restantes dentro do preço")
    tabela([a for a in cand if a.get("categoria") == 15], "👥 Apartamentos inteiros para dividir (preço por pessoa)", grupo=True)
    tabela(radar.get("manuais", [])[:40], "📥 Posts que enviaste ao bot (Facebook, etc.)")
    tabela([a for a in quartos if a.get("cor") == "C00000"], "🔴 Fora de questão (fachada, reservado ou de passagem)")
    if radar.get("promocoes"):
        L.append(f"## 🎁 Promoções das residências")
        for p in radar["promocoes"][:15]:
            L.append(f"- **{_md(p['residencia'])}** ({p['visto'][:10]}): “{_md(p['texto'])}” – {p['url']}")
        L.append("")
    L.append("_Gerado automaticamente pelo radar. Não edites este ficheiro._")
    with open(F_README, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def resumo_diario(est, cand, bons):
    """Uma vez por dia (primeira pesquisa depois das 19h): resumo no grupo, mesmo sem novidades."""
    hoje = AGORA.strftime("%Y-%m-%d")
    d = est.setdefault("dia", {})
    if d.get("data") != hoje:
        d.clear()
        d.update(data=hoje, pesquisas=0, novos=[], bons=[])
    d["pesquisas"] += 1
    d["novos"] = sorted(set(d["novos"]) | {str(a["id"]) for a in cand if (a.get("primeira_vez") or "").startswith(hoje)})
    d["bons"] = sorted(set(d["bons"]) | {str(a["id"]) for a in bons})
    if AGORA.hour < 19 or est.get("resumo_enviado") == hoje:
        return
    from collections import Counter
    cores = Counter(a.get("cor") for a in cand)
    novos = [a for a in cand if str(a["id"]) in set(d["novos"])]
    cn = Counter(a.get("cor") for a in novos)
    juntos = sum(1 for a in cand if (a.get("disponiveis") or 0) >= 2 and a.get("cor") in ("99FF33", "8DB4E2"))
    txt = (f"📊 <b>Resumo de hoje ({AGORA:%d/%m})</b>\n"
           f"🔎 {d['pesquisas']} pesquisas · fontes: {resumo_fontes(est.get('fontes_ultimas') or {})}\n"
           f"🆕 {len(novos)} anúncios novos dentro do teu preço: "
           f"💚 {cn.get('99FF33', 0)} · 💙 {cn.get('8DB4E2', 0)} · ⚪ {cn.get('D9D9D9', 0)} · ⚫ {cn.get('808080', 0)} · "
           f"🔴 {cn.get('C00000', 0)}\n"
           f"🏠 Agora no radar: 💚 {cores.get('99FF33', 0)} verdes · 💙 {cores.get('8DB4E2', 0)} azuis · "
           f"👥 {juntos} verdes/azuis com 2+ quartos livres\n"
           f"🛡 inspetor: {sum(1 for a in novos if a.get('risco') == 'alto')} anúncios novos de hoje marcados como golpe provável "
           f"(ficam a vermelho e não te são enviados)\n")
    txt += ("✅ Hoje houve novidades boas – vê as mensagens acima." if d["bons"] else
            "😴 Hoje não apareceu nenhuma casa nova dentro dos teus critérios. O radar continua a procurar.")
    if telegram(txt, silencioso=True, para="grupo"):
        est["resumo_enviado"] = hoje


def boas_vindas_grupo(cand, est, excluir=()):
    """Primeira mensagem no grupo: o que vai chegar + os melhores de agora + promoções atuais."""
    tok, _ = _tg_cfg()
    nome = "o bot"
    try:
        import requests
        nome = "@" + requests.get(f"https://api.telegram.org/bot{tok}/getMe", timeout=20).json()["result"]["username"]
    except Exception:
        pass
    telegram("👋 <b>Olá a todos!</b> Sou o radar de casas para o Erasmus em Cracóvia (março–julho).\n"
             "Aqui vão chegar:\n"
             "💚 quartos novos <b>verdes</b> (excelentes) e 💙 <b>azuis</b> (muito interessantes)\n"
             "📉 descidas de preço desses quartos\n"
             "🎁 promoções nas residências privadas (ex.: grupos de 4 pessoas)\n\n"
             f"Para eu analisar um post do Facebook ou um link do OLX, reencaminha-o para mim em privado ({esc(nome)}). "
             "Respondo na pesquisa seguinte (até 1 h).", para="grupo")
    melhores = [a for a in cand if a.get("cor") in ("99FF33", "8DB4E2") and a["id"] not in excluir]
    melhores.sort(key=lambda a: (a["cor"] != "99FF33", -a["pontos"]))
    if melhores:
        txt = [f"🏠 <b>Os melhores que já estão no radar</b> ({sum(a['cor'] == '99FF33' for a in melhores)} verdes, "
               f"{sum(a['cor'] == '8DB4E2' for a in melhores)} azuis" + ("; os 8 primeiros):" if len(melhores) > 8 else "):")]
        for a in melhores[:8]:
            bola = "💚" if a["cor"] == "99FF33" else "💙"
            preco = f"{a['total']} zł ({EUR(a['total'])} €)" if a.get("total") else "preço ?"
            txt.append(f"{bola} {a['pontos']} pts · {preco} · PK {a.get('min_pk', '?')} min · "
                       f"{esc(a['titulo'][:55])}\n  {a['url']}")
        telegram("\n".join(txt), para="grupo")
    promos, melhor = [], {}
    for p in est.get("promos", []):                  # uma por residência: a mais explicada
        if PROMO_LIXO.search(p["texto"]) or (OUTRAS_CIDADES.search(p["texto"]) and "krak" not in p["texto"].lower()):
            continue
        if len(p["texto"]) > len(melhor.get(p["residencia"], {}).get("texto", "")):
            melhor[p["residencia"]] = p
    for p in melhor.values():
        promos.append(f"🎁 <b>{esc(p['residencia'])}</b>: “{esc(p['texto'][:160])}”\n  {p['url']}")
    if promos:
        telegram("<b>Promoções atuais nas residências</b>\n" + "\n".join(promos[:6]), para="grupo")
    TG["novo"] = False
