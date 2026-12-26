# -*- coding: utf-8 -*-
"""Leitura do texto polaco dos anúncios: preço total, despesas, contrato, cama, cozinha, quartos e rua."""
import html
import re

from .config import _int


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
    preco = a.get("preco") or 0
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
        if v and ((preco < v <= preco + 1000) if preco else 300 <= v <= 8000) or (v and v == preco and incl):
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
    if not preco and base != "o anúncio diz":
        # sem preço no anúncio: não invento um total (antes ficava 0 + 300 zł de despesas = 300 zł, o que parecia
        # uma pechincha e fazia o inspetor gritar "preço muito abaixo do normal")
        total, base = None, "o anúncio não diz o preço"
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
    r"(?:\b(?i:ul)\b\.?|\b(?i:ulica|ulicy|al\.|aleja|alei|os\.|osiedle)|\bpl\.|\bplac[u]?|\bprzy)\s*"
    r"((?:(?:[Śś]w\.\s?)?(?:[A-ZŁŚŻŹĆÓĘĄŃ][\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ\.\-]+[ \t]?){1,3}?))\s*(\d{1,3}[a-zA-Z]?)?(?=[\s,.;:|/()!\-–]|$)")
# distâncias, áreas e preços no título ("Ruczaj 200 m od UJ", "30 mkw", "900 PLN") não são números de porta;
# "Długa 12 m. 3" (n.º 12, apartamento 3) continua a ser morada
RUA_TIT = re.compile(r"(?:^|[|,–\-]\s*)((?:[A-ZŁŚŻŹĆÓĘĄŃ][a-ząćęłńóśźż]+[ \t]){0,2}[A-ZŁŚŻŹĆÓĘĄŃ][a-ząćęłńóśźż]{3,})\s+(\d{1,3}[a-zA-Z]?)\b(?![-\s]?(?i:os|pok|min|m2|m²|mkw|metr|km|m\b(?!\.?\s*\d)|zł|zl|pln|eur|€|osob))")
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
            nome = re.split(r"(?<![Śś]w)\.\s", m.group(1))[0].strip(" .-")
            if nome and nome.split()[0] not in NAO_RUA and (len(nome.split()[0]) >= 3 or nome[:2] in ("Św", "św")):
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


def _rua_base(r):
    return re.sub(r"\s+\d+[a-zA-Z]?$", "", (r or "").strip()).lower()
