# -*- coding: utf-8 -*-
"""Ligação aos sites: cliente HTTP, OLX (API e páginas normais), câmbio do NBP e promoções das residências."""
import html
import json
import re
import time

from .config import AGORA_ISO, API, CRITERIOS, RESIDENCIAS, UA, _int, _ok, log
from .limpeza import R


NAV = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
       "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7", "Upgrade-Insecure-Requests": "1",
       "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"', "sec-ch-ua-mobile": "?0",
       "sec-ch-ua-platform": '"Windows"', "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate",
       "Sec-Fetch-Site": "none", "Sec-Fetch-User": "?1"}
CLIENTE = "requests"


def sessao():
    """O OLX bloqueia programas no acesso por API: uso o curl_cffi (imita o Chrome) se existir."""
    global CLIENTE
    try:
        from curl_cffi import requests as cr
        s = cr.Session(impersonate="chrome")
        s.headers.update({"Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8"})
        CLIENTE = "curl_cffi"
        return s
    except Exception:
        import requests
        s = requests.Session()
        s.headers.update(NAV)
        CLIENTE = "requests"
        return s


# ============================================================================ OLX
def preco_em_zl(valor, moeda):
    """O OLX deixa pôr o preço em euros: converto para zł (o radar trabalha sempre em zł). Outra moeda: sem preço."""
    if valor is None or not moeda or str(moeda).upper() in ("PLN", "ZŁ", "ZL"):
        return valor
    if str(moeda).upper() == "EUR":
        return round(valor * CRITERIOS["cambio"])
    return None


def normalizar(o):
    if "created_time" not in o:
        return normalizar_pagina(o)
    par = {p["key"]: (p.get("value") or {}) for p in o.get("params", [])}
    v = lambda k, c="key": (par.get(k) or {}).get(c) if isinstance(par.get(k), dict) else None
    loc = o.get("location") or {}
    mp = o.get("map") or {}
    u = o.get("user") or {}
    return {
        "id": o["id"], "url": o["url"], "titulo": o.get("title", ""), "descricao": o.get("description", ""),
        "categoria": (o.get("category") or {}).get("id"),
        "preco": preco_em_zl(v("price", "value"), v("price", "currency")), "czynsz": _int(v("rent", "key")), "pref": v("preferences"),
        "tipo_quarto": v("roomsize"), "quartos_apto": v("rooms"), "m2_apto": _int(v("m", "key")),
        "construcao": v("builttype"), "mobilado": v("furniture"),
        "distrito": (loc.get("district") or {}).get("name") or "",
        "lat": mp.get("lat"), "lon": mp.get("lon"), "mapa_exato": bool(mp.get("show_detailed")),
        "fotos": [p.get("link", "") for p in o.get("photos", [])],
        "conta_id": u.get("id"), "conta_nome": u.get("name", ""), "conta_desde": (u.get("created") or "")[:10],
        "empresa": bool(o.get("business")), "criado": (o.get("created_time") or "")[:10],
        "estado": o.get("status", "active"),
    }


def normalizar_pagina(o):
    """Anúncio tirado das páginas normais do OLX (window.__PRERENDERED_STATE__)."""
    par = {p.get("key"): p for p in o.get("params", [])}
    nv = lambda k: (par.get(k) or {}).get("normalizedValue")
    loc = o.get("location") or {}
    mp = o.get("map") or {}
    u = o.get("user") or {}
    fotos = [p if isinstance(p, str) else (p.get("link") or "") for p in o.get("photos", [])]
    return {
        "id": o["id"], "url": o["url"], "titulo": o.get("title", ""), "descricao": o.get("description", ""),
        "categoria": (o.get("category") or {}).get("id"),
        "preco": preco_em_zl(((o.get("price") or {}).get("regularPrice") or {}).get("value"),
                             ((o.get("price") or {}).get("regularPrice") or {}).get("currencyCode") or "PLN"),
        "czynsz": _int(nv("rent")), "pref": nv("preferences"), "tipo_quarto": nv("roomsize"),
        "quartos_apto": nv("rooms"), "m2_apto": _int(nv("m")), "construcao": nv("builttype"), "mobilado": nv("furniture"),
        "distrito": loc.get("districtName") or "",
        "lat": mp.get("lat"), "lon": mp.get("lon"), "mapa_exato": bool(mp.get("show_detailed")),
        "fotos": fotos, "conta_id": u.get("id"), "conta_nome": u.get("name", ""),
        "conta_desde": (u.get("created") or "")[:10], "empresa": bool(o.get("isBusiness")),
        "criado": (o.get("createdTime") or "")[:10], "estado": o.get("status", "active"),
    }


def estado_pagina(texto):
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:[^"\\]|\\.)*")', texto)
    return json.loads(json.loads(m.group(1))) if m else None


PAGINAS = {
    11: "https://www.olx.pl/nieruchomosci/stancje-pokoje/krakow/?search%5Border%5D=created_at%3Adesc",
    15: ("https://www.olx.pl/nieruchomosci/mieszkania/wynajem/krakow/?search%5Bfilter_float_price%3Ato%5D=6200"
         "&search%5Bfilter_enum_rooms%5D%5B0%5D=three&search%5Bfilter_enum_rooms%5D%5B1%5D=four"
         "&search%5Border%5D=created_at%3Adesc"),
}


# categoria -> a última varredura chegou mesmo ao fim da lista, sem erros? (o PC só tira casas do
# Orçamento quando a lista estava completa; uma pesquisa cortada a meio não pode parecer o fim)
VARREDURA_COMPLETA = {}


def varrer_paginas(s, categoria, max_paginas=25):
    """Plano B: lê as páginas normais de resultados do OLX (as que um browser vê)."""
    res, codigo = {}, None
    VARREDURA_COMPLETA[categoria] = False
    for pagina in range(1, max_paginas + 1):
        url = PAGINAS[categoria] + (f"&page={pagina}" if pagina > 1 else "")
        try:
            r = s.get(url, headers=NAV if CLIENTE == "requests" else None, timeout=30)
            codigo = codigo or r.status_code
            st = estado_pagina(r.text) if _ok(r) else None
            ads = (((st or {}).get("listing") or {}).get("listing") or {}).get("ads") or []
        except Exception as e:
            log(f"Página {pagina} do OLX falhou: {e}")
            codigo = codigo or -1
            break
        novos = 0
        for o in ads:
            try:
                a = normalizar_pagina(o)
                novos += a["id"] not in res
                res[a["id"]] = a
            except Exception:
                pass
        if not ads or novos == 0:
            VARREDURA_COMPLETA[categoria] = _ok(r) and st is not None
            break
        time.sleep(1.5)
    log(f"OLX (páginas normais, categoria {categoria}): {len(res)} anúncios, código {codigo}.")
    return res, codigo


def varrer(s, categoria, extra=None, max_ofertas=1000):
    """Devolve {id: anuncio} e o código HTTP do primeiro pedido (para detetar bloqueios)."""
    res, offset, codigo = {}, 0, None
    VARREDURA_COMPLETA[categoria] = False
    while offset < max_ofertas:
        p = {"offset": offset, "limit": 50, "category_id": categoria, "region_id": 4, "city_id": 8959,
             "sort_by": "created_at:desc"}
        p.update(extra or {})
        try:
            r = s.get(API, params=p, timeout=30)
            codigo = codigo or r.status_code
            if not _ok(r) or "json" not in r.headers.get("content-type", ""):
                log(f"OLX respondeu {r.status_code} (categoria {categoria}, offset {offset}).")
                break
            dados = r.json().get("data", [])
        except Exception as e:
            log(f"OLX falhou: {e}")
            codigo = codigo or -1
            break
        if not dados:
            VARREDURA_COMPLETA[categoria] = True     # página vazia = chegou ao fim da lista
            break
        for o in dados:
            try:
                a = normalizar(o)
                res[a["id"]] = a
            except Exception:
                pass
        offset += 50
        time.sleep(1.2)
    if not res:
        log(f"API do OLX recusada (código {codigo}, cliente {CLIENTE}); vou ler as páginas normais.")
        return varrer_paginas(s, categoria)
    return res, codigo


def cambio_do_dia(s):
    """Taxa oficial EUR→PLN do Banco Nacional da Polónia (NBP). Se falhar, fica a do ficheiro."""
    try:
        r = s.get("https://api.nbp.pl/api/exchangerates/rates/a/eur/?format=json", timeout=15)
        v = float(r.json()["rates"][0]["mid"])
        if 3.5 < v < 5.5:
            CRITERIOS["cambio"] = round(v, 4)
            log(f"Câmbio do dia (NBP): 1 € = {v} zł")
    except Exception as e:
        log(f"Câmbio do NBP indisponível ({e}); uso {CRITERIOS['cambio']} zł/€.")


# ============================================================================ residências
PROMO_RX = R(r"promocj|\bpromo\b|rabat|zniżk|gratis|darmow|voucher|free (?:month|rent)|months? (?:of )?(?:rent )?free|"
             r"rent (?:reduced|free)|discount|% ?off|-\s?\d{1,2}\s?%|\d{1,2}\s?% (?:taniej|zniżki|rabatu)|taniej|"
             r"special (?:student )?offer|oferta specjalna|save together|group offer|limited offer")


PROMO_LIXO = re.compile(r"^[^.!?]{0,70}startujemy z promocj\w*!?$", re.I)   # só o título, sem dizer qual é
OUTRAS_CIDADES = re.compile(r"warszaw|wrocław|wroclaw|gdańsk|gdansk|gdyni|łódź|lodz|poznań|poznan|katowic|lublin|"
                            r"szczecin|toruń|torun|rzeszów|rzeszow|białystok|bydgoszcz|olsztyn|opol|kielc", re.I)


def promocoes(s, est):
    novas = []
    vistas = est.setdefault("promos_vistas", {})
    for nome, url in RESIDENCIAS.items():
        try:
            r = s.get(url, timeout=25)
            if not _ok(r):
                continue
            txt = re.sub(r"(?is)<(script|style).*?</\1>", " ", r.text)
            txt = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", txt)))
        except Exception:
            continue
        frases = set()
        for f in re.split(r"(?<=[.!?])\s+", txt):
            if 20 <= len(f) <= 220 and PROMO_RX.search(f) and not PROMO_LIXO.search(f) \
                    and not (OUTRAS_CIDADES.search(f) and "krak" not in f.lower()):
                frases.add(f.strip())
        antigas = set(vistas.get(nome, []))
        for f in sorted(frases - antigas)[:5]:
            novas.append({"residencia": nome, "texto": f, "url": url, "visto": AGORA_ISO})
        # junta às já vistas (uma página que muda por um dia não traz as antigas de volta como novas)
        vistas[nome] = list(dict.fromkeys(list(vistas.get(nome, [])) + sorted(frases - antigas)))[-200:]
        time.sleep(1)
    return novas
