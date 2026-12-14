# -*- coding: utf-8 -*-
"""
Fontes extra do radar (além do OLX): portais polacos, portais de estudantes, Reddit e residências.

Cada fonte devolve anúncios no MESMO formato que o OLX (ver radar_core.normalizar), com a chave
"plataforma" a dizer de onde veio. Assim passam pela mesma análise: preço total, minutos a pé até à PK
e ao Rynek, elétrico, supermercado, contrato, cama, cozinha, alertas e cor.

Se uma fonte falhar (site mudou, bloqueio), as outras continuam e o problema fica no resumo do Telegram.
Para acrescentar uma fonte nova basta juntar uma entrada a PORTAIS.
"""
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

# ----------------------------------------------------------------------------- portais
# urls: páginas de resultados (as mais recentes primeiro, quando o site deixa)
# link: expressão para reconhecer o link de um anúncio na página (plano B se não houver dados JSON)
# moeda: moeda dos preços no site ("PLN" ou "EUR")
# cat: 11 = quarto, 15 = apartamento inteiro para dividir
PORTAIS = [
    {"nome": "Otodom", "moeda": "PLN", "cat": 11,
     "urls": ["https://www.otodom.pl/pl/wyniki/wynajem/pokoj/malopolskie/krakow/krakow/krakow?limit=72&by=LATEST&direction=DESC",
              "https://www.otodom.pl/pl/wyniki/wynajem/pokoj/malopolskie/krakow/krakow/krakow?limit=72&by=LATEST&direction=DESC&page=2"],
     "link": r"/pl/oferta/[\w\-]+"},
    {"nome": "Otodom", "moeda": "PLN", "cat": 15,
     "urls": ["https://www.otodom.pl/pl/wyniki/wynajem/mieszkanie/malopolskie/krakow/krakow/krakow?limit=72"
              "&roomsNumber=%5BTHREE%2CFOUR%5D&priceMax=6200&by=LATEST&direction=DESC"],
     "link": r"/pl/oferta/[\w\-]+"},
    {"nome": "Adresowo", "moeda": "PLN", "cat": 11,
     "urls": ["https://adresowo.pl/pokoje-wynajem/krakow/"],
     "link": r"adresowo\.pl/o/[\w\-]+|/[^\"\s]*pok[^\"\s]*\d{5,}"},
    {"nome": "Morizon", "moeda": "PLN", "cat": 11,
     "urls": ["https://www.morizon.pl/do-wynajecia/pokoje/krakow/?ps%5Bsort%5D=date_desc"],
     "link": r"/oferta/wynajem-pokoju?-[\w\-]+"},
    {"nome": "Nieruchomosci-online", "moeda": "PLN", "cat": 11,
     "urls": ["https://krakow.nieruchomosci-online.pl/szukaj.html?3,pokoj,wynajem,,Krak%C3%B3w"],
     "link": r"https?://krakow\.nieruchomosci-online\.pl/[\w\-,]+/\d+\.html"},
    {"nome": "Domiporta", "moeda": "PLN", "cat": 11,
     "urls": ["https://www.domiporta.pl/pokoj/wynajme/malopolskie/krakow?SortingOrder=InsertionDate"],
     "link": r"/nieruchomosci/[\w\-]+/\d+"},
    {"nome": "HousingAnywhere", "moeda": "EUR", "cat": 11,
     "urls": ["https://housinganywhere.com/s/Krakow--Poland/private-rooms",
              "https://housinganywhere.com/s/Krakow--Poland/shared-rooms",
              "https://housinganywhere.com/s/Krakow--Poland/student-accommodation"],
     "link": r"/room/[\w\-]+/pl/Krakow/[\w\-]+|/[A-Za-z\-]+--Poland/[\w\-]+/\w+"},
    {"nome": "Spotahome", "moeda": "EUR", "cat": 11,
     "urls": ["https://www.spotahome.com/s/krakow/for-rent:rooms?sortBy=publishedAt",
              "https://www.spotahome.com/s/krakow/for-rent:residences"],
     "link": r"/krakow/for-rent:(?:rooms|residences|studios|apartments)/\d+"},
    {"nome": "Uniplaces", "moeda": "EUR", "cat": 11,
     "urls": ["https://www.uniplaces.com/accommodation/krakow"],
     "link": r"/accommodation/krakow/\d+"},
    {"nome": "Erasmusu", "moeda": "EUR", "cat": 11,
     "urls": ["https://erasmusu.com/en/student-housing/krakow/room",
              "https://erasmusu.com/en/student-housing/krakow/room-in-residence"],
     "link": r"/en/student-housing/krakow/(?:room|room-in-residence|studio|flat)/[\w\-]+-\d+"},
    {"nome": "ErasmusPlay", "moeda": "EUR", "cat": 11,
     "urls": ["https://erasmusplay.com/en/krakow/flatshare-in-krakow.html",
              "https://erasmusplay.com/en/krakow/student-residence-in-krakow.html"],
     "link": r"/en/krakow/(?:room|studio|residence|apartment)/[\w\-]+-\d+"},
]

# Reddit: posts recentes de quem oferece ou passa quarto (subarrendamento de Erasmus que saem em fevereiro, etc.)
REDDIT = [
    ("r/krakow", "https://www.reddit.com/r/krakow/search.rss?q=room+OR+pok%C3%B3j+OR+flat+OR+sublet+OR+erasmus+OR+rent"
                 "&restrict_sr=on&sort=new&t=month"),
    ("r/Erasmus", "https://www.reddit.com/r/Erasmus/search.rss?q=krakow+OR+krak%C3%B3w+OR+cracow&restrict_sr=on&sort=new&t=month"),
    ("r/poland", "https://www.reddit.com/r/poland/search.rss?q=krakow+room+OR+krakow+flat+OR+krakow+sublet"
                 "&restrict_sr=on&sort=new&t=month"),
]
OFERECE_RX = re.compile(r"\b(?:room|flat|apartment|studio|pok[oó]j|mieszkanie)\b.*\b(?:available|for rent|to rent|"
                        r"sublet|subletting|take over|replacement|do wynaj[eę]cia|wynajm[eę]|free from|from (?:february|march))"
                        r"|\b(?:looking for (?:a )?(?:roommate|flatmate|replacement|someone to take))", re.I | re.S)
PROCURA_RX = re.compile(r"\b(?:looking for (?:a )?(?:room|flat|apartment|accommodation|place)|szukam|need (?:a )?room)", re.I)

# Residências de estudantes em Cracóvia (preços públicos 2026/27 – a confirmar no site antes de reservar).
# preco_zl = mensal por pessoa, com despesas (as residências privadas incluem tudo).
RESIDENCIAS_DB = [
    {"nome": "Trio Kraków", "tipo": "cama em quarto duplo (twin)", "preco_zl": 1450, "partilhado": True,
     "rua": "Rakowicka 20", "url": "https://triokrakow.pl/",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-3682d9/Akademik-Trio-w-Krakowie/ceny"},
    {"nome": "Trio Kraków", "tipo": "quarto individual Standard", "preco_zl": 2350, "partilhado": False,
     "rua": "Rakowicka 20", "url": "https://triokrakow.pl/",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-3682d9/Akademik-Trio-w-Krakowie/ceny"},
    {"nome": "Za Kolumnami (UKEN)", "tipo": "cama em quarto duplo c/ WC (alunos de outras universidades)", "preco_zl": 1200,
     "partilhado": True, "rua": "Armii Krajowej 9", "url": "https://zakolumnami.uken.krakow.pl/en/main-page/",
     "fonte_preco": "https://zaulek.uken.krakow.pl/wp-content/uploads/sites/4/2026/06/RO2026Z002-Oplaty-za-DS-2026_2027.pdf",
     "nota": "residência pública da UKEN; para estrangeiros há uma ordem própria – escrever para zakolumnami@uken.krakow.pl"},
    {"nome": "PK – Dom Studencki Balon", "tipo": "cama em quarto duplo", "preco_zl": 800, "partilhado": True,
     "rua": "Skarżyńskiego 9", "url": "https://akademiki.pk.edu.pl/en",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-9de550/Akademiki-Politechniki-Krakowskiej-im-Tadeusza-Kosciuszki/ID-93e849/Dom-Studencki-nr-4-Balon/ceny",
     "nota": "residência da PK; pedido pela candidatura Erasmus (prazo do semestre de verão: 20/11) – escrever para erasmus@pk.edu.pl"},
    {"nome": "PK – Dom Studencki Leon", "tipo": "cama em quarto duplo", "preco_zl": 800, "partilhado": True,
     "rua": "Skarżyńskiego 5", "url": "https://akademiki.pk.edu.pl/en",
     "fonte_preco": "https://erasmus.pk.edu.pl/incoming-students/accommodation",
     "nota": "preço estimado igual ao Balon – confirmar com erasmus@pk.edu.pl"},
    {"nome": "SHED Co-living", "tipo": "cama em estúdio twin Economy", "preco_zl": 1500, "partilhado": True,
     "rua": "Aleja 3 Maja 51", "url": "https://shedcoliving.com/krakow/pl/",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-44123d/Akademik-SHED-Co-living-Krakow/ceny"},
    {"nome": "SHED Co-living", "tipo": "estúdio individual Compact", "preco_zl": 2750, "partilhado": False,
     "rua": "Aleja 3 Maja 51", "url": "https://shedcoliving.com/krakow/pl/",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-44123d/Akademik-SHED-Co-living-Krakow/ceny"},
    {"nome": "Student Depot", "tipo": "cama em quarto duplo (Duo Vibes)", "preco_zl": 1800, "partilhado": True,
     "rua": "Aleja Pokoju 1", "url": "https://studentdepot.pl/en/our-dormitories/dormitory-krakow",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-b1500c/Akademik-Student-Depot-w-Krakowie/ceny"},
    {"nome": "Student Depot", "tipo": "quarto individual (Solo Vibes Basic)", "preco_zl": 2550, "partilhado": False,
     "rua": "Aleja Pokoju 1", "url": "https://studentdepot.pl/en/our-dormitories/dormitory-krakow",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-b1500c/Akademik-Student-Depot-w-Krakowie/ceny"},
    {"nome": "StudentSpace (29 Listopada)", "tipo": "cama em quarto twin", "preco_zl": 1900, "partilhado": True,
     "rua": "Aleja 29 Listopada 98", "url": "https://www.studentspace.pl/akademiki-krakow",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-7bb455/Akademiki-StudentSpace-w-Krakowie/ceny"},
    {"nome": "StudentSpace (Wita Stwosza)", "tipo": "cama em quarto twin", "preco_zl": 1950, "partilhado": True,
     "rua": "Wita Stwosza 16", "url": "https://www.studentspace.pl/akademiki-krakow",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-7bb455/Akademiki-StudentSpace-w-Krakowie/ceny"},
    {"nome": "StudentSpace (Wita Stwosza)", "tipo": "quarto individual", "preco_zl": 2590, "partilhado": False,
     "rua": "Wita Stwosza 16", "url": "https://www.studentspace.pl/akademiki-krakow",
     "fonte_preco": "https://www.otouczelnie.pl/akademik/ID-7bb455/Akademiki-StudentSpace-w-Krakowie/ceny"},
    {"nome": "Basecamp by Xior", "tipo": "quarto individual em apartamento de 4", "preco_zl": 2100, "partilhado": False,
     "rua": "Romanowicza 4", "url": "https://www.basecampstudent.com/",
     "fonte_preco": "https://www.basecampstudent.com/",
     "nota": "oferta de grupo de 4: meio mês grátis para março–junho (krakow@xior.eu)"},
]

MAX_DETALHES = 15          # páginas de anúncio novas a abrir por fonte e por pesquisa
TEMPO_MAX_FONTE = 75       # segundos por fonte
TEMPO_MAX_TOTAL = 12 * 60  # todas as fontes extra juntas (a pesquisa na nuvem tem 45 min no total)


# ----------------------------------------------------------------------------- utilidades
def _txt(h):
    h = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", h or "")
    h = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", h)
    return re.sub(r"[ \t\r\f\v]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()


def _num(x):
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, dict):
        for k in ("value", "amount", "price", "total", "monthly", "min", "from"):
            if k in x:
                v = _num(x[k])
                if v:
                    return v
        return None
    m = re.search(r"\d[\d\s.,]*", str(x))
    if not m:
        return None
    s = re.sub(r"\s", "", m.group(0))
    if re.search(r"[.,]\d{2}$", s):
        s = s[:-3]
    s = s.replace(".", "").replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def blobs_json(h):
    """Todos os blocos de dados JSON de uma página (Next.js, JSON-LD, estados iniciais)."""
    out = []
    for m in re.finditer(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', h, re.S):
        out.append(m.group(1))
    for m in re.finditer(r'<script[^>]+type="application/(?:ld\+)?json"[^>]*>(.*?)</script>', h, re.S):
        out.append(m.group(1))
    for m in re.finditer(r"window\.(?:__INITIAL_STATE__|__PRELOADED_STATE__|__APOLLO_STATE__|__STATE__|__DATA__)\s*=\s*(\{.*?\})\s*;?\s*</script>",
                         h, re.S):
        out.append(m.group(1))
    res = []
    for b in out:
        try:
            res.append(json.loads(html.unescape(b.strip())))
        except Exception:
            try:
                res.append(json.loads(b.strip()))
            except Exception:
                pass
    return res


def _andar(o, profund=0):
    if profund > 14:
        return
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _andar(v, profund + 1)
    elif isinstance(o, list):
        for v in o:
            yield from _andar(v, profund + 1)


K_TIT = ("title", "name", "headline", "listingTitle")
K_PRECO = ("totalPrice", "price", "rent", "rentPrice", "monthlyPrice", "priceMonthly", "monthlyRent", "pricePerMonth",
           "minPrice", "priceFrom", "offers")
K_LINK = ("url", "href", "link", "permalink", "canonicalUrl", "slug", "path")


def _primeiro(d, ks):
    for k in ks:
        if d.get(k) not in (None, "", [], {}):
            return k, d[k]
    return None, None


def _preco_de(d):
    k, v = _primeiro(d, K_PRECO)
    if k == "offers":
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("price") or v.get("lowPrice") or (v.get("priceSpecification") or {}).get("price")
    n = _num(v)
    return n if n and 80 <= n <= 20000 else None


def _fotos_de(d):
    fotos = []
    for k in ("images", "photos", "pictures", "gallery", "image", "thumbnail", "mainImage", "coverImage"):
        v = d.get(k)
        if isinstance(v, str):
            fotos.append(v)
        elif isinstance(v, dict):
            fotos.append(v.get("large") or v.get("medium") or v.get("url") or v.get("src") or "")
        elif isinstance(v, list):
            for x in v[:6]:
                if isinstance(x, str):
                    fotos.append(x)
                elif isinstance(x, dict):
                    fotos.append(x.get("large") or x.get("medium") or x.get("url") or x.get("src") or x.get("link") or "")
    return [f for f in fotos if isinstance(f, str) and f.startswith("http")][:6]


def _coord_de(d):
    for o in _andar(d, 10):
        la = o.get("latitude", o.get("lat"))
        lo = o.get("longitude", o.get("lon", o.get("lng")))
        try:
            la, lo = float(la), float(lo)
            if 49.9 < la < 50.2 and 19.7 < lo < 20.2:
                return la, lo
        except (TypeError, ValueError):
            continue
    return None, None


def _morada_de(d):
    partes = []
    for o in _andar(d, 8):
        for k in ("street", "streetAddress", "address1", "streetName"):
            v = o.get(k)
            if isinstance(v, dict):
                v = " ".join(str(x) for x in (v.get("name"), v.get("number")) if x)
            if isinstance(v, str) and 3 <= len(v) <= 80:
                partes.append(v)
        if partes:
            break
    return partes[0] if partes else ""


QUARTOS_PAL = {"ONE": "one", "TWO": "two", "THREE": "three", "FOUR": "four", "FIVE": "five", "1": "one", "2": "two",
               "3": "three", "4": "four", "5": "five"}


def _quartos_de(d):
    for k in ("roomsNumber", "rooms", "numberOfRooms", "roomCount", "bedrooms"):
        v = d.get(k)
        if isinstance(v, dict):
            v = v.get("value")
        if v is not None and not isinstance(v, (list, dict)):
            return QUARTOS_PAL.get(str(v).upper().replace("_", ""))
    return None


def anuncios_de_json(blobs, base, link_rx):
    """Procura em qualquer JSON objetos com cara de anúncio: título + preço + link/id."""
    vistos = {}
    for b in blobs:
        for d in _andar(b):
            _, tit = _primeiro(d, K_TIT)
            if not isinstance(tit, str) or not (5 <= len(tit) <= 200):
                continue
            preco = _preco_de(d)
            if not preco:
                continue
            kl, link = _primeiro(d, K_LINK)
            if isinstance(link, dict):
                link = link.get("href") or link.get("url")
            if not isinstance(link, str):
                continue
            if kl == "slug" and not link.startswith(("/", "http")):
                link = "/pl/oferta/" + link if "otodom" in base else "/" + link
            url = urljoin(base, link)
            if urlparse(url).netloc and urlparse(base).netloc.split(".")[-2] not in urlparse(url).netloc:
                continue
            if link_rx and not re.search(link_rx, url) and kl != "slug":
                continue
            la, lo = _coord_de(d)
            desc = d.get("description") or d.get("shortDescription") or ""
            bruto = json.dumps(d, ensure_ascii=False)[:3000]
            moeda = "PLN" if re.search(r'"PLN"|zł|"pln"', bruto) else ("EUR" if re.search(r'"EUR"|€', bruto) else None)
            vistos[url] = {"url": url, "titulo": tit.strip(), "preco": preco, "descricao": _txt(desc) if isinstance(desc, str) else "",
                           "fotos": _fotos_de(d), "lat": la, "lon": lo, "morada": _morada_de(d),
                           "pid": str(d.get("id") or d.get("listingId") or d.get("externalId") or ""),
                           "quartos": _quartos_de(d), "moeda": moeda}
    return list(vistos.values())


def detalhe(s, url, moeda):
    """Abre a página do anúncio e tira título, descrição, preço, fotos e coordenadas."""
    r = s.get(url, timeout=25)
    if not (200 <= r.status_code < 400):
        return None
    h = r.text
    meta = lambda p: (re.search(rf'<meta[^>]+(?:property|name)="{p}"[^>]+content="([^"]*)"', h) or
                      re.search(rf'<meta[^>]+content="([^"]*)"[^>]+(?:property|name)="{p}"', h))
    tit = meta("og:title")
    desc = meta("og:description") or meta("description")
    img = meta("og:image")
    titulo = html.unescape(tit.group(1)) if tit else ""
    if not titulo:          # sites sem og:title (ex.: Erasmusu): usa o <h1> ou o <title> da página
        h1 = re.search(r"(?is)<h1[^>]*>(.*?)</h1>", h)
        tt = re.search(r"(?is)<title[^>]*>(.*?)</title>", h)
        titulo = _txt(h1.group(1)) if h1 else (_txt(tt.group(1)).split(" | ")[0] if tt else "")
        titulo = re.sub(r"\s+", " ", titulo).strip()[:200]
    out = {"titulo": titulo, "descricao": "", "fotos": [img.group(1)] if img else [],
           "preco": None, "lat": None, "lon": None, "morada": ""}
    blobs = blobs_json(h)
    longa = ""
    for b in blobs:
        for d in _andar(b):
            v = d.get("description")
            if isinstance(v, str) and len(v) > len(longa):
                longa = v
            if out["lat"] is None:
                la, lo = _coord_de(d) if any(k in d for k in ("latitude", "lat", "geo", "coordinates", "location")) else (None, None)
                if la:
                    out["lat"], out["lon"] = la, lo
            if not out["preco"] and any(k in d for k in K_PRECO):
                out["preco"] = _preco_de(d)
            if not out["morada"]:
                out["morada"] = _morada_de(d) if any(k in d for k in ("address", "street", "streetAddress")) else ""
            fs = _fotos_de(d)
            if len(fs) > len(out["fotos"]):
                out["fotos"] = fs
    corpo = _txt(re.search(r"(?is)<body.*", h).group(0) if re.search(r"(?is)<body", h) else h)
    out["descricao"] = _txt(longa) if len(longa) > 60 else (html.unescape(desc.group(1)) if desc else "")
    if len(out["descricao"]) < 200:      # pouca descrição nos dados: junta o texto principal da página
        out["descricao"] = (out["descricao"] + "\n" + corpo[:4000]).strip()
    if not out["preco"]:
        txt = out["titulo"] + " " + corpo[:6000]
        m_zl = re.search(r"(\d[\d\s]{2,5})\s*(?:zł|zl\b|pln)", txt, re.I)
        m_eu = re.search(r"(?:€\s?(\d[\d\s,.]{2,6})|(\d[\d\s,.]{2,6})\s?(?:€|eur\b))", txt, re.I)
        if m_zl and (not m_eu or m_zl.start() < m_eu.start()):
            out["preco"], out["moeda"] = _num(m_zl.group(1)), "PLN"
        elif m_eu:
            out["preco"], out["moeda"] = _num(next(g for g in m_eu.groups() if g)), "EUR"
    return out


def _id_curto(url):
    m = re.findall(r"\d{4,}", url)
    return m[-1] if m else re.sub(r"\W+", "", urlparse(url).path)[-40:]


def _quartos_txt(t):
    m = re.search(r"\b([2-5])[- ]?(?:pokojow\w*|pok\.|rooms?\b|bedrooms?)|\b([2-5])\s*pokoje", t, re.I)
    n = (m.group(1) or m.group(2)) if m else None
    return QUARTOS_PAL.get(n) if n else None


def montar(plat, cat, moeda, cambio, x):
    preco = x.get("preco")
    if preco and (x.get("moeda") or moeda) == "EUR":
        preco = round(preco * cambio)
    pid = x.get("pid") or _id_curto(x["url"])
    desc = x.get("descricao") or ""
    morada = re.sub(r"\s+", " ", x.get("morada") or "").strip(" ,.")
    if morada.lower() in ("kraków", "krakow", "polska", "poland"):
        morada = ""
    return {
        "id": f"{plat.lower()}:{pid}", "url": x["url"], "titulo": (x.get("titulo") or "")[:200], "descricao": desc[:6000],
        "categoria": cat, "preco": int(preco) if preco else None, "czynsz": None, "pref": None,
        "tipo_quarto": "two" if re.search(r"shared room|twin|dwuosobow|2-osobow|miejsce w pokoju|bed in",
                                          (x.get("titulo") or "").lower()) else None,
        "quartos_apto": x.get("quartos") or _quartos_txt(x.get("titulo", "") + " " + desc) if cat == 15 else None, "m2_apto": None, "construcao": None, "mobilado": None, "distrito": "",
        "lat": x.get("lat"), "lon": x.get("lon"), "mapa_exato": False, "fotos": x.get("fotos") or [],
        "conta_id": f"{plat}:{pid}", "conta_nome": f"{plat} · anúncio {pid}", "conta_desde": "", "empresa": None,
        "criado": "", "estado": "active", "plataforma": plat, **({"rua_fixa": morada} if morada else {}),
    }


# ----------------------------------------------------------------------------- recolha
def recolher_portal(s, p, cambio, cache_det, log):
    t0 = time.time()
    itens, codigos = {}, []
    for u in p["urls"]:
        try:
            r = s.get(u, timeout=30)
            codigos.append(r.status_code)
            if not (200 <= r.status_code < 400):
                continue
            h = r.text
            achados = anuncios_de_json(blobs_json(h), u, p["link"])
            for x in achados:
                itens.setdefault(x["url"], x)
            if True:          # plano B: links de anúncios na página (junta-se aos dados JSON)
                for m in re.finditer(r'href="([^"]+)"', h):
                    link = urljoin(u, html.unescape(m.group(1)).split("#")[0])
                    if re.search(p["link"], link) and urlparse(link).netloc.endswith(urlparse(u).netloc.split(".", 1)[-1]):
                        itens.setdefault(link, {"url": link, "titulo": "", "preco": None, "descricao": "", "fotos": []})
        except Exception as e:
            codigos.append(f"erro {type(e).__name__}")
        time.sleep(1.5)
    # completar com a página do anúncio (só os que ainda não conheço)
    abertos = 0
    for url, x in itens.items():
        c = cache_det.get(url)
        if c:
            for k, v in c.items():
                if v and not x.get(k):
                    x[k] = v
            continue
        if abertos >= MAX_DETALHES or time.time() - t0 > TEMPO_MAX_FONTE:
            continue
        precisa = not x.get("preco") or len(x.get("descricao") or "") < 150 or not x.get("titulo")
        if not precisa:
            continue
        try:
            d = detalhe(s, url, p["moeda"])
            abertos += 1
            if d:
                guardar = {k: d[k] for k in ("titulo", "descricao", "preco", "fotos", "lat", "lon", "morada", "moeda") if d.get(k)}
                guardar["descricao"] = (guardar.get("descricao") or "")[:3000]
                cache_det[url] = guardar
                for k, v in guardar.items():
                    if v and (not x.get(k) or (k == "descricao" and len(v) > len(x.get(k) or ""))):
                        x[k] = v
        except Exception:
            pass
        time.sleep(1.2)
    res = {}
    for x in itens.values():
        if not x.get("titulo"):
            continue
        if not x.get("morada") and p["nome"] == "Morizon":     # a rua vem no fim do título
            ult = x["titulo"].rsplit(",", 1)[-1].strip()
            if 3 <= len(ult) <= 40 and ult.lower() not in ("kraków", "krakow"):
                x["morada"] = ult
        a = montar(p["nome"], p["cat"], p["moeda"], cambio, x)
        res[a["id"]] = a
    log(f"{p['nome']} ({'quartos' if p['cat'] == 11 else 'apartamentos'}): {len(res)} anúncios "
        f"(códigos {codigos}, {abertos} páginas abertas).")
    return res, codigos


def reddit_ligado():
    """O Reddit está desligado por agora (ver CRITERIOS["reddit"] em radar/config.py)."""
    try:
        from radar.config import CRITERIOS
        return bool(CRITERIOS.get("reddit"))
    except Exception:
        return False


def recolher_reddit(s, cambio, log):
    res, codigos = {}, []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for nome, url in REDDIT:
        try:
            r = s.get(url, timeout=25, headers={"User-Agent": "radar-casas-cracovia/1.0 (uso pessoal)"})
            codigos.append(r.status_code)
            if not (200 <= r.status_code < 400):
                continue
            raiz = ET.fromstring(r.content)
        except Exception as e:
            codigos.append(f"erro {type(e).__name__}")
            continue
        for e in raiz.findall("a:entry", ns):
            tit = (e.findtext("a:title", "", ns) or "").strip()
            link = (e.find("a:link", ns).get("href") if e.find("a:link", ns) is not None else "")
            corpo = _txt(e.findtext("a:content", "", ns) or "")
            txt = tit + "\n" + corpo
            if not re.search(r"krak|cracow", txt + nome, re.I):
                continue
            if PROCURA_RX.search(tit) and not OFERECE_RX.search(txt):
                continue                           # alguém à procura, não a oferecer
            if not OFERECE_RX.search(txt):
                continue
            m_zl = re.search(r"(\d[\d\s]{2,5})\s*(?:zł|zl|pln)", txt, re.I)
            m_eu = re.search(r"(?:€\s?(\d{3,4})|(\d{3,4})\s?(?:€|eur))", txt, re.I)
            preco = _num(m_zl.group(1)) if m_zl else (_num(next(g for g in m_eu.groups() if g)) * cambio if m_eu else None)
            x = {"url": link, "titulo": tit, "preco": preco if preco and 300 <= preco <= 8000 else None,
                 "descricao": corpo[:4000], "fotos": [], "pid": re.sub(r".*/comments/(\w+)/.*", r"\1", link)}
            a = montar("Reddit", 11, "PLN", cambio, x)
            a["conta_nome"] = f"Reddit {nome} · {a['id']}"
            res[a["id"]] = a
        time.sleep(2)
    log(f"Reddit: {len(res)} posts de quem oferece quarto (códigos {codigos}).")
    return res, codigos


def residencias(cambio):
    """Cada tipo de quarto de cada residência entra como um anúncio (preço com tudo incluído)."""
    res = {}
    for i, r in enumerate(RESIDENCIAS_DB):
        nota = r.get("nota", "")
        chave = re.sub(r"\W+", "", r["nome"].lower())
        a = {
            "id": f"residencia:{chave}:{i}", "url": r["url"],
            "titulo": f"{r['nome']} – {r['tipo']}",
            "descricao": (f"ul. {r['rua']}, Kraków. Residência de estudantes. Wszystkie media w cenie (despesas incluídas). "
                          f"Preço público 2026/27: {r['preco_zl']} zł/mês por pessoa. {nota} Fonte do preço: {r['fonte_preco']}"),
            "categoria": 11, "preco": r["preco_zl"], "czynsz": None, "pref": None,
            "tipo_quarto": "two" if r["partilhado"] else "one", "quartos_apto": None, "m2_apto": None,
            "construcao": None, "mobilado": "yes", "distrito": "", "lat": None, "lon": None, "mapa_exato": False,
            "fotos": [], "conta_id": f"res:{r['nome']}:{i}", "conta_nome": f"{r['nome']} ({r['tipo']})", "conta_desde": "", "empresa": True,
            "criado": "", "estado": "active", "plataforma": "Residência", "residencia": r["nome"], "rua_fixa": r["rua"],
        }
        res[a["id"]] = a
    return res


def recolher_tudo(s, cambio, est, log):
    """Devolve ({id: anuncio}, {plataforma: resumo}) de todas as fontes extra."""
    cache_det = est.setdefault("cache_detalhes", {})
    todos, estado = {}, {}
    t0 = time.time()
    for p in PORTAIS:
        if time.time() - t0 > TEMPO_MAX_TOTAL:
            log(f"{p['nome']}: fica para a próxima pesquisa (tempo esgotado).")
            estado.setdefault(p["nome"], {"n": 0, "codigos": ["sem tempo"]})
            continue
        try:
            r, cods = recolher_portal(s, p, cambio, cache_det, log)
        except Exception as e:
            r, cods = {}, [f"erro {type(e).__name__}"]
        todos.update(r)
        e = estado.setdefault(p["nome"], {"n": 0, "codigos": []})
        e["n"] += len(r)
        e["codigos"] += cods
    r, cods = {}, []
    if reddit_ligado():
        try:
            r, cods = recolher_reddit(s, cambio, log)
        except Exception as e:
            r, cods = {}, [f"erro {type(e).__name__}"]
    todos.update(r)
    if r:                     # o Reddit costuma bloquear servidores da nuvem: nesse caso quem lê o Reddit é o PC
        estado["Reddit"] = {"n": len(r), "codigos": cods}
    r = residencias(cambio)
    todos.update(r)
    estado["Residência"] = {"n": len(r), "codigos": ["lista própria"]}
    # cache de páginas: só as dos anúncios que ainda existem (para não crescer sem fim)
    urls = {a["url"] for a in todos.values()}
    est["cache_detalhes"] = {u: v for u, v in cache_det.items() if u in urls}
    return todos, estado
