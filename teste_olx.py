# -*- coding: utf-8 -*-
"""Teste rápido: que formas de ligação o OLX aceita a partir deste PC? (resultado em local/teste_olx.json)"""
import json, os, subprocess, sys, time

PASTA = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(PASTA, "local"), exist_ok=True)
API = "https://www.olx.pl/api/v1/offers/?offset=0&limit=5&category_id=11&region_id=4&city_id=8959&sort_by=created_at:desc"
HTML = "https://www.olx.pl/nieruchomosci/stancje-pokoje/krakow/"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
NAV = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
       "Accept-Language": "pl-PL,pl;q=0.9,en-US;q=0.8,en;q=0.7", "Upgrade-Insecure-Requests": "1",
       "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"', "sec-ch-ua-mobile": "?0",
       "sec-ch-ua-platform": '"Windows"', "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate",
       "Sec-Fetch-Site": "none", "Sec-Fetch-User": "?1"}
XHR = dict(NAV, **{"Accept": "application/json, text/plain, */*", "Referer": HTML, "Sec-Fetch-Dest": "empty",
                   "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"})
XHR.pop("Upgrade-Insecure-Requests"); XHR.pop("Sec-Fetch-User")
res = {}


def guarda(nome, codigo, corpo):
    ok = codigo == 200 and (('"data"' in corpo) or ("__PRERENDERED_STATE__" in corpo))
    res[nome] = {"codigo": codigo, "ok": ok, "inicio": corpo[:120]}
    print(f"{'OK ' if ok else 'NÃO'}  {nome}: {codigo}")


try:
    import requests
    s = requests.Session()
    for nome, url, h in (("requests_api_simples", API, {"User-Agent": UA}), ("requests_api_browser", API, XHR),
                         ("requests_html_browser", HTML, NAV)):
        try:
            r = s.get(url, headers=h, timeout=20); guarda(nome, r.status_code, r.text)
        except Exception as e:
            guarda(nome, -1, str(e))
        time.sleep(1)
    # depois de visitar a página, a API com os cookies recebidos
    try:
        s.get(HTML, headers=NAV, timeout=20); time.sleep(1)
        r = s.get(API, headers=XHR, timeout=20); guarda("requests_api_com_cookies", r.status_code, r.text)
    except Exception as e:
        guarda("requests_api_com_cookies", -1, str(e))
except ImportError:
    pass

for nome, url in (("curl_windows_api", API), ("curl_windows_html", HTML)):
    try:
        args = ["curl.exe" if os.name == "nt" else "curl", "-s", "-L", "--compressed", "-A", UA, "-H",
                "Accept-Language: pl-PL,pl;q=0.9", "-w", "\n%{http_code}", url]
        out = subprocess.run(args, capture_output=True, timeout=30).stdout.decode("utf-8", "ignore")
        corpo, _, cod = out.rpartition("\n")
        guarda(nome, int(cod or -1), corpo)
    except Exception as e:
        guarda(nome, -1, str(e))

try:
    subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--quiet", "curl_cffi"], timeout=300)
    from curl_cffi import requests as cr
    for nome, url in (("curl_cffi_api", API), ("curl_cffi_html", HTML)):
        try:
            r = cr.get(url, impersonate="chrome", timeout=20); guarda(nome, r.status_code, r.text)
        except Exception as e:
            guarda(nome, -1, str(e))
        time.sleep(1)
except Exception as e:
    res["curl_cffi"] = {"erro": str(e)[:200]}
    print("curl_cffi não instalou:", e)

with open(os.path.join(PASTA, "local", "teste_olx.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print("\nResultado guardado em local\\teste_olx.json – podes fechar esta janela.")
