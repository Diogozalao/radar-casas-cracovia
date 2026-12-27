# -*- coding: utf-8 -*-
"""Mapas: geocodificação (Nominatim), minutos a pé (OSRM), arredores (Overpass) e precisão da morada."""
import datetime as dt
import os
import re
import time
import unicodedata
from functools import lru_cache

from .config import AGORA, BBOX, CRITERIOS, DADOS, F_OSM, NOMINATIM, OSRM, OVERPASS, PK, RYNEK, UA_OSM, _ok, haversine, log
from .armazenamento import gravar_json, ler_json
from .limpeza import variantes_rua


# ============================================================================ mapas
def longe_do_mapa(c, a, limite=2500):
    """A rua encontrada fica a mais de 2,5 km do ponto que o próprio OLX mostra no mapa? Então a rua foi mal lida."""
    if not a.get("lat") or not a.get("lon"):
        return False
    try:
        return haversine(tuple(c[:2]), (a["lat"], a["lon"])) > limite
    except Exception:
        return False


F_RUAS = os.path.join(DADOS, "ruas.json")
MARGEM_RUA = 700           # metros para lá da ponta da rua: mais do que isto já não é "nesta rua"
TITULOS_RUA = {"ul", "ulica", "ulicy", "al", "aleja", "alei", "os", "osiedle", "osiedlu", "gen", "generala", "ks", "ksiedza",
               "sw", "swietego", "swietej", "dr", "doktora", "prof", "profesora", "plk", "pulkownika", "mjr", "majora", "pl", "plac"}


def _palavras(nome):
    """"ul. gen. Augusta Fieldorfa-Nila" → ("augusta", "fieldorfa", "nila")"""
    s = unicodedata.normalize("NFD", (nome or "").lower().replace("ł", "l"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return tuple(p for p in re.findall(r"[a-z0-9]+", s) if p not in TITULOS_RUA)


@lru_cache(maxsize=1)
def _indice_ruas():
    """As ruas e osiedla de Cracóvia do OpenStreetMap (dados/ruas.json: nome, ponto do meio, metros até à ponta, bairro),
    procuradas pelo fim do nome: os anúncios escrevem só "Fieldorfa Nila"."""
    exatas, finais = {}, {}
    for nome, lat, lon, raio, _bairro in ler_json(F_RUAS, []):
        p = _palavras(nome)
        if not p:
            continue
        exatas.setdefault(p, []).append((lat, lon, raio))
        for i in range(1, len(p)):
            if len(p[i]) > 2:
                finais.setdefault(p[i:], []).append((lat, lon, raio))
    return exatas, finais


def rua_conhecida(rua, perto=None):
    """(lat, lon, raio) da rua, ou None se não a conheço. Com vários sítios do mesmo nome, vale o que tiver o ponto
    "perto" dentro da sua zona; sem esse ponto não escolho nenhum."""
    nome = (rua or "").split(",")[0].strip()
    if nome.startswith("Kraków "):                             # "Kraków Łagiewniki": é um bairro
        return None
    nome = re.sub(r"(?<=[a-ząćęłńóśźż])[A-Z]$", "", nome)      # "PrandotyC", texto colado do anúncio
    sem_numero = re.sub(r"\s+\d+\s*[a-zA-Z]?(?:/\d+)?$", "", nome)
    exatas, finais = _indice_ruas()
    for v in [nome, *variantes_rua(sem_numero)]:               # o nome inteiro primeiro: "Dywizjonu 303"
        p = _palavras(v)
        for indice in (exatas, finais):
            if p in indice:
                if len(indice[p]) == 1:
                    return indice[p][0]
                r = min(indice[p], key=lambda r: haversine(r[:2], tuple(perto))) if perto else None
                return r if r and haversine(r[:2], tuple(perto)) <= r[2] + MARGEM_RUA else None
    return None


def tem_numero(rua):
    """A morada traz o número da porta? ("Dywizjonu 303" é o nome da rua, não um número)"""
    return bool(re.search(r"\d", rua or "")) and _palavras(rua) not in _indice_ruas()[0]


def fora_da_rua(c, rua):
    """O ponto fica longe de mais para ser nesta rua? (só quando conheço a rua)"""
    r = rua_conhecida(rua, c)
    return bool(r and c and haversine(tuple(c), r[:2]) > r[2] + MARGEM_RUA)


def rua_no_titulo(a):
    """O título diz a rua? Então a rua não foi apanhada por engano no meio da descrição ("5 min da ul. X")."""
    titulo = {p for t in re.findall(r"[\w-]+", a.get("titulo") or "") for v in variantes_rua(t) for p in _palavras(v)}
    nome = re.sub(r"\s+\d+\w?$", "", (a.get("rua") or "").split(",")[0])
    return any(p and p[-1] in titulo for p in map(_palavras, variantes_rua(nome)))


def localizar(a, c):
    """Escolhe entre o ponto da morada (c, do Nominatim) e o mapa do anúncio. Devolve o ponto da morada, ou None para
    usar o mapa do anúncio. Quando os dois não batem certo, a["local_duvida"] explica porquê."""
    a.pop("local_duvida", None)
    mapa = (a["lat"], a["lon"]) if a.get("lat") and a.get("lon") else None
    rua = rua_conhecida(a.get("rua"), c or mapa)
    if rua and c and mapa and not longe_do_mapa(c, a) and longe_do_mapa(rua, a, 2500 + rua[2]):
        rua = None                       # o mapa do anúncio dá razão ao Nominatim: é outra rua com nome parecido
    if rua:
        meio = [rua[0], rua[1]]
        # o Nominatim às vezes acerta no nome mas noutro sítio (uma praça, uma estátua) ou dá a ponta errada da rua
        if c is None or fora_da_rua(c, a["rua"]) or (
                mapa and not tem_numero(a["rua"]) and haversine(tuple(meio), mapa) < haversine(tuple(c), mapa)):
            c = meio
    if c is None or not longe_do_mapa(c, a, 2500 + (rua[2] if rua else 0)):
        return c
    if rua and rua_no_titulo(a):
        a["local_duvida"] = "a rua do título e o mapa do anúncio não batem certo – uso a rua; confirma a morada"
        return c
    a["local_duvida"] = "⚠ a rua e o mapa do anúncio não batem certo – uso o mapa; confirma a morada"
    return None


DIAS_REPETIR_MORADA = 14   # uma morada que o Nominatim não encontrou volta a ser tentada passados estes dias
LIXO_FIM_RUA = re.compile(r"\s+(?:(?i:do|od|dla|na|w|z|blisko|okolica|przytulny|klimatyczny|posiadamy|dom|bezp\w*)|"
                          r"[A-ZŁŚŻŹĆÓĘĄŃ]{2,})$")
NOME_PROPRIO = re.compile(r"[A-ZŁŚŻŹĆÓĘĄŃ]\w+(?:a|ego)")      # Feliksa, Józefa, Walerego… (nome antes do apelido)


def em_cache(cache, rua):
    """A morada já tem resposta válida em cache? (as falhas antigas expiram, para serem tentadas outra vez)"""
    if rua not in cache:
        return False
    v = cache[rua]
    if isinstance(v, list):
        return True
    if isinstance(v, dict) and v.get("sem"):
        try:
            return (AGORA.date() - dt.date.fromisoformat(v["sem"])).days < DIAS_REPETIR_MORADA
        except ValueError:
            return False
    return False            # None (formato antigo, sem data): tenta outra vez uma vez


def variantes_geo(rua):
    """Formas a pedir ao Nominatim: as de variantes_rua e, se falharem, sem o resto da frase nem palavras soltas
    no fim ("Dąbska Do" → "Dąbska", "Aleja Pokoju. Doskonała" → "Aleja Pokoju"), "Alei X" → "Aleja X" e só o
    apelido ("Feliksa Wróbla" → "Wróbla", "Eljasza Walerego Radzikowskiego" → "Radzikowskiego")."""
    vs = list(variantes_rua(rua))
    limpa = re.split(r"\.\s", (rua or "").strip())[0].strip(" .,")
    while True:
        mais_curta = LIXO_FIM_RUA.sub("", limpa).strip(" .,")
        if mais_curta == limpa or not mais_curta:
            break
        limpa = mais_curta
    if limpa and limpa != rua:
        vs += variantes_rua(limpa)
    for v in list(vs):
        if re.match(r"(?i)alei\s", v):
            vs.append(re.sub(r"(?i)^alei\s", "Aleja ", v))
        m = re.match(r"((?:\S+\s+)+?)([A-ZŁŚŻŹĆÓĘĄŃ][\w-]+(?:\s+\d{1,3}[a-zA-Z]?)?)$", v)
        if m and len(m.group(2).split()[0]) >= 4 and all(
                NOME_PROPRIO.fullmatch(p) and p.lower() not in ("aleja", "ulica", "osiedla") for p in m.group(1).split()):
            vs.append(m.group(2))
    return list(dict.fromkeys(vs))


def geocodificar(s, cache, rua):
    if not rua:
        return None
    if em_cache(cache, rua):
        return cache[rua] if isinstance(cache[rua], list) else None
    res, falhou = None, False
    for v in variantes_geo(rua):
        try:
            r = s.get(NOMINATIM, params={"q": f"{v}, Kraków, Polska", "format": "json", "limit": 1},
                      headers={"User-Agent": UA_OSM}, timeout=20)
            time.sleep(1.1)  # política do Nominatim: 1 pedido/segundo
            if not _ok(r):
                falhou = True
                continue
            j = r.json()
        except Exception:
            falhou = True
            continue
        if j:
            lat, lon = float(j[0]["lat"]), float(j[0]["lon"])
            if BBOX[0] <= lat <= BBOX[2] and BBOX[1] <= lon <= BBOX[3]:
                res = [lat, lon]
                break
    if res:
        cache[rua] = res
    elif not falhou:
        # o Nominatim respondeu e não conhece a morada: não pergunto outra vez durante DIAS_REPETIR_MORADA dias.
        # (antes, um erro de rede ou um 429 também ficava gravado como "não existe" para sempre)
        cache[rua] = {"sem": AGORA.date().isoformat()}
    return res


def minutos_a_pe(s, pontos, prazo=None):
    """pontos: lista de (lat, lon). Devolve [(min_pk, m_pk, min_rynek, m_rynek, aprox)] via OSRM (perfil a pé).
    aprox=True: o OSRM falhou (ou passou o prazo, em time.time()) e o valor é a distância em linha reta × 1,3 –
    fica marcado para ser calculado outra vez na pesquisa seguinte. Depois da primeira falha não tento mais
    lotes nesta chamada (cada falha custa 40 s e a pesquisa na nuvem tem 45 min)."""
    out, falhou = [], False
    for i in range(0, len(pontos), 50):
        lote = pontos[i:i + 50]
        n = len(lote)
        if not falhou and (prazo is None or time.time() < prazo):
            coords = ";".join(f"{lo:.6f},{la:.6f}" for la, lo in lote) + f";{PK[1]},{PK[0]};{RYNEK[1]},{RYNEK[0]}"
            try:
                r = s.get(OSRM + coords, params={"sources": ";".join(map(str, range(n))),
                                                  "destinations": f"{n};{n + 1}", "annotations": "duration,distance"},
                          headers={"User-Agent": UA_OSM}, timeout=40)
                j = r.json()
                res = []
                for k, (la, lo) in enumerate(lote):
                    d, m = j["durations"][k], j["distances"][k]
                    if None in (d[0], d[1], m[0], m[1]):    # este ponto não tem caminho (ilha, zona fechada): só ele fica aproximado
                        dp, dr = haversine((la, lo), PK) * 1.3, haversine((la, lo), RYNEK) * 1.3
                        res.append((round(dp / 80), round(dp), round(dr / 80), round(dr), True))
                        continue
                    res.append((round(d[0] / 60), round(m[0]), round(d[1] / 60), round(m[1]), False))
                out += res
                time.sleep(1)
                continue
            except Exception as e:
                falhou = True
                log(f"OSRM falhou ({e}); uso a distância em linha reta (volto a tentar na próxima pesquisa).")
        for la, lo in lote:
            dp, dr = haversine((la, lo), PK) * 1.3, haversine((la, lo), RYNEK) * 1.3
            out.append((round(dp / 80), round(dp), round(dr / 80), round(dr), True))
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


def precisao(a):
    """Quão certa é a localização: 'exata' (número da porta ou pino exato do anúncio), 'rua' (só o nome da rua:
    o ponto é algures na rua), 'zona' (círculo aproximado do mapa do OLX) ou None (não sei)."""
    if not a.get("coord"):
        return None
    if a.get("mapa_exato") and a.get("lat") and list(a["coord"]) == [a["lat"], a["lon"]]:
        return "exata"
    if a.get("local_exato"):
        rua = rua_conhecida(a.get("rua"), a["coord"])
        so_o_meio = rua and list(a["coord"]) == [rua[0], rua[1]]
        return "exata" if tem_numero(a.get("rua")) and not so_o_meio else "rua"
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
