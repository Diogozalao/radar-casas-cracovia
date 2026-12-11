# -*- coding: utf-8 -*-
"""
Radar de quartos em Cracóvia – núcleo (corre na nuvem com GitHub Actions; no PC só se a nuvem falhar)

Em cada execução:
  1. Percorre TODOS os quartos de Cracóvia no OLX (para saber o que continua ativo) e
     apartamentos inteiros com 3+ quartos (para dividir com amigos).
  2. Aplica os critérios do Diogo (ver CRITERIOS) lendo os anúncios em polaco.
  3. Mede minutos a pé até à PK e ao Rynek (OpenStreetMap/OSRM), paragens de elétrico/
     autocarro e supermercados perto (Overpass/OpenStreetMap).
  4. Procura sinais de fachada (fotos repetidas noutras contas, texto copiado, conta nova...).
  5. Procura promoções/ofertas de grupo nas residências privadas.
  6. Guarda tudo em dados/*.json e avisa no Telegram.

Uso:  python radar_core.py              (pasta dados/ – nuvem)
      python radar_core.py --local      (pasta local/ – modo de reserva no PC)
      python radar_core.py --teste-telegram
"""
import datetime as dt
import html
import json
import math
import os
import re
import sys
import time
import traceback

# =============================== CRITÉRIOS ====================================
CRITERIOS = {
    "cambio": 4.40,               # zł por 1 €
    "max_eur": 350,               # total/mês com despesas (máximo absoluto)
    "ideal_eur": (275, 325),      # intervalo ideal
    "min_a_pe_ideal": 20,         # minutos a pé até à PK e até ao Rynek (verde)
    "min_a_pe_azul": 25,          # azul: até 25 min
    "min_a_pe_aceitavel": 35,     # acima disto só entra se houver elétrico perto e ≤ 50 min
    "min_a_pe_max": 50,
    "tram_perto_m": 450,          # paragem de elétrico "perto"
    "bus_perto_m": 300,
    "loja_perto_m": 500,          # supermercado / mercearia
    "quarto_min_m2": 9,
    "max_pessoas": 5,             # 6 aceitável se 2 casas de banho
    "pontos_alerta": 60,          # pontuação mínima para avisar no Telegram
    "max_alertas_por_execucao": 15,
    # cores que geram mensagem no Telegram quando aparece uma casa nova (verde, azul e cinzento claro)
    "cores_avisar": ("99FF33", "8DB4E2", "D9D9D9"),
    "fontes_extra": True,         # Otodom, Gratka, Morizon, HousingAnywhere, Spotahome, Uniplaces, Erasmusu, Reddit, residências...
    "horas_silenciosas": (0, 8),  # notificações sem som entre estas horas (Lisboa)
}
PK = (50.07143, 19.94328)        # Politechnika Krakowska, Warszawska 24
RYNEK = (50.06170, 19.93731)     # Rynek Główny
BBOX = (49.98, 19.80, 50.12, 20.10)
DISTRITOS = {  # bairros de Cracóvia aceites (os outros ficam muito longe)
    "Stare Miasto", "Krowodrza", "Grzegórzki", "Prądnik Biały", "Prądnik Czerwony",
    "Bronowice", "Czyżyny", "Podgórze", "Zwierzyniec", "Dębniki",
}
RESIDENCIAS = {  # páginas onde procurar promoções / ofertas de grupo
    "Basecamp": "https://www.basecampstudent.com/",
    "Basecamp – oferta de grupo (4 pessoas)": "https://www.basecampstudent.com/?p=42362",
    "StudentSpace": "https://studentspace.pl/",
    "Trio Kraków": "https://triokrakow.pl/",
    "Student Depot": "https://studentdepot.pl/",
    "SHED Co-living": "https://shedcoliving.com/krakow/pl/",
    "Za Kolumnami (UKEN)": "https://zakolumnami.uken.krakow.pl/en/main-page/",
    "myerasmus.pl": "https://www.myerasmus.pl/",
}
# ==============================================================================

PASTA = os.path.dirname(os.path.abspath(__file__))
LOCAL = "--local" in sys.argv
DADOS = os.path.join(PASTA, "local" if LOCAL else "dados")
os.makedirs(DADOS, exist_ok=True)
F_ESTADO = os.path.join(DADOS, "estado.json")        # memória interna
F_RADAR = os.path.join(DADOS, "radar.json")          # candidatos (lido pelo PC)
F_OFERTAS = os.path.join(DADOS, "ofertas.json")      # todos os quartos ativos (para o estado da tua tabela)
F_EXEC = os.path.join(DADOS, "execucao.json")        # resultado da última execução
F_OSM = os.path.join(DADOS, "osm.json")              # supermercados e paragens (cache semanal)
F_GEO = os.path.join(DADOS, "geocodificacao.json")   # moradas → coordenadas (cache)
F_LOG = os.path.join(DADOS, "radar_log.txt") if LOCAL else None   # na nuvem o registo fica nos logs do GitHub Actions

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
UA_OSM = "radar-casas-cracovia/1.0 (estudante Erasmus; uso pessoal)"
API = "https://www.olx.pl/api/v1/offers/"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
OSRM = "https://routing.openstreetmap.de/routed-foot/table/v1/driving/"   # servidor só com perfil a pé
NOMINATIM = "https://nominatim.openstreetmap.org/search"

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Europe/Lisbon")
except Exception:  # pragma: no cover
    TZ = None
AGORA = dt.datetime.now(TZ) if TZ else dt.datetime.now()
AGORA_ISO = AGORA.strftime("%Y-%m-%dT%H:%M")
EUR = lambda zl: round(zl / CRITERIOS["cambio"])


def log(msg):
    linha = f"[{AGORA:%Y-%m-%d %H:%M}] {msg}"
    print(linha, flush=True)
    if not F_LOG:
        return
    try:
        with open(F_LOG, "a", encoding="utf-8") as f:
            f.write(linha + "\n")
        if os.path.getsize(F_LOG) > 1_500_000:
            with open(F_LOG, encoding="utf-8") as f:
                resto = f.readlines()[-2000:]
            with open(F_LOG, "w", encoding="utf-8") as f:
                f.writelines(resto)
    except OSError:
        pass


def ler_json(p, padrao):
    try:
        with open(p, encoding="utf-8-sig") as f:   # aceita ficheiros com BOM (PowerShell)
            return json.load(f)
    except Exception:
        return padrao


def gravar_json(p, obj, compacto=False):
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        if compacto:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        else:
            json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, p)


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


def _ok(r):
    return r is not None and 200 <= r.status_code < 400


def haversine(a, b):
    R = 6371000
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


# ============================================================================ OLX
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
        "preco": v("price", "value"), "czynsz": _int(v("rent", "key")), "pref": v("preferences"),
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
        "preco": ((o.get("price") or {}).get("regularPrice") or {}).get("value"),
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


def varrer_paginas(s, categoria, max_paginas=25):
    """Plano B: lê as páginas normais de resultados do OLX (as que um browser vê)."""
    res, codigo = {}, None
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
            break
        time.sleep(1.5)
    log(f"OLX (páginas normais, categoria {categoria}): {len(res)} anúncios, código {codigo}.")
    return res, codigo


def _int(x):
    try:
        return int(str(x).replace(" ", ""))
    except Exception:
        return None


def varrer(s, categoria, extra=None, max_ofertas=1000):
    """Devolve {id: anuncio} e o código HTTP do primeiro pedido (para detetar bloqueios)."""
    res, offset, codigo = {}, 0, None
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


# ============================================================================ texto
def limpar(t):
    t = re.sub(r"<br\s*/?>", "\n", t or "")
    return html.unescape(re.sub(r"<[^>]+>", " ", t))


NUM = r"(\d[\d\s]{1,5})\s*(?:zł|zl|pln)"
R = lambda p: re.compile(p, re.I)
RX = {
    "total": R(r"(?:łącznie|razem|w sumie|całość|calosc|łączny koszt|wszystko|z mediami|\ball\b|\btotal)"
               r"(?:(?!kaucj|deposit|depozyt|zwrotn)\D){0,40}?" + NUM),
    "total2": R(r"(\d[\d\s]{2,5})\s*(?:zł|zl|pln)?\s*(?:za\s+)?(?:\ball\b|całość|calosc|z mediami|ze wszystkim)"),
    "media": R(r"(?:media|opłat[ay]? stał|oplaty|opłaty|czynsz administracyjny|rachunki|utilities|bills)"
               r"(?:(?!kaucj|deposit|depozyt|zwrotn|czynsz najmu)\D){0,40}?" + NUM),
    "media2": R(r"\+\s*(\d{2,3})\s*(?:zł|zl|pln)?\s*(?:stał\w*\s+)?(?:media|mediów|opłat|oplat|za media|rachunk|utilities)"),
    "incl": R(r"całość|calosc|z mediami|wszystko w cenie|media w cenie|ze wszystkimi|all inclusive|\bALL\b|wliczone|niezależnie od zużycia|bills included"),
    "kaucja": R(r"(?:kaucj\w*|deposit)\D{0,40}?" + NUM),
    "curto": R(r"kilka miesi|krótk\w* okres|krótkotermin|krotkotermin|semestr|erasmus|od marca|od 1\.03|od 01\.03|"
               r"do (?:końca )?czerwca|do 30\.06|na 4 mies|na pół roku|elastyczn|do negocjacji|do uzgodnienia|"
               r"miesięczn\w* wypowiedz|1-dno miesi|minimum (?:1|2|3|4) mies|short[- ]term|min\.? 1 mies"),
    "longo": R(r"(?:umow\w*|contract)[^.\n]{0,40}(?:12 mies|na rok|roczn|31\.0[89]|30\.09|do końca września|12-month|"
               r"na (?:[6-9]|1[0-2])(?:\s*-\s*\d{1,2})? mies)|"
               r"min(?:imum|imaln\w*|\.)?\s*(?:okres\w*\s*)?(?:najmu\s*|wynajmu\s*)?(?:[6-9]|1[0-2])\s*mies|"
               r"minimum (?:pół roku|rok)|na minimum rok|(?:tylko|wyłącznie|jedynie) (?:na )?długotermin|"
               r"long[- ]term only|minimum (?:6|12) months|od (?:października|września|1\.10|01\.10)"),
    "prefere_longo": R(r"długoterminow|na dłużej|na dłuższy okres|long[- ]term"),
    "marco": R(r"od marca|od 1\.03|od 01\.03|od 1 marca|from march|od 1 lutego|od lutego"),
    "reservado": R(r"rezerwacj|zarezerwowan|wynajęty|wynajety|nieaktualn"),
    "taxa": R(r"prowizj\w*[^.\n]{0,20}\d|opłat\w* (?:pośrednicz|dla agencji|agencyjn)|agency fee"),
    "sem_taxa": R(r"bez prowizji|no (?:agency )?(?:fee|commission)"),
    "suspeito": R(r"whats ?app|telegram|western union|zaliczk\w*.{0,30}(?:przed|bez ogl)|przelew\w*.{0,30}przed|"
                  r"jestem za granic|przebywam za granic|klucze (?:wyśl|prześl)|napisz (?:na )?(?:e-?mail|maila)"),
    # critérios do Diogo
    "sofa": R(r"sofa|kanap|wersalk|rozkładan\w+ (?:fotel|łóżk)|couch|sofa bed"),
    "cama": R(r"łóżk|łoz?ko|lozko|bed\b|materac"),
    "cama_larga": R(r"łóżk\w* (?:podwójn|dwuosobow|małżeńsk)|(?:120|140|160|180)\s?(?:x|na)\s?200|double bed|queen|king"),
    "cama_estreita": R(r"\b80\s?(?:x|na)\s?(?:190|200)|łóżk\w* piętrow|bunk bed|polówk|leżank"),
    "m2": R(r"(\d{1,2}(?:[.,]\d{1,2})?)\s?(?:m2|m²|mkw|m\.kw|metr\w* kw)"),
    "cozinha_neg": R(r"bez kuchni|brak kuchni|aneks\w* kuchenn\w* w pokoju|kuchnia (?:tylko )?w pokoju|no kitchen"),
    "cozinha": R(r"kuchni|kuchen|aneks kuchen|kitchen"),
    "electro": R(r"płyt\w* (?:indukc|gazow|elektr|ceramic)|kuchenk|piekarnik|lodówk|mikrofal|zmywark|czajnik|oven|fridge|microwave|stove"),
    "quente": R(r"ogrzewanie miejskie|ciepło miejskie|ciepl\w* miejsk|mpec|ocieplon|termomoderniz|nowe okna|plastikowe okna|"
                r"nowe budownictwo|nowy blok|nowym osiedlu|nowej inwestycji|nowym budynku|apartamentowiec|rok budowy 20[12]\d|202[0-6] r|"
                r"pompa ciepła|ogrzewanie podłogowe|central heating"),
    "frio": R(r"ogrzewanie (?:elektryczne|gazowe)[^.\n]{0,30}(?:zużyci|osobno|dodatkow)|piec kaflow|piecyk|kominek jako|"
              r"grzejnik\w* elektryczn|ogrzewanie (?:wg|według|wedlug) zużycia|ogrzewanie dodatkowo|kozą|piec węglow"),
    "kamienica": R(r"kamienic|tenement"),
    "media_variaveis": R(r"(?:media|opłaty|rachunki)[^.\n]{0,25}(?:wg|według|wedlug|zależ\w* od) zużycia|plus media|\+ media\b"),
    "pessoas": R(r"(\d)\s*(?:osob\w*|osób|lokator\w*|współlokator\w*)\s*(?:w mieszkaniu|mieszka)|"
                 r"(\d)[- ]?osobow\w*\s+mieszkani"),
    "quartos_texto": R(r"(\d)[- ]?pokojow"),
    "duas_wc": R(r"(?:2|dwie) łazienk|dwie toalety|2 toalety|dodatkowe wc|osobne wc|osobna toaleta"),
    "passagem": R(r"(?<!nie)przechodni"),
    "fechadura": R(r"zamykan\w* na klucz|z zamkiem|lockable"),
    "lavar": R(r"pralk|washing machine"),
    "internet": R(r"internet|wi-?fi|światłowód|swiatlowod"),
    "festas": R(r"zakaz (?:organizowania )?imprez|bez imprez|nie wolno (?:robić |organizować )?imprez|imprezy (?:są )?zabronione|no parties"),
    "estudantes": R(r"student"),
    "so_mulheres": R(r"tylko dla (?:kobiet|pań|pani|dziewczyn|studentek)|wyłącznie dla (?:kobiet|pań|pani|dziewczyn|studentek)|"
                     r"dla (?:studentki|pani|dziewczyny)\b|only (?:for )?(?:females?|girls|women|ladies)|(?:female|girls?|women) only"),
}


def numero(txt):
    return _int(re.sub(r"\s", "", txt))


NUM_PL = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "jedn": 1, "dwi": 2, "dwa": 2, "dwó": 2, "trzy": 3, "trzech": 3,
          "czter": 4, "pię": 5, "two": 2, "three": 3, "four": 4}
_NUM = r"(\d|jedn\w*|dwie|dwa|dwóch|trzy|trzech|czter\w*|pięć|two|three|four)"
RX_SYPIALNIE = re.compile(_NUM + r"\s+(?:oddzieln\w+\s+|osobn\w+\s+|niezależn\w+\s+|separate\s+)?"
                          r"(?:sypialn\w*|bedrooms?|pokoje? (?:do spania|sypialn\w*))", re.I)
RX_NIEZALEZNE = re.compile(_NUM + r"\s+(?:niezależn|oddzieln|osobn|nieprzechodni)\w*\s+pok", re.I)
RX_SALON = re.compile(r"salon|pok[oó]j\w* dzienn|living ?room|pokój z aneksem|pokoju z aneksem|"
                      r"pok[oó]j\w* (?:połączon\w* )?z kuchni|połączon\w* z (?:aneksem|kuchnią)|"
                      r"aneks\w* kuchenn\w* w (?:salonie|pokoju)", re.I)


RX_SEM_SALON = re.compile(r"bez salonu|nie ma salonu|wszystkie pokoje (?:są )?(?:niezależne|oddzielne|sypialne)|"
                          r"każdy pokój (?:jest )?(?:zamykany|niezależny|oddzielny)", re.I)
RX_OFERECE = re.compile(_NUM + r"\s+(?:woln\w+|dostępn\w+|ostatni\w*)?\s*pok(?:oje|oi)\b(?!\w*\s*(?:mieszk|w mieszk))"
                        r"(?=[^.\n]{0,30}(?:do wynaj|wolne|dostępne|od marca|od zaraz))", re.I)


def info_quartos(a, t):
    """Quantos quartos te oferecem e quantos quartos (de dormir) tem a casa: '1 de 3', '3 de 3 (casa inteira)'."""
    if a.get("categoria") == 15:
        n = a.get("n_quartos") or 0
        incerto = "por segurança" in (a.get("total_base") or "")
        a["quartos_oferecidos"], a["quartos_total"] = n, n
        txt = f"{n} de {n} (casa inteira)" if n else "casa inteira (? quartos)"
        if incerto:
            txt += f" – talvez {n + 1}: confirma se há sala"
        a["quartos_txt"] = txt
        return
    m = RX_OFERECE.search(t)
    of = _num_pl(m.group(1)) if m else None
    of = of if of and 1 < of <= 4 else 1
    total, incerto = None, False
    if a.get("quartos_casa"):                         # "3-pokojowe" também conta a sala
        total, nota = quartos_reais(t, a["quartos_casa"])
        incerto = "por segurança" in nota
        if incerto:
            total = a["quartos_casa"] - 1
    elif a.get("pessoas"):
        total = a["pessoas"]
    if total and total < of:
        total = of
    a["quartos_oferecidos"], a["quartos_total"] = of, total
    txt = f"{of} de {total}" if total else f"{of} de ? (anúncio não diz)"
    if a.get("tipo_quarto") == "two":
        txt = "cama em quarto duplo" + (f" (casa com {total} quartos)" if total else "")
    elif incerto:
        txt += f" (ou {of} de {total + 1} se não houver sala)"
    a["quartos_txt"] = txt


def _num_pl(x):
    x = x.lower()
    return next((v for k, v in NUM_PL.items() if x.startswith(k)), None)


def quartos_reais(t, q):
    """O OLX conta a sala como 'pokój': um '3 pokoje' é muitas vezes sala + 2 quartos."""
    if q <= 1:
        return q, ""
    for rx in (RX_SYPIALNIE, RX_NIEZALEZNE):
        for m in rx.finditer(t):
            n = _num_pl(m.group(1))
            if n and 1 <= n <= q:
                return n, ("" if n == q else f" (o anúncio diz {n} quartos; os outros 'pokoje' são sala)")
    if RX_SEM_SALON.search(t):
        return q, ""
    if RX_SALON.search(t):
        return q - 1, f" (o OLX diz {q} pokoje, mas um é a sala)"
    return q - 1, f" (o OLX diz {q} pokoje; contei 1 como sala por segurança – se não houver sala, fica mais barato)"


def analisar(a):
    t = limpar(a["titulo"] + "\n" + a["descricao"])
    tl = t.lower()
    preco = a["preco"] or 0
    incl = bool(RX["incl"].search(t))
    # despesas e total
    media = None
    for m in list(RX["media2"].finditer(t)) + list(RX["media"].finditer(t)):
        v = numero(m.group(1))
        if v and 30 <= v <= 900 and v != preco:
            media = v
            break
    total = base = None
    for m in list(RX["total2"].finditer(t)) + list(RX["total"].finditer(t)):
        v = numero(m.group(1))
        if v and (preco < v <= preco + 1000 or (v == preco and incl)):
            total, base = v, "o anúncio diz"
            break
    if a.get("categoria") == 15:          # apartamento inteiro: dividir pelos quartos
        q = {"one": 1, "two": 2, "three": 3, "four": 4}.get(a.get("quartos_apto") or "", 0)
        if q == 0 and a.get("quartos_apto"):
            q = 5
        q_olx = q
        q, nota_q = quartos_reais(t, q)
        a["n_quartos"], a["n_quartos_olx"] = q, q_olx
        media_apto = media or 150 * max(q, 1)
        total_apto = preco + (a.get("czynsz") or 0) + media_apto
        total, base = round(total_apto / max(q, 1)), f"apartamento {total_apto} zł ÷ {q} pessoas" + nota_q
    elif total is None:
        if incl:
            total, base = preco, "tudo incluído"
        elif media:
            total, base = preco + media, "renda + despesas"
        else:
            total, base = preco + 300, "despesas estimadas em 300 zł"
    kau = RX["kaucja"].search(t)
    m2s = [float(x.replace(",", ".")) for x in RX["m2"].findall(t)]
    quarto_m2 = next((x for x in m2s if 5 <= x <= 35), None) if a.get("categoria") != 15 else None
    pess = RX["pessoas"].search(tl)
    qtxt = RX["quartos_texto"].search(tl)
    tem_cama = bool(RX["cama"].search(tl))
    sofa = bool(RX["sofa"].search(tl))
    electro = len(set(m.group(0)[:5] for m in RX["electro"].finditer(tl)))
    g = lambda k: (RX[k].search(t).group(0) if RX[k].search(t) else "")
    a.update(
        total=total, total_base=base, media=media, incl=incl,
        kaucja=numero(kau.group(1)) if kau else None,
        curto=g("curto"), longo=g("longo"), marco=bool(RX["marco"].search(t)),
        prefere_longo=bool(RX["prefere_longo"].search(t)),
        reservado=bool(RX["reservado"].search(a["titulo"])),
        taxa_agencia=bool(RX["taxa"].search(t)) and not RX["sem_taxa"].search(t),
        suspeito=g("suspeito"),
        so_mulheres=bool(RX["so_mulheres"].search(t)),
        cama=("larga" if RX["cama_larga"].search(tl) else "estreita/beliche" if RX["cama_estreita"].search(tl)
              else "sofá-cama" if (sofa and not tem_cama) else "cama" if tem_cama else "não diz"),
        quarto_m2=quarto_m2,
        cozinha=("má" if RX["cozinha_neg"].search(tl) else "equipada" if electro >= 2 else
                 "tem cozinha" if RX["cozinha"].search(tl) else "não diz"),
        aquecimento=("bom" if RX["quente"].search(tl) else "risco" if RX["frio"].search(tl) else
                     "prédio antigo" if RX["kamienica"].search(tl) or a.get("construcao") == "kamienica" else "não diz"),
        media_variaveis=bool(RX["media_variaveis"].search(tl)) and not incl,
        pessoas=_int(pess.group(1) or pess.group(2)) if pess else None,
        quartos_casa=_int(qtxt.group(1)) if qtxt else None,
        duas_wc=bool(RX["duas_wc"].search(tl)),
        passagem=bool(RX["passagem"].search(tl)),
        fechadura=bool(RX["fechadura"].search(tl)), lavar=bool(RX["lavar"].search(tl)),
        internet=bool(RX["internet"].search(tl)), festas=g("festas"),
        assinatura=re.sub(r"\W+", "", tl)[:160],
        rua=extrair_rua(a["titulo"], t),
    )
    info_quartos(a, tl)
    return a


RUA_RX = re.compile(
    r"(?:\bul\b\.?|\bulica|\bulicy|\bal\.|\baleja|\balei|\bos\.|\bosiedle|\bpl\.|\bplac[u]?|\bprzy)\s*"
    r"((?:[A-ZŁŚŻŹĆÓĘĄŃ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ\.\-]+[ \t]?){1,3}?)\s*(\d{1,3}[a-zA-Z]?)?(?=[\s,.;:|/()!\-–]|$)")
RUA_TIT = re.compile(r"(?:^|[|,–\-]\s*)((?:[A-ZŁŚŻŹĆÓĘĄŃ][a-ząćęłńóśźż]+[ \t]){0,2}[A-ZŁŚŻŹĆÓĘĄŃ][a-ząćęłńóśźż]{3,})\s+(\d{1,3}[a-zA-Z]?)\b(?![-\s]?(?:os|pok|min|m2|m²|zł|zl|osob))")
NAO_RUA = {"Kraków", "Krakow", "Krakowa", "Krakowie", "Pokój", "Pokoj", "Politechnika", "Rynek", "Centrum", "AGH", "UEK", "UJ",
           "Galeria", "Dworzec", "Park", "Tramwaj", "Kampus", "Plac", "Rondo", "Mieszkanie", "Wynajmę", "Bez", "Pokoje",
           "Duży", "Mały", "Jasny", "Tanio", "Komfortowy", "Przytulny", "Do", "Od", "Na", "Dla", "Studio", "Room",
           "Al", "Ul", "Os", "Pl", "Aleja", "Ulica", "Osiedle", "Plac"}


def extrair_rua(titulo, texto):
    r = _extrair_rua(titulo, texto)
    return re.sub(r"\s+", " ", r).strip() or None if r else None


def _extrair_rua(titulo, texto):
    for fonte in (titulo, texto[:1500]):
        for m in RUA_TIT.finditer(fonte):
            nome = m.group(1).strip()
            if nome.split()[0] not in NAO_RUA and not re.match(r"\d", nome):
                return f"{nome} {m.group(2)}"
        for m in RUA_RX.finditer(fonte):
            nome = re.split(r"\.\s", m.group(1))[0].strip(" .-")
            if nome and nome.split()[0] not in NAO_RUA and len(nome.split()[0]) >= 3:
                return (nome + (" " + m.group(2) if m.group(2) else "")).strip()
    return None


def variantes_rua(rua):
    """Formas declinadas → nominativo (ul. Długiej → Długa)."""
    rua = re.sub(r"\s+", " ", rua or "").strip()
    m = re.match(r"(.+?)(?:\s+(\d{1,3}[a-zA-Z]?))?$", rua)
    if not m:
        return [rua] if rua else []
    nome, num = m.groups()
    vs = [nome]
    for suf, novo in (("iej", "a"), ("ej", "a"), ("ą", "a"), ("ym", "y"), ("im", "i")):
        if nome.endswith(suf):
            vs.append(nome[: -len(suf)] + novo)
            break                       # "Długiej" → só "Długa" (não também "Długia")
    return [(v + (" " + num if num else "")).strip() for v in vs]


# ============================================================================ mapas
def longe_do_mapa(c, a, limite=2500):
    """A rua encontrada fica a mais de 2,5 km do ponto que o próprio OLX mostra no mapa? Então a rua foi mal lida."""
    if not a.get("lat") or not a.get("lon"):
        return False
    try:
        return haversine(tuple(c), (a["lat"], a["lon"])) > limite
    except Exception:
        return False


def geocodificar(s, cache, rua):
    if not rua:
        return None
    if rua in cache:
        return cache[rua]
    res = None
    for v in variantes_rua(rua):
        try:
            r = s.get(NOMINATIM, params={"q": f"{v}, Kraków, Polska", "format": "json", "limit": 1},
                      headers={"User-Agent": UA_OSM}, timeout=20)
            time.sleep(1.1)  # política do Nominatim: 1 pedido/segundo
            j = r.json() if _ok(r) else []
        except Exception:
            j = []
        if j:
            lat, lon = float(j[0]["lat"]), float(j[0]["lon"])
            if BBOX[0] <= lat <= BBOX[2] and BBOX[1] <= lon <= BBOX[3]:
                res = [lat, lon]
                break
    cache[rua] = res
    return res


def minutos_a_pe(s, pontos):
    """pontos: lista de (lat, lon). Devolve [(min_pk, m_pk, min_rynek, m_rynek)] via OSRM (perfil a pé)."""
    out = []
    for i in range(0, len(pontos), 50):
        lote = pontos[i:i + 50]
        coords = ";".join(f"{lo:.6f},{la:.6f}" for la, lo in lote) + f";{PK[1]},{PK[0]};{RYNEK[1]},{RYNEK[0]}"
        n = len(lote)
        try:
            r = s.get(OSRM + coords, params={"sources": ";".join(map(str, range(n))),
                                              "destinations": f"{n};{n + 1}", "annotations": "duration,distance"},
                      headers={"User-Agent": UA_OSM}, timeout=40)
            j = r.json()
            for k in range(n):
                d, m = j["durations"][k], j["distances"][k]
                out.append((round(d[0] / 60), round(m[0]), round(d[1] / 60), round(m[1])))
        except Exception as e:
            log(f"OSRM falhou ({e}); uso a distância em linha reta.")
            for la, lo in lote:
                dp, dr = haversine((la, lo), PK) * 1.3, haversine((la, lo), RYNEK) * 1.3
                out.append((round(dp / 80), round(dp), round(dr / 80), round(dr)))
        time.sleep(1)
    return out


def carregar_osm(s):
    osm = ler_json(F_OSM, {})
    if osm.get("quando") and (AGORA.replace(tzinfo=None) - dt.datetime.fromisoformat(osm["quando"])).days < 7:
        return osm
    q = (f'[out:json][timeout:120];('
         f'nwr["shop"~"^(supermarket|convenience|greengrocer|discount|grocery)$"]({",".join(map(str, BBOX))});'
         f'node["railway"="tram_stop"]({",".join(map(str, BBOX))});'
         f'node["highway"="bus_stop"]({",".join(map(str, BBOX))}););out center tags;')
    for url in OVERPASS:
        for tentativa in range(1):
            try:
                r = s.post(url, data={"data": q}, headers={"User-Agent": UA_OSM}, timeout=100)
                if _ok(r):
                    els = r.json()["elements"]
                    pts = []
                    for e in els:
                        la = e.get("lat") or (e.get("center") or {}).get("lat")
                        lo = e.get("lon") or (e.get("center") or {}).get("lon")
                        if la is None:
                            continue
                        tg = e.get("tags", {})
                        tipo = "tram" if tg.get("railway") == "tram_stop" else "bus" if tg.get("highway") == "bus_stop" else "loja"
                        pts.append([round(la, 5), round(lo, 5), tipo, (tg.get("name") or tg.get("brand") or "")[:30]])
                    osm = {"quando": AGORA.strftime("%Y-%m-%dT%H:%M"), "pontos": pts}
                    gravar_json(F_OSM, osm, compacto=True)
                    log(f"OpenStreetMap: {len(pts)} lojas e paragens.")
                    return osm
            except Exception as e:
                log(f"Overpass {url} falhou: {e}")
            time.sleep(5)
    return osm  # usa a cache antiga se houver


def arredores(osm, ponto):
    melhor = {"tram": (9e9, ""), "bus": (9e9, ""), "loja": (9e9, "")}
    lojas_500 = 0
    for la, lo, tipo, nome in osm.get("pontos", []):
        if abs(la - ponto[0]) > 0.02 or abs(lo - ponto[1]) > 0.03:
            continue
        d = haversine(ponto, (la, lo))
        if d < melhor[tipo][0]:
            melhor[tipo] = (d, nome)
        if tipo == "loja" and d <= CRITERIOS["loja_perto_m"]:
            lojas_500 += 1
    f = lambda k: (round(melhor[k][0]) if melhor[k][0] < 9e9 else None, melhor[k][1])
    return {"tram_m": f("tram")[0], "tram_nome": f("tram")[1], "bus_m": f("bus")[0],
            "loja_m": f("loja")[0], "loja_nome": f("loja")[1], "lojas_500m": lojas_500}


# ============================================================================ fotos
def dhash(s, link):
    from io import BytesIO
    from PIL import Image
    url = re.sub(r";s=\d+x\d+", ";s=200x200", link.replace("{width}", "200").replace("{height}", "200"))
    r = s.get(url, timeout=20)
    r.raise_for_status()
    im = Image.open(BytesIO(r.content)).convert("L").resize((9, 8))
    px = list(im.getdata())
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return bits


def detetar_duplicados(cand, todos, mem):
    """Fotos iguais entre contas diferentes (original vs. cópia), mesmo dono (mesmo telefone) e texto copiado.
    Preenche em cada candidato: dup_fotos, copiado_por, mesmo_dono, fotos_outro_site e dup_texto."""
    chaves = {str(k) for k in todos}
    com_hash = [b for b in list(cand) + [m for k, m in mem.items() if m.get("hashes") and k not in chaves] if b.get("hashes")]
    plat = lambda x: x.get("plataforma") or "OLX"
    for a in cand:
        a["dup_fotos"], a["dup_texto"], a["copiado_por"], a["fotos_outro_site"] = [], [], [], []
        a["mesmo_dono"] = []
        vistos_dup = set()
        for b in com_hash:
            if b["id"] == a["id"] or b.get("conta_id") == a.get("conta_id") or b["id"] in vistos_dup:
                continue
            iguais = any(bin(h1 ^ h2).count("1") <= 6 for h1 in (a.get("hashes") or []) for h2 in b["hashes"])
            if iguais and plat(a) != plat(b):          # o mesmo quarto noutro site: normal, a não ser que mude o preço/rua
                vistos_dup.add(b["id"])
                pa, pb = a.get("preco") or 0, b.get("preco") or 0
                ra, rb = (set(re.findall(r"[a-ząćęłńóśźż]{4,}", _rua_base(x.get("rua")))) for x in (a, b))
                rua_diferente = bool(ra and rb and not (ra & rb))
                if (pa and pb and abs(pa - pb) > 0.35 * max(pa, pb)) or rua_diferente:
                    a["fotos_outro_site"].append(f"{plat(b)}: {pb or '?'} zł, {b.get('rua') or 'rua ?'}")
                continue
            if iguais:
                vistos_dup.add(b["id"])
                # Decisão única e coerente para o par (antes cada anúncio podia achar-se "o original").
                # O original é o anúncio publicado primeiro (data de criação no OLX; senão, 1.ª vez que o vi).
                def _chave(x):
                    xt = todos.get(x["id"]) or {}
                    return (xt.get("criado") or x.get("criado") or "9",
                            (mem.get(str(x["id"]), {}).get("primeira_vez") or x.get("primeira_vez") or "9"), str(x["id"]))
                n_iguais = sum(1 for h1 in (a.get("hashes") or []) for h2 in b["hashes"] if bin(h1 ^ h2).count("1") <= 6)
                ref = f"{b['id']} ({b.get('conta_nome', '?')}, {n_iguais} foto{'s' if n_iguais > 1 else ''} em comum)"
                try:
                    import inspetor as _insp
                    _tel = lambda x: set(_insp.telefones((x.get("titulo") or "") + " " + (x.get("descricao") or "")))
                    tel_comum = _tel(a) & _tel(todos.get(b["id"]) or b)
                except Exception:
                    tel_comum = set()
                if any({str(a["id"]), str(b["id"])} <= g for g in MESMO_DONO_CONFIRMADO):
                    tel_comum = {"confirmado"}
                if tel_comum:                          # o mesmo número nos dois = a mesma pessoa, não é cópia
                    a.setdefault("mesmo_dono", []).append(f"{b['id']} ({b.get('conta_nome', '?')})")
                    continue
                if _chave(a) < _chave(b):
                    a["copiado_por"].append(ref)
                else:
                    a["dup_fotos"].append(ref)
        for b in todos.values():
            if b["id"] != a["id"] and b.get("conta_id") != a.get("conta_id") and len(a["assinatura"]) > 80 and plat(a) == plat(b) \
                    and b.get("assinatura") == a["assinatura"]:
                a["dup_texto"].append(f"{b['id']} ({b.get('conta_nome', '?')})")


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
        import inspetor
        nivel, fz, fr = inspetor.inspecionar(a, ofertas_todas, SESSAO.get("s"), DADOS, log)
    except Exception as e:
        log(f"Inspetor falhou em {a.get('id')}: {e}")
        nivel, fz, fr = "?", [], []
    if (a.get("dup_fotos") or a.get("copiado_por")) and nivel in ("baixo", "?"):
        nivel = "médio"                      # fotos partilhadas entre contas: nunca "risco baixo"
        fr = fr + ["as mesmas fotos aparecem noutra conta de OLX"]   # sem "fotos iguais": isso é só para a cópia (vermelho)
    try:
        if a.get("telefones"):
            g, txt = inspetor.avaliar_telefone(SESSAO.get("s"), a["telefones"][0], DADOS, log)
            if g == "ok":
                fortes.append(txt)
    except Exception:
        pass
    a["risco"], a["inspecao"] = nivel, fz + fr
    for x in reversed(fz):
        al.insert(0, "🚨 golpe provável: " + x); pts -= 40
    for x in fr:
        al.append("🔎 " + x); pts -= 5
    return al, fortes, max(0, min(100, pts))


SESSAO = {"s": None}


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


CORES = {"99FF33": "💚 verde – excelente", "8DB4E2": "💙 azul – muito interessante",
         "D9D9D9": "⚪ cinzento claro – não é má, há melhor", "808080": "⚫ cinzento escuro – fora dos critérios",
         "C00000": "🔴 vermelho – fora de questão"}
# anúncios de contas diferentes que confirmaste serem do mesmo senhorio (mesmo telefone no "Pokaż numer")
MESMO_DONO_CONFIRMADO = [{"1115936411", "1118034759"}]   # Szewska, Mateusz, 694 079 899

ALERTAS_FORTES = ("fora do OLX", "fotos iguais", "mesmo texto", "quarto de passagem", "golpe provável")


def _rua_base(r):
    return re.sub(r"\s+\d+[a-zA-Z]?$", "", (r or "").strip()).lower()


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


# ============================================================================ Telegram
TG = {"grupo": None, "novo": False, "membros": {}}   # grupo do Telegram (detetado quando o adicionas ao bot)


def _tg_cfg():
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        cfg = ler_json(os.path.join(PASTA, "config_local.json"), {})
        tok, chat = cfg.get("telegram_token"), cfg.get("telegram_chat_id")
    return tok, chat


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
    for _ in range(2):
        try:
            if foto:
                curto = len(texto) <= 1024        # legenda da foto: máx. 1024 letras; se for maior, foto + texto à parte
                legenda = texto if curto else texto.split("\n")[0]
                r = requests.post(base + "sendPhoto", data={"chat_id": destino, "photo": foto, "caption": legenda,
                                                            "parse_mode": "HTML", "disable_notification": silencioso},
                                  timeout=30)
                if _ok(r) and curto:
                    return True
                foto = None
            r = requests.post(base + "sendMessage", data={"chat_id": destino, "text": texto[:4000], "parse_mode": "HTML",
                                                          "disable_web_page_preview": True,
                                                          "disable_notification": silencioso}, timeout=30)
            if _ok(r):
                return True
            try:
                info = r.json()
            except Exception:
                info = {}
            novo_id = (info.get("parameters") or {}).get("migrate_to_chat_id")
            if grupo and novo_id:                       # o grupo passou a "supergrupo": muda de número
                TG["grupo"] = destino = novo_id
                continue
            if grupo and destino != chat and r.status_code in (400, 403):   # bot saiu do grupo -> volta ao privado
                log(f"Grupo do Telegram deixou de aceitar mensagens ({info.get('description')}); volto ao chat privado.")
                TG["grupo"], destino = None, chat
                continue
            return False
        except Exception as e:
            log(f"Telegram falhou: {e}")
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
        import inspetor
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
    est["reddit_avisados"] = sorted(vistos)[-500:]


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


def precisao(a):
    """Quão certa é a localização: 'exata' (número da porta ou pino exato do anúncio), 'rua' (só o nome da rua:
    o ponto é algures na rua), 'zona' (círculo aproximado do mapa do OLX) ou None (não sei)."""
    if not a.get("coord"):
        return None
    if a.get("mapa_exato") and a.get("lat") and list(a["coord"]) == [a["lat"], a["lon"]]:
        return "exata"
    if a.get("local_exato"):
        return "exata" if re.search(r"\d", a.get("rua") or "") else "rua"
    return "zona"


PRECISAO_TXT = {"exata": "morada exata",
                "rua": "⚠ só sei a RUA, não o número – o ponto no mapa e os minutos são aproximados",
                "zona": "⚠ NÃO sei a morada – só a zona aproximada do mapa do anúncio"}


def link_maps(a):
    """Link do Google Maps honesto: trajeto até à PK se a morada é exata; senão mostra a rua/zona."""
    from urllib.parse import quote_plus
    p = a.get("precisao") or precisao(a)
    pk = "Politechnika+Krakowska,+Warszawska+24,+Krak%C3%B3w"
    if p == "exata":
        orig = quote_plus(f"{a['rua']}, Kraków") if re.search(r"\d", a.get("rua") or "") else f"{a['coord'][0]},{a['coord'][1]}"
        return f"https://www.google.com/maps/dir/?api=1&origin={orig}&destination={pk}&travelmode=walking"
    if p == "rua":
        return f"https://www.google.com/maps/search/?api=1&query={quote_plus(a['rua'] + ', Kraków')}"
    if p == "zona":
        return f"https://www.google.com/maps/search/?api=1&query={a['coord'][0]},{a['coord'][1]}"
    return None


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
        vistas[nome] = sorted(frases)[:60]
        time.sleep(1)
    return novas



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
        import inspetor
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
        log(f"Telegram getUpdates falhou: {e}")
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
            a["coord"] = geocodificar(s, geo, a.get("rua")) if a.get("rua") else None
            a["local_exato"] = bool(a["coord"])
            if a["coord"]:
                (mp, dp, mr, dr), = minutos_a_pe(s, [tuple(a["coord"])])
                a["min_pk"], a["m_pk"], a["min_rynek"] = mp, dp, mr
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
F_README = os.path.join(PASTA, "README.md")


def _md(t):
    return str(t or "").replace("|", "/").replace("\n", " ").strip()


def escrever_readme(radar, aviso=None):
    """Página inicial do repositório: lista completa, para ver no telemóvel (app do GitHub) sem o PC."""
    if LOCAL:
        return
    C = CRITERIOS
    L = [f"# 🏠 Radar de casas em Cracóvia",
         f"Atualizado a **{AGORA:%d/%m/%Y %H:%M}** (Lisboa) · nova pesquisa de 2 em 2 horas · "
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

# ============================================================================ principal
INICIO = time.time()


def executar():
    global INICIO
    INICIO = time.time()
    s = sessao()
    SESSAO["s"] = s
    cambio_do_dia(s)
    est = ler_json(F_ESTADO, {"anuncios": {}, "notificados": [], "promos": []})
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
            telegram("⚠️ O OLX não está a responder ao radar na nuvem (possível bloqueio). "
                     "O PC vai assumir as pesquisas quando estiver ligado.")
            est["aviso_bloqueio"] = AGORA_ISO
        gravar_json(F_EXEC, execucao)
        gravar_json(F_ESTADO, est, compacto=True)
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
               "titulo": a["titulo"][:90], "reservado": bool(RX["reservado"].search(a["titulo"])),
               "cat": a.get("categoria")}
               for a in todos.values() if re.search(r"-ID([0-9A-Za-z]+)\.html", a["url"])}
    # "completas": a pesquisa chegou ao fim da lista? (o OLX só mostra 1000 por pesquisa) – o PC só tira do
    # Orçamento os anúncios que faltam numa pesquisa completa
    gravar_json(F_OFERTAS, {"varredura_ok": True, "quando": AGORA_ISO, "ofertas": ofertas,
                            "completas": {"11": len(quartos) < 950, "15": len(apts) < 950}}, compacto=True)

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
        a["hist_preco"] = old.get("hist_preco", [])
        if old.get("preco") and a["preco"] and old["preco"] != a["preco"]:
            a["hist_preco"].append([AGORA.strftime("%d/%m"), old["preco"], a["preco"]])
        # localização
        coord = None
        if a.get("mapa_exato") and a.get("lat"):
            coord, a["local_exato"] = [a["lat"], a["lon"]], True
        else:
            coord = old.get("coord") if old.get("rua") == a["rua"] and old.get("local_exato") else None
            if coord and longe_do_mapa(coord, a):
                coord = None
            a["local_exato"] = bool(coord and old.get("local_exato"))
        a["coord"] = coord
        a["min_pk"], a["min_rynek"] = old.get("min_pk"), old.get("min_rynek")
        a["m_pk"] = old.get("m_pk")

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
        if a["coord"] is None and a.get("rua") and (a["rua"] in geo or (novos_geo < 220 and time.time() - INICIO < 24 * 60)):
            novos_geo += a["rua"] not in geo
            try:
                c = geocodificar(s, geo, a["rua"])
            except Exception as e:
                log(f"Morada '{a['rua']}' deu erro no mapa ({e}) – ignoro.")
                c = None
            if c and longe_do_mapa(c, a):
                log(f"Morada '{a['rua']}' não bate certo com o mapa do OLX ({a['titulo'][:40]}) – uso o mapa do OLX.")
                c = None
            if c:
                a["coord"], a["local_exato"] = c, True
        if a["coord"] is None and a.get("lat"):
            a["coord"], a["local_exato"] = [a["lat"], a["lon"]], False
    gravar_json(F_GEO, geo, compacto=True)
    for a in todos.values():
        a["precisao"] = precisao(a)
    # minutos a pé (só para quem ainda não tem ou mudou de coordenadas)
    precisa = [a for a in pre if a["coord"] and (a.get("min_pk") is None or mem.get(str(a["id"]), {}).get("coord") != a["coord"])]
    if precisa:
        log(f"A calcular caminhos a pé para {len(precisa)} anúncios...")
        for a, (mp, dp, mr, dr) in zip(precisa, minutos_a_pe(s, [tuple(a["coord"]) for a in precisa])):
            a["min_pk"], a["m_pk"], a["min_rynek"] = mp, dp, mr
    osm = carregar_osm(s)
    for a in pre:
        if a["coord"]:
            a.update(arredores(osm, a["coord"]))

    cand = [a for a in pre if passa_filtros(a)]
    calcular_disponiveis(cand)
    manuais = processar_telegram(s, est, geo, osm, todos)
    # fotos (só as novas)
    falta = [a for a in cand if a.get("hashes") is None]
    if falta:
        log(f"A comparar fotos de {len(falta)} anúncios...")
    for a in falta:
        if time.time() - INICIO > 30 * 60:
            log("Tempo de fotos esgotado nesta pesquisa – continuo na próxima.")
            break
        hs = []
        for link in (a.get("fotos") or [])[:4]:
            try:
                hs.append(dhash(s, link))
            except Exception:
                pass
            time.sleep(0.25)
        a["hashes"] = hs
    detetar_duplicados(cand, todos, mem)
    for a in cand:
        a["alertas"], a["fortes"], a["pontos"] = avaliar(a, todos)
        if a.get("hist_preco"):
            d, x, y = a["hist_preco"][-1]
            a["alertas"].append(f"preço mudou a {d}: {x}→{y} zł")
        a["cor"] = classificar(a)

    # memória (só o necessário)
    guardar = ("preco", "primeira_vez", "base", "hashes", "hist_preco", "coord", "local_exato", "rua", "min_pk",
               "min_rynek", "m_pk", "conta_id", "conta_nome", "id", "plataforma")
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
              "total_base", "media", "kaucja", "min_pk", "m_pk", "min_rynek", "tram_m", "tram_nome", "bus_m", "loja_m",
              "loja_nome", "lojas_500m", "cama", "quarto_m2", "cozinha", "aquecimento", "pessoas", "quartos_casa",
              "quartos_txt", "quartos_oferecidos", "quartos_total",
              "n_quartos", "curto", "longo", "prefere_longo", "disponiveis", "mesma_casa", "marco", "empresa", "conta_nome", "conta_desde", "criado", "primeira_vez",
              "pontos", "alertas", "fortes", "fotos", "tipo_quarto", "reservado", "hist_preco", "base", "fonte", "cor",
              "plataforma", "residencia", "risco", "inspecao", "telefones", "precisao", "mapa_exato", "lat", "lon")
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
    gravar_json(F_RADAR, radar)
    escrever_readme(radar)

    # Telegram
    notif = set(est.get("notificados", []))
    if not est.get("avisos_v2"):      # nova versão: as casas que já existiam vão na lista completa, não uma a uma
        notif |= {str(a["id"]) for a in cand}
        est["avisos_v2"] = AGORA_ISO
    avisar = CRITERIOS.get("cores_avisar") or ("99FF33", "8DB4E2")
    bons = [a for a in cand if str(a["id"]) not in notif and not a.get("base") and a.get("cor") in avisar]
    bons.sort(key=lambda a: (ORDEM_AVISO.get(a["cor"], 9), -a["pontos"]))
    ja_quedas = set(est.get("quedas_avisadas", []))
    quedas = [a for a in cand if a.get("hist_preco") and a["hist_preco"][-1][2] < a["hist_preco"][-1][1]
              and f"{a['id']}:{a['preco']}" not in ja_quedas and a.get("cor") in ("99FF33", "8DB4E2")]
    est["quedas_avisadas"] = (list(ja_quedas) + [f"{a['id']}:{a['preco']}" for a in quedas])[-1000:]
    sil = silencio()
    if primeira:
        top = [a for a in cand if not any("⚠" in x for x in a["alertas"])][:5]
        txt = [f"✅ <b>Radar ligado.</b> Há <b>{len(cand)}</b> quartos dentro dos teus critérios em Cracóvia. Os 5 melhores agora:"]
        for a in top:
            txt.append(f"• {a['pontos']} pts · {a['total']} zł ({EUR(a['total'])} €) · "
                       f"PK {a.get('min_pk', '?')} min · {esc(a['titulo'][:60])}\n  {a['url']}")
        txt.append("A partir de agora aviso-te só dos novos. O Excel do radar atualiza-se quando ligares o PC.")
        telegram("\n".join(txt), silencioso=sil, para="grupo")
    if primeira and primeira_promos:
        for p in promos_novas[:6]:
            telegram(f"🎁 <b>Promoção numa residência – {esc(p['residencia'])}</b>\n“{esc(p['texto'])}”\n🔗 {p['url']}",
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
            telegram(mensagem(a, tit), foto_url(a), silencioso=sil, para="grupo")
            time.sleep(1)
        if len(bons) > mx:
            resto = ["… e mais estes anúncios novos (sem foto, para não encher o grupo):"]
            for a in bons[mx:mx + 40]:
                resto.append(linha_curta(a))
            telegram("\n".join(resto), silencioso=sil, para="grupo")
        for a in quedas[:3]:
            telegram(mensagem(a, "📉 Baixou de preço"), foto_url(a), silencioso=sil, para="grupo")
        for p in promos_novas[:6]:
            telegram(f"🎁 <b>Promoção numa residência – {esc(p['residencia'])}</b>\n“{esc(p['texto'])}”\n🔗 {p['url']}",
                     silencioso=sil, para="grupo")
    if not primeira:
        avisar_reddit(todos, cand, notif, est, sil)
        if not est.get("dicas_seguranca_v1"):
            import inspetor
            if telegram(inspetor.DICAS_SEGURANCA, para="grupo"):
                est["dicas_seguranca_v1"] = AGORA_ISO
        avisar_fontes_novas(fontes, iniciadas, todos, cand, sil)
        if not est.get("lista_completa_v2"):
            lista_completa(cand)
            est["lista_completa_v2"] = AGORA_ISO
    est["fontes_iniciadas"] = sorted(iniciadas | {p for p, e in fontes.items() if e.get("n")})
    est["fontes_ultimas"] = fontes
    est["tg_grupo"] = TG.get("grupo")
    resumo_diario(est, cand, bons)
    est["notificados"] = (list(notif) + [str(a["id"]) for a in bons])[-3000:]
    est["ultima_execucao"] = AGORA_ISO
    try:
        import inspetor
        inspetor.gravar(DADOS)
    except Exception:
        pass
    gravar_json(F_ESTADO, est, compacto=True)
    execucao.update(ok=True, candidatos=len(cand), novos_avisados=len(bons), quartos=len(quartos),
                    fontes={p: e.get("n", 0) for p, e in fontes.items()})
    gravar_json(F_EXEC, execucao)
    log(f"Fim: {len(cand)} candidatos, {len(bons)} avisados.")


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
             "Respondo na pesquisa seguinte (até 2 h).", para="grupo")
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


def main():
    if "--teste-telegram" in sys.argv:
        ok = telegram("✅ Teste do radar de casas: as mensagens estão a chegar.")
        print("Telegram OK" if ok else "Telegram FALHOU")
        sys.exit(0 if ok else 1)
    try:
        executar()
    except Exception:
        log("ERRO:\n" + traceback.format_exc())
        gravar_json(F_EXEC, {"quando": AGORA_ISO, "ok": False, "erro": traceback.format_exc()[-500:], "local": LOCAL})
        raise


if __name__ == "__main__":
    main()
