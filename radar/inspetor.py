# -*- coding: utf-8 -*-
"""
Inspetor de burlas do radar.

Cada anúncio (de qualquer site) passa por aqui depois da avaliação normal. O inspetor dá um nível de
risco (baixo / médio / alto) e explica porquê. Risco ALTO = "🚨 golpe provável" → o anúncio fica vermelho.

O que verifica:
  1. Frases típicas de burla em polaco e inglês (senhorio no estrangeiro, chaves pelo correio,
     pagar antes de ver, Western Union / cripto / cartão-presente, "reserva" por Airbnb/Booking fora do site).
  2. Links no texto para sites falsos: domínios que imitam o OLX, Otodom, Airbnb, Booking, bancos,
     encurtadores de links e domínios registados há pouco tempo (via RDAP, registo público de domínios).
  3. Preço demasiado bom: muito abaixo da mediana dos quartos parecidos (os burlões usam preços baixos
     para atrair).
  4. Fotos iguais noutro site com outro preço ou outra rua (fotos roubadas).
  5. Sinais fracos que juntos pesam: sem morada, conta nova, pressa ("hoje", "só para os primeiros"),
     pedido de documentos (passaporte/cartão de cidadão) antes de ver, contacto só por email/WhatsApp.
"""
import datetime as dt
import json
import os
import re
import statistics
import time
from urllib.parse import urlparse

from . import privado

# sites verdadeiros onde é normal haver links
OFICIAIS = {
    "olx.pl", "otodom.pl", "gratka.pl", "morizon.pl", "nieruchomosci-online.pl", "domiporta.pl", "housinganywhere.com",
    "spotahome.com", "uniplaces.com", "erasmusu.com", "erasmusplay.com", "pepehousing.com", "reddit.com", "redd.it",
    "facebook.com", "fb.com", "instagram.com", "google.com", "goo.gl", "maps.app.goo.gl", "youtube.com", "youtu.be",
    "triokrakow.pl", "uken.krakow.pl", "pk.edu.pl", "shedcoliving.com", "studentdepot.pl", "studentspace.pl",
    "basecampstudent.com", "xior.eu", "otouczelnie.pl", "airbnb.com", "airbnb.pl", "booking.com", "olxcdn.com",
    "matterport.com", "imgur.com", "wa.me", "jakdojade.pl", "mpk.krakow.pl", "ztp.krakow.pl", "krakow.pl", "gov.pl",
    "wikipedia.org", "adresowo.pl", "morizon.pl", "gumtree.pl", "messenger.com", "t.me", "whatsapp.com",
}
# marcas que os burlões imitam em domínios falsos
MARCAS = ("olx", "otodom", "airbnb", "booking", "housinganywhere", "spotahome", "uniplaces", "erasmusu", "revolut",
          "paypal", "pkobp", "mbank", "santander", "ing", "dhl", "inpost", "poczta")
# marcas curtas ou palavras comuns ("ing" está em "housing", "poczta" em poczta.onet.pl): só contam como
# parte inteira do domínio (ing-pl.com, poczta-polska.site), nunca dentro de outra palavra
MARCAS_CURTAS = {"ing", "dhl", "poczta"}
PROVEDORES_EMAIL = {"onet.pl", "wp.pl", "interia.pl", "o2.pl", "gmail.com", "outlook.com", "hotmail.com", "yahoo.com",
                    "icloud.com", "gazeta.pl", "tlen.pl", "op.pl", "vp.pl", "proton.me", "protonmail.com"}


def imita_marca(d):
    """Que marca é que o domínio d parece imitar (ou None)."""
    if _base(d) in PROVEDORES_EMAIL:
        return None
    partes = re.split(r"[.-]", d.lower())
    junto = d.lower().replace("-", "").replace(".", "")
    for m in MARCAS:
        if m in MARCAS_CURTAS:
            if m in partes:
                return m
        elif m in junto:
            return m
    return None


ENCURTADORES = {"bit.ly", "tinyurl.com", "t.ly", "cutt.ly", "is.gd", "shorturl.at", "rb.gy", "ow.ly", "tiny.cc", "s.id"}
TLDS = ("pl", "com", "eu", "net", "org", "info", "io", "me", "co", "uk", "de", "online", "site", "xyz", "top", "shop", "store",
        "app", "live", "click", "link", "biz", "pro", "website", "space", "fun", "ru", "cn", "es", "pt", "it", "fr", "nl", "cz")
URL_RX = re.compile(r"(?:(https?://|www\.)|\b)((?:[a-z0-9-]+\.)+[a-z]{2,})(/[^\s<>\"]*)?", re.I)

R = lambda p: re.compile(p, re.I | re.S)
FORTES = [  # (expressão, explicação) – cada uma sozinha já é muito suspeita
    (R(r"jestem (?:obecnie |teraz )?za granic|przebywam za granic|mieszkam (?:obecnie |na stałe )?(?:za granic|w (?:anglii|niemczech|usa|hiszpanii|irlandii|norwegii|szwecji))|"
       r"i(?:'m| am) (?:currently )?(?:abroad|out of the country|working (?:abroad|offshore|on a ship|on an oil rig))|i live (?:abroad|in (?:the )?(?:uk|usa|spain|germany))"),
     "o senhorio diz que está no estrangeiro e não pode mostrar a casa"),
    (R(r"klucz\w* (?:wyśl|prześl|kurier|poczt)|wyślę (?:ci |pani |panu )?klucz|keys? (?:will be |can be )?(?:sent|delivered|mailed|posted)|send (?:you )?the keys|"
       r"courier (?:will )?deliver the keys"), "quer enviar as chaves pelo correio/estafeta"),
    (R(r"western union|moneygram|bitcoin|\bbtc\b|krypto|crypto|\busdt\b|karta podarunkow|gift ?card|paysafecard|blik na telefon"),
     "pede pagamento por Western Union / cripto / cartão-presente (não dá para reaver)"),
    (R(r"(?:zaliczk|kaucj|przelew|wpłat|opłat)\w*.{0,50}(?:przed (?:obejrzeniem|oglądaniem|spotkaniem|przyjazdem)|bez oglądania|żeby zarezerwować)|"
       r"(?:pay|send|transfer)\w*.{0,40}(?:deposit|first month|rent|money).{0,40}(?:before (?:viewing|seeing|visiting|you arrive|arrival)|to (?:reserve|secure|hold)\b)|"
       r"(?:deposit|payment).{0,30}(?:before|prior to) (?:viewing|seeing|the visit)"),
     "pede dinheiro antes de veres a casa"),
    (R(r"(?:przez|via|through) (?:airbnb|booking)(?!\.com/rooms)|airbnb (?:payment|guarantee|protection)|booking (?:payment|guarantee)|"
       r"płatność przez airbnb|gwarancj\w* airbnb"), "fala em pagar 'pelo Airbnb/Booking' fora do site (truque comum com páginas falsas)"),
    (R(r"nie (?:mogę|moge|da się) (?:pokazać|pokazac)|no (?:viewings?|visits?) (?:possible|available)|can(?:not|'t) show (?:you )?the (?:flat|room|apartment)"),
     "diz que não é possível ver a casa"),
]
FRACOS = [
    (R(r"skan\w* (?:dowodu|paszportu)|zdjęci\w* (?:dowodu|paszportu)|(?:copy|photo|scan) of (?:your )?(?:passport|id card)|send (?:me )?your (?:passport|id)"),
     "pede cópia do passaporte/cartão de cidadão antes de veres a casa"),
    (R(r"tylko (?:dziś|dzisiaj)|ostatnia szansa|pilne|decyduje kolejność wpłat|first (?:come|to pay)|only today|urgent|hurry"),
     "faz pressão para decidires depressa"),
    (R(r"kontakt (?:tylko |wyłącznie )?(?:przez |na )?(?:e-?mail|maila|whats ?app)|contact (?:me )?(?:only )?(?:by|via|on) (?:e-?mail|whats ?app)|"
       r"[\w.+-]+@(?:gmail|outlook|hotmail|yahoo|wp|o2|onet|interia)\.\w+"),
     "quer o contacto só por email/WhatsApp, fora do site"),
    (R(r"(?:nr|numer) konta|iban|pl\d{2}\s?\d{4}"), "o anúncio já traz número de conta bancária"),
]

F_DOM = None
_DOM = {}
_MED = {}


def _cache_dominios(pasta):
    global F_DOM, _DOM
    if F_DOM is None:
        F_DOM = os.path.join(pasta, "dominios.json")
        try:
            with open(F_DOM, encoding="utf-8") as f:
                _DOM = json.load(f)
        except Exception:
            _DOM = {}
    return _DOM


_TEL = None


def _cache_telefones():
    """Reputação de cada número já pesquisado. Fica na pasta privada: os números não vão para o GitHub."""
    global _TEL
    if _TEL is None:
        _TEL = privado.ler_telefones()
    return _TEL


def gravar(pasta):
    if _TEL is not None:
        privado.gravar_telefones(_TEL)
    if F_DOM:
        for k in [k for k in _DOM if k.startswith("tel:")]:      # do tempo em que os números ficavam aqui
            del _DOM[k]
        try:
            with open(F_DOM, "w", encoding="utf-8") as f:
                json.dump(_DOM, f, ensure_ascii=False, indent=0, sort_keys=True)
        except OSError:
            pass


# ---------- listas públicas de domínios de burla ----------
# CERT Polska (lista oficial polaca, uso livre: https://cert.pl/en/warning-list/) e Phishing.Database
# (centenas de milhares de domínios de phishing ativos, licença MIT: github.com/Phishing-Database/Phishing.Database)
CERT_URL = "https://hole.cert.pl/domains/v2/domains.txt"
PHISHDB = "https://raw.githubusercontent.com/Phishing-Database/Phishing.Database/master/phishing-domains-ACTIVE/"
LISTAS = {"CERT Polska": "cert_dominios.txt", "Phishing.Database": "phishdb_dominios.txt"}
_LISTAS = None


def _descarregar_lista(s, nome):
    if nome == "CERT Polska":
        r = s.get(CERT_URL, timeout=30)
        r.raise_for_status()
        return r.text
    m = s.get(PHISHDB + "phishing-domains-ACTIVE.manifest.txt", timeout=30)
    m.raise_for_status()
    partes = []
    for f in dict.fromkeys(x.strip() for x in m.text.splitlines() if x.strip().endswith(".txt")):
        r = s.get(PHISHDB + f, timeout=60)
        r.raise_for_status()
        partes.append(r.text)
    return "\n".join(partes)


def listas_burla(s, pasta, log=print):
    """{domínio: nome da lista}. Descarrega cada lista uma vez por pesquisa; se falhar, usa a última cópia guardada
    em dados/ (fora do git). Vazio se nunca conseguiu nenhuma."""
    global _LISTAS
    if _LISTAS is not None:
        return _LISTAS
    _LISTAS = {}
    for nome, ficheiro in LISTAS.items():
        f = os.path.join(pasta, ficheiro)
        txt = None
        if s is not None:
            try:
                txt = _descarregar_lista(s, nome)
                if "." not in txt:
                    raise ValueError("lista vazia")
                with open(f, "w", encoding="utf-8") as h:
                    h.write(txt)
            except Exception as e:
                log(f"Lista {nome} falhou: {e}")
                txt = None
        if txt is None:
            try:
                with open(f, encoding="utf-8") as h:
                    txt = h.read()
            except OSError:
                txt = ""
        for x in txt.splitlines():
            x = x.strip().lower()
            if x and not x.startswith("#") and x not in _LISTAS:
                _LISTAS[x] = nome
    return _LISTAS


def lista_cert(s, pasta, log=print):
    """Só os domínios da CERT Polska (compatibilidade)."""
    return {d for d, n in listas_burla(s, pasta, log).items() if n == "CERT Polska"}


def na_lista(dom, listas):
    """Nome da lista onde está o domínio, ou um domínio acima dele (pagamento.olx-dostawa.pl → olx-dostawa.pl)."""
    p = dom.lower().strip(".").split(".")
    for i in range(len(p) - 1):
        k = ".".join(p[i:])
        if k in listas:
            return listas[k] if isinstance(listas, dict) else "lista"
    return None


def na_lista_cert(dom, lista):
    return bool(na_lista(dom, lista))


# ---------- letras disfarçadas (homóglifos): "оlx.pl" com um "о" cirílico parece olx.pl mas é outro site ----------
CONFUSAS = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "һ": "h",
    "ӏ": "l", "к": "k", "м": "m", "т": "t", "в": "b", "н": "h", "ɡ": "g", "ⅼ": "l", "ο": "o", "α": "a", "ε": "e",
    "ι": "i", "κ": "k", "ν": "v", "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "ϲ": "c", "０": "0", "１": "1",
})
DOMINIO_UNI_RX = re.compile(r"(?<![\w.-])((?:[^\W_]|-)+(?:\.(?:[^\W_]|-)+)+)", re.U)


def disfarcados_no_texto(txt):
    """[(como aparece, como se lê)] para domínios escritos com letras de outros alfabetos (ou em punycode, xn--)
    que, lidos como latinas, dão um domínio só com letras normais."""
    out = []
    for m in DOMINIO_UNI_RX.finditer(txt or ""):
        d = m.group(1).lower().strip(".")
        if "." not in d:
            continue
        legivel = d
        if "xn--" in d:
            try:
                legivel = d.encode("ascii").decode("idna")
            except Exception:
                continue
        if legivel.isascii():
            continue
        esqueleto = legivel.translate(CONFUSAS)
        # só conta se a parte "disfarçada" fica toda latina: "kraków.pl" (letra polaca) não é disfarce
        if esqueleto.isascii() and esqueleto != legivel and esqueleto.split(".")[-1] in TLDS:
            out.append((d, esqueleto))
    return out


def _base(dom):
    p = dom.lower().split(".")
    if len(p) >= 3 and p[-2] in ("com", "co", "org", "net") and len(p[-1]) == 2:
        return ".".join(p[-3:])
    return ".".join(p[-2:])


def idade_dominio(s, dom, pasta, log=print):
    """Dias desde o registo do domínio (RDAP, registo público). None = não se sabe."""
    c = _cache_dominios(pasta)
    b = _base(dom)
    if b in c and (c[b].get("visto") or "") > (dt.date.today() - dt.timedelta(days=30)).isoformat():
        return c[b].get("dias")
    dias, respondeu = None, False
    try:
        r = s.get(f"https://rdap.org/domain/{b}", timeout=20)
        respondeu = 200 <= r.status_code < 300 or r.status_code == 404
        if 200 <= r.status_code < 300:
            for ev in r.json().get("events", []):
                if ev.get("eventAction") == "registration":
                    d = dt.date.fromisoformat(ev["eventDate"][:10])
                    dias = (dt.date.today() - d).days
        time.sleep(0.5)
    except Exception:
        pass
    if respondeu:          # um erro de rede ou um 429 não fica gravado: volta a perguntar na próxima pesquisa
        c[b] = {"dias": dias, "visto": dt.date.today().isoformat()}
    return dias


def dominios_no_texto(txt):
    out = set()
    for m in URL_RX.finditer(txt or ""):
        d = m.group(2).lower().strip(".")
        explicito = bool(m.group(1))
        if not explicito and (d.split(".")[-1] not in TLDS or len(d.split(".")[-2]) < 3):
            continue                                   # "ul.Mogilska", "os.Ruczaj", "m.in." não são sites
        if "." not in d or re.fullmatch(r"[\d.]+", d) or len(d) < 5:
            continue
        if re.search(r"\.(?:jpg|png|jpeg|webp|gif|pdf)$", d):
            continue
        if d.split(".")[-1] in ("m2", "zl", "pl") and not re.search(r"[a-z]{3,}\.[a-z]{2,}$", d):
            continue
        out.add(d)
    return out


def _mediana(todos, cat, partilhado):
    chave = (id(todos), cat, partilhado)
    if chave not in _MED:
        # só anúncios do OLX (dados mais fiáveis) e só quartos: nos apartamentos o preço por pessoa é uma estimativa
        vs = [a.get("total") for a in todos.values() if a.get("total") and a.get("categoria") == 11 == cat
              and (a.get("tipo_quarto") == "two") == partilhado and not a.get("plataforma")
              and "estimadas" not in (a.get("total_base") or "")]
        _MED[chave] = statistics.median(vs) if len(vs) >= 15 else None
    return _MED[chave]


def inspecionar(a, todos, s=None, pasta=".", log=print):
    """Devolve (nivel, motivos_fortes, motivos_fracos). nivel: 'baixo' | 'médio' | 'alto'."""
    if a.get("plataforma") == "Residência":
        return "baixo", [], []
    t = (a.get("titulo") or "") + "\n" + (a.get("descricao") or "")
    fortes, fracos = [], []
    for rx, txt in FORTES:
        if rx.search(t):
            fortes.append(txt)
    for rx, txt in FRACOS:
        if rx.search(t):
            fracos.append(txt)
    # links para sites falsos
    listas = listas_burla(s, pasta, log) if s is not None else {}
    for d, parece in disfarcados_no_texto(t)[:3]:
        fortes.append(f"link para {d}, escrito com letras de outro alfabeto para parecer {parece} – não é o mesmo site")
    for d in sorted(dominios_no_texto(t))[:6]:
        b = _base(d)
        lista = na_lista(d, listas) if listas else None
        if lista:
            fortes.append(f"link para {d}, que está na lista de sites de burla da {lista}")
            continue
        if b in OFICIAIS or d in OFICIAIS:
            continue
        if b in ENCURTADORES or d in ENCURTADORES:
            fortes.append(f"link escondido por um encurtador ({d}) – não cliques")
            continue
        imita = imita_marca(d)
        if imita:
            fortes.append(f"link para {d}, que imita '{imita}' mas não é o site verdadeiro")
            continue
        dias = idade_dominio(s, d, pasta, log) if s is not None else None
        if dias is not None and dias < 180:
            fortes.append(f"link para {d}, um site registado há só {dias} dias")
        else:
            fracos.append(f"o anúncio manda-te para outro site ({d}) – confirma que é verdadeiro")
    # preço demasiado bom
    med = _mediana(todos, a.get("categoria"), a.get("tipo_quarto") == "two") if a.get("total") else None
    if med and a.get("total") and a["total"] < 0.6 * med:
        (fortes if a["total"] < 0.45 * med else fracos).append(
            f"preço muito abaixo do normal ({a['total']} zł; quartos parecidos custam ~{round(med)} zł)")
    # fotos iguais noutro site com outro preço/morada
    for x in a.get("fotos_outro_site") or []:   # muitas vezes é o mesmo senhorio com preços diferentes: só alerta
        fracos.append(f"as mesmas fotos aparecem noutro site com outro preço ou outra rua ({x}) – confirma que é o mesmo senhorio")
    # sinais fracos já calculados pelo radar
    if not a.get("rua") and not a.get("lat") and not a.get("coord"):
        fracos.append("não diz onde fica (nem rua nem mapa)")
    if a.get("plataforma") == "Reddit" and re.search(r"(?:deposit|kaucj|zaliczk)", t, re.I):
        fracos.append("post do Reddit a falar de caução – nunca pagues antes de ver e de assinar contrato")
    # telefone escrito no anúncio: há queixas dele na internet?
    a["telefones"] = telefones(t)
    for num in a["telefones"][:2]:
        g, txt = avaliar_telefone(s, num, pasta, log)
        if g == "forte":
            fortes.append(txt)
        elif g == "fraco":
            fracos.append(txt)
    nivel = "alto" if fortes or len(fracos) >= 3 else ("médio" if fracos else "baixo")
    return nivel, fortes, fracos


DICAS_SEGURANCA = (
    "🛡 <b>Regras do inspetor para não seres burlado</b>\n"
    "1. Nunca pagues nada antes de veres a casa (ao vivo ou por videochamada em direto, a pedir para abrir janelas e mostrar a rua).\n"
    "2. Paga só por transferência para uma conta polaca no nome de quem assina o contrato. Nunca Western Union, cripto, cartões-presente ou 'Airbnb fora do site'.\n"
    "3. Pede o contrato (umowa najmu) com o nome e o número do documento do senhorio, e confirma o dono no registo predial público: https://ekw.ms.gov.pl (pede-lhe o número da księga wieczysta).\n"
    "4. Senhorio 'no estrangeiro', chaves pelo correio, pressa ou preço muito baixo = burla quase certa.\n"
    "5. Confirma sempre o endereço do site: olx.pl, otodom.pl, housinganywhere.com… Um link parecido (olx-pl.com, otodom-oferta.net) é falso.\n"
    "6. Pesquisa as fotos no Google Imagens / Google Lens: se aparecerem noutra cidade ou noutro site com outro nome, é falso.\n"
    "7. Se tiveres dúvidas, reencaminha o anúncio ao bot: ele faz a inspeção."
)


# ---------- telefones (ktoto.info: base pública polaca de queixas sobre números) ----------
TEL_RX = re.compile(r"(?<![\d+])(?:\+?\s?48[\s.-]?)?((?:[4-8]\d|12)\d)[\s.-]?(\d{3})[\s.-]?(\d{3})(?![\d])")
OPINIOES_MAS = ("negatywny", "drażniący", "drazniacy")


def telefones(txt):
    """Números polacos (9 dígitos) escritos no texto do anúncio."""
    out = []
    for m in TEL_RX.finditer(txt or ""):
        n = "".join(m.groups())
        if n not in out:
            out.append(n)
    return out[:3]


def reputacao_telefone(s, num, pasta, log=print):
    """{'ocen', 'komentarzy', 'opiniao'} do ktoto.info (cache 7 dias). None = não consegui ver."""
    c = _cache_telefones()
    k = num
    if k in c and (c[k].get("visto") or "") > (dt.date.today() - dt.timedelta(days=7)).isoformat():
        return c[k].get("rep")
    rep = None
    try:
        r = s.get(f"https://www.ktoto.info/numer/{num}/", timeout=20)
        if 200 <= r.status_code < 300:
            t = r.text
            mo = re.search(r"Liczba (?:ocen|opinii):\s*(\d+)\.?\s*Przeważająca opinia:\s*([\wąćęłńóśźż]+)\.?\s*"
                           r"Liczba komentarzy:\s*(\d+)", t, re.I)
            if mo:
                rep = {"ocen": int(mo.group(1)), "opiniao": mo.group(2).lower(), "komentarzy": int(mo.group(3))}
        time.sleep(0.7)
    except Exception as e:
        log(f"ktoto.info falhou para o número terminado em {num[6:]}: {type(e).__name__}")
    if rep is not None:
        c[k] = {"rep": rep, "visto": dt.date.today().isoformat()}
    return rep


def avaliar_telefone(s, num, pasta, log=print):
    """(gravidade, texto): gravidade 'forte' | 'fraco' | 'ok' | '?'."""
    rep = reputacao_telefone(s, num, pasta, log) if s is not None else None
    fmt = f"terminado em {num[6:]}"      # este texto vai para ficheiros públicos: nunca leva o número inteiro
    if rep is None:
        return "?", f"não consegui verificar o telefone {fmt}"
    n = rep["ocen"] + rep["komentarzy"]
    if n == 0:
        return "ok", f"telefone {fmt}: sem queixas no ktoto.info"
    if rep["opiniao"] in OPINIOES_MAS:
        g = "forte" if n >= 3 else "fraco"
        return g, (f"o telefone {fmt} tem {rep['ocen']} avaliações/{rep['komentarzy']} comentários NEGATIVOS no "
                   "ktoto.info – procura lá o número antes de ligar")
    return "ok", f"telefone {fmt}: opinião '{rep['opiniao']}' no ktoto.info ({n} avaliações)"


# ============================================================================ fachadas (fotos e textos repetidos)
from .limpeza import _rua_base


# ============================================================================ fotos
def _dhash_img(im):
    im = im.convert("L").resize((9, 8))
    px = list(im.getdata())
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (1 if px[y * 9 + x] > px[y * 9 + x + 1] else 0)
    return bits


_SEM_PDQ = False


def _pdq_img(im):
    """PDQ, o hash de fotos que o Meta usa para encontrar imagens copiadas (aguenta recortes leves, mudanças de
    tamanho, compressão e marcas de água). Devolve 64 letras hex (256 bits) ou None se a foto for fraca demais
    (quase lisa) ou se a biblioteca não estiver instalada."""
    try:
        import numpy as np
        import pdqhash
    except ImportError:
        global _SEM_PDQ
        if not _SEM_PDQ:
            _SEM_PDQ = True
            print("Aviso: biblioteca pdqhash em falta (pip install -r requirements.txt) – fotos comparadas só com o dHash.")
        return None
    bits, qualidade = pdqhash.compute(np.asarray(im.convert("RGB")))
    if qualidade < 50:
        return None
    return format(int("".join("1" if b else "0" for b in bits), 2), "064x")


def hashes_foto(s, link):
    """(dHash 8×8, PDQ) de uma foto, com uma só descarga."""
    from io import BytesIO
    from PIL import Image
    url = re.sub(r";s=\d+x\d+", ";s=400x400", link.replace("{width}", "400").replace("{height}", "400"))
    r = s.get(url, timeout=20)
    r.raise_for_status()
    im = Image.open(BytesIO(r.content))
    return _dhash_img(im), _pdq_img(im)


def dhash(s, link):
    return hashes_foto(s, link)[0]


PDQ_LIMITE = 31   # bits diferentes (de 256) até onde duas fotos contam como a mesma (valor recomendado pelo Meta)


def fotos_em_comum(a, b):
    """Quantas fotos de a têm uma igual em b: pelo dHash (cópia quase exata) ou pelo PDQ (recortada, com outra
    compressão ou com marca de água)."""
    n = 0
    pb = [int(h, 16) for h in b.get("pdq") or [] if h]
    for i, h1 in enumerate(a.get("hashes") or []):
        if any(bin(h1 ^ h2).count("1") <= 6 for h2 in b.get("hashes") or []):
            n += 1
            continue
        pa = (a.get("pdq") or [])[i] if i < len(a.get("pdq") or []) else None
        if pa and any(bin(int(pa, 16) ^ x).count("1") <= PDQ_LIMITE for x in pb):
            n += 1
    return n


def conta_real(x):
    """O identificador da conta que publicou. Só o OLX o mostra: nos outros sites, o conta_id é o número do anúncio."""
    return x.get("conta_id") if (x.get("plataforma") or "OLX") == "OLX" else None


def publicado_antes(b, a, todos, mem):
    """b foi publicado antes de a? Um anúncio já apagado não guarda a data de criação: aí comparam-se os números do
    OLX, que crescem com o tempo (sem isto, o apagado parecia sempre o mais recente)."""
    da, db = ((todos.get(x["id"]) or {}).get("criado") or x.get("criado") for x in (a, b))
    na, nb = (int(x["id"]) if str(x["id"]).isdigit() else None for x in (a, b))
    if bool(da) != bool(db) and na and nb:
        return nb < na
    chave = lambda x, d: (d or "9", mem.get(str(x["id"]), {}).get("primeira_vez") or x.get("primeira_vez") or "9", str(x["id"]))
    return chave(b, db) < chave(a, da)


def detetar_duplicados(cand, todos, mem):
    """Fotos iguais entre contas diferentes (original vs. cópia), mesmo dono (mesmo telefone) e texto copiado.
    Preenche em cada candidato: dup_fotos, copiado_por, republicado, mesmo_dono, fotos_outro_site e dup_texto."""
    chaves = {str(k) for k in todos}
    com_hash = [b for b in list(cand) + [m for k, m in mem.items() if m.get("hashes") and k not in chaves] if b.get("hashes")]
    plat = lambda x: x.get("plataforma") or "OLX"
    for a in cand:
        a["dup_fotos"], a["dup_texto"], a["copiado_por"], a["fotos_outro_site"] = [], [], [], []
        a["mesmo_dono"], a["republicado"] = [], []
        vistos_dup = set()
        for b in com_hash:
            # mesma conta = mesmo dono; sem conta (portais fora do OLX) só se compara com outros sites,
            # porque uma agência repete o mesmo apartamento no mesmo portal e não sabemos que é ela
            mesma_conta = plat(a) == plat(b) and conta_real(a) == conta_real(b)
            if b["id"] == a["id"] or mesma_conta or b["id"] in vistos_dup:
                continue
            n_iguais = fotos_em_comum(a, b)
            iguais = n_iguais > 0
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
                ref = f"{b['id']} ({b.get('conta_nome', '?')}, {n_iguais} foto{'s' if n_iguais > 1 else ''} em comum)"
                try:
                    _tel = lambda x: set(telefones((x.get("titulo") or "") + " " + (x.get("descricao") or "")))
                    tel_comum = _tel(a) & _tel(todos.get(b["id"]) or b)
                except Exception:
                    tel_comum = set()
                if any({str(a["id"]), str(b["id"])} <= g for g in MESMO_DONO_CONFIRMADO):
                    tel_comum = {"confirmado"}
                if tel_comum:                          # o mesmo número nos dois = a mesma pessoa, não é cópia
                    a.setdefault("mesmo_dono", []).append(f"{b['id']} ({b.get('conta_nome', '?')})")
                    continue
                if not publicado_antes(b, a, todos, mem):
                    a["copiado_por"].append(ref)
                elif b["id"] not in todos and str(b["id"]) not in chaves:      # o primeiro já foi apagado: não há original à vista
                    a["republicado"].append(ref)
                else:
                    a["dup_fotos"].append(ref)
        for b in todos.values():
            if b["id"] != a["id"] and conta_real(a) and conta_real(b) not in (None, conta_real(a)) and len(a["assinatura"]) > 80 \
                    and b.get("assinatura") == a["assinatura"]:
                a["dup_texto"].append(f"{b['id']} ({b.get('conta_nome', '?')})")
# anúncios de contas diferentes que confirmaste serem do mesmo senhorio (mesmo telefone no "Pokaż numer")
MESMO_DONO_CONFIRMADO = [{"1115936411", "1118034759"}]   # um par na Szewska
