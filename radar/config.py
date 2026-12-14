# -*- coding: utf-8 -*-
"""Critérios do Diogo, coordenadas, pastas/ficheiros de dados, relógio e utilidades comuns."""
import datetime as dt
import math
import os
import sys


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
    "fontes_extra": True,
    # Reddit desligado (12/2026): o Reddit passou a bloquear o acesso sem conta de programador (dava sempre
    # 404/429). Para voltar a ligar é preciso a API oficial (criar uma "app" de programador no Reddit, grátis)
    # e mudar isto para True.
    "reddit": False,         # Otodom, Gratka, Morizon, HousingAnywhere, Spotahome, Uniplaces, Erasmusu, Reddit, residências...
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

PASTA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # pasta do projeto
LOCAL = "--local" in sys.argv
# RADAR_DADOS: outra pasta de dados (ex.: cópia temporária para testar sem mexer em dados/)
DADOS = os.environ.get("RADAR_DADOS") or os.path.join(PASTA, "local" if LOCAL else "dados")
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
    agora = dt.datetime.now(TZ) if TZ else dt.datetime.now()   # hora real (antes ficava sempre a do início)
    linha = f"[{agora:%Y-%m-%d %H:%M}] {msg}"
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


def _ok(r):
    return r is not None and 200 <= r.status_code < 400


def haversine(a, b):
    R = 6371000
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def _int(x):
    try:
        return int(str(x).replace(" ", ""))
    except Exception:
        return None


SESSAO = {"s": None}
