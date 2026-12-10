# -*- coding: utf-8 -*-
"""Reenvia para o GRUPO do Telegram as casas boas que o radar tem agora:
   💚 VERDES – álbum com as fotos do anúncio + toda a informação + link
   💙 AZUIS  – toda a informação + link (o Telegram mostra a pré-visualização do anúncio)
   As cinzentas não são enviadas.
   python enviar_verdes.py --limpar   -> apaga primeiro as mensagens antigas do bot no grupo (últimas 48 h)."""
import json, os, re, subprocess, sys, time

PASTA = os.path.dirname(os.path.abspath(__file__))
os.chdir(PASTA)
sys.path.insert(0, PASTA)
try:
    subprocess.run(["git", "pull", "--ff-only", "-q"], timeout=60)
except Exception:
    pass
import requests
import radar_core as rc

ler = lambda f, d: json.load(open(f, encoding="utf-8")) if os.path.exists(f) else d
est = ler(os.path.join("dados", "estado.json"), {})
rc.TG["grupo"] = est.get("tg_grupo")
if not rc.TG["grupo"]:
    print("Ainda não há grupo registado – as mensagens vão para o teu chat privado.")
radar = ler(os.path.join("dados", "radar.json"), {})
quando = (ler(os.path.join("dados", "execucao.json"), {}).get("quando") or "?").replace("T", " às ")
cand = radar.get("candidatos", [])
rc.calcular_disponiveis(cand)
for a in cand:
    a["cor"] = rc.classificar(a)
ordem = lambda a: (-(a.get("pontos") or 0), a.get("total") or 9e9)
verdes = sorted([a for a in cand if a["cor"] == "99FF33"], key=ordem)
azuis = sorted([a for a in cand if a["cor"] == "8DB4E2"], key=ordem)

tok, chat = rc._tg_cfg()
base = f"https://api.telegram.org/bot{tok}/"
destino = rc.TG.get("grupo") or chat
S = rc.sessao()


def fotos(a, n=6):
    """Fotos do anúncio: no OLX vou buscá-las todas ao próprio anúncio; nos outros sites uso as que o radar guardou."""
    lista = list(a.get("fotos") or [])
    if not a.get("plataforma") and re.fullmatch(r"\d+", str(a.get("id"))):
        try:
            r = S.get(f"https://www.olx.pl/api/v1/offers/{a['id']}/", timeout=20)
            lista = [p.get("link", "") for p in r.json()["data"].get("photos", [])] or lista
        except Exception:
            pass
    out = []
    for f in lista:
        if f:
            out.append(re.sub(r";s=\d+x\d+", ";s=1000x750", f.replace("{width}", "1000").replace("{height}", "750")))
    return out[:n]


def album(a, legenda):
    fs = fotos(a)
    if len(fs) >= 2:
        media = [{"type": "photo", "media": f} for f in fs]
        media[0].update(caption=legenda if len(legenda) <= 1024 else legenda.split("\n")[0], parse_mode="HTML")
        try:
            r = requests.post(base + "sendMediaGroup", data={"chat_id": destino, "media": json.dumps(media),
                                                             "disable_notification": True}, timeout=60)
            if r.ok:
                return True
        except Exception:
            pass
    return rc.telegram(legenda if len(legenda) <= 1024 else legenda.split("\n")[0], fs[0] if fs else None,
                       silencioso=True, para="grupo") if fs else True


def texto_com_preview(t):
    try:
        r = requests.post(base + "sendMessage", data={"chat_id": destino, "text": t[:4000], "parse_mode": "HTML",
                                                      "disable_notification": True}, timeout=30)   # com pré-visualização
        return r.ok
    except Exception:
        return False


if "--limpar" in sys.argv:
    print("A apagar as mensagens antigas do bot no grupo...")
    try:
        r = requests.post(base + "sendMessage", data={"chat_id": destino, "text": "🧹 A limpar as mensagens antigas do radar…",
                                                      "disable_notification": True}, timeout=30).json()
        ultima = r["result"]["message_id"]
        for ini in range(max(1, ultima - 3000), ultima + 1, 100):
            ids = list(range(ini, min(ini + 100, ultima + 1)))
            requests.post(base + "deleteMessages", data={"chat_id": destino, "message_ids": json.dumps(ids)}, timeout=30)
            time.sleep(0.3)
    except Exception as e:
        print("Não consegui apagar tudo:", e)

rc.telegram(
    f"🏠 <b>Radar de casas – as melhores de agora</b> (pesquisa de {quando})\n"
    f"💚 {len(verdes)} verdes (com fotos) · 💙 {len(azuis)} azuis\n\n"
    "💶 = o que pagas por mês POR PESSOA (renda + despesas) · 🚶 = minutos a pé até à PK e ao Rynek · "
    "🛡 = risco de burla · 📄 = contrato (precisas de 1/03 a 30/06).\n"
    "Antes de pagar seja o que for: ver a casa (ao vivo ou videochamada) e ler o contrato.", para="grupo")
ok = True
if verdes:
    rc.telegram("💚 <b>VERDES – excelentes</b>", silencioso=True, para="grupo")
for i, a in enumerate(verdes, 1):
    msg = rc.mensagem(a, f"💚 Verde {i}/{len(verdes)}")
    ok &= album(a, msg)
    if len(msg) > 1024 or not fotos(a):           # a legenda do álbum só leva o título: informação completa a seguir
        ok &= texto_com_preview(msg)
    time.sleep(3)
if azuis:
    rc.telegram("💙 <b>AZUIS – muito interessantes</b>", silencioso=True, para="grupo")
for i, a in enumerate(azuis, 1):
    ok &= texto_com_preview(rc.mensagem(a, f"💙 Azul {i}/{len(azuis)}"))
    time.sleep(1.5)
rc.telegram("✅ Fim da lista. Daqui para a frente as casas novas chegam sozinhas, de hora a hora.", silencioso=True, para="grupo")
print(f"Enviadas: {len(verdes)} verdes e {len(azuis)} azuis." if ok else "Alguma mensagem falhou – vê o Telegram.")
