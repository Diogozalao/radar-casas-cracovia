# -*- coding: utf-8 -*-
"""Telegram (grupo): todas as casas VERDES + top 6 AZUIS + top 5 casas com 2 ou mais quartos livres.
   python enviar_verdes.py --limpar   -> apaga primeiro as mensagens antigas do bot no grupo (últimas 48 h)."""
import json, os, subprocess, sys, time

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
    a["cor"] = rc.classificar(a)                    # regras atuais (verde ≤ 20 min a pé, azul ≤ 25)
CAMBIO = rc.CRITERIOS["cambio"]
eur = lambda a: a["total"] / CAMBIO if a.get("total") else 9e9
pior = lambda a: max(a.get("min_pk") or 0, a.get("min_rynek") or 0)
ordem = lambda a: (-(a.get("pontos") or 0), eur(a))
por_id = {a["id"]: a for a in cand}


def casa(a):                                        # mesma casa = mesmo senhorio + mesma rua (ou o próprio anúncio)
    return tuple(sorted([a["id"]] + list(a.get("mesma_casa") or [])))


def sem_repetidos(lista):
    vistos, out = set(), []
    for a in lista:
        if casa(a) not in vistos:
            vistos.add(casa(a))
            out.append(a)
    return out


def texto(a, titulo):
    t = rc.mensagem(a, titulo)
    outros = [por_id[i] for i in (a.get("mesma_casa") or []) if i in por_id]
    if outros:
        t += "\n\n<b>Outros quartos do mesmo senhorio nesta rua:</b>"
        for b in sorted(outros, key=eur)[:5]:
            t += f"\n• {b['total']} zł ≈ {rc.EUR(b['total'])} € – {b['url']}"
    return t


verdes = sem_repetidos(sorted([a for a in cand if a["cor"] == "99FF33"], key=ordem))
azuis = sem_repetidos(sorted([a for a in cand if a["cor"] == "8DB4E2"], key=ordem))[:6]
juntos = sem_repetidos(sorted([a for a in cand if (a.get("disponiveis") or 0) >= 2 and a["cor"] in ("99FF33", "8DB4E2")
                               and not a.get("longo") and eur(a) <= rc.CRITERIOS["max_eur"]
                               and (not a.get("local_exato") or pior(a) <= rc.CRITERIOS["min_a_pe_azul"])],
                              key=ordem))[:5]

tok, chat = rc._tg_cfg()
base = f"https://api.telegram.org/bot{tok}/"
destino = rc.TG.get("grupo") or chat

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

ok = rc.telegram(
    f"🏠 <b>Radar de casas – lista atualizada</b> (pesquisa de {quando} UTC)\n\n"
    f"💚 {len(verdes)} verdes · 💙 top {len(azuis)} azuis · 👥 top {len(juntos)} para irem juntos\n\n"
    "Como ler:\n"
    "💶 o que pagas por mês, POR PESSOA (renda + despesas). “despesas estimadas” = o anúncio não diz\n"
    "🚶 minutos a pé até à PK e ao Rynek (verde ≤ 20 min, azul ≤ 25 min)\n"
    "🚪 quartos que te alugam / quartos da casa (o OLX conta a sala como “pokój” – já descontei)\n"
    "👥 quartos livres na mesma casa (2+ = dá para ti e para o Gabriel)\n"
    "📄 contrato – precisas de 1 março a 30 junho (4 meses; 5 no máximo)\n\n"
    "Antes de pagar caução ou reserva: ver o quarto (ao vivo ou videochamada) e ler o contrato.", para="grupo")
for titulo, lista, emoji in (("💚 <b>VERDES</b> – excelentes", verdes, "💚"),
                             ("💙 <b>TOP 6 AZUIS</b> – muito interessantes", azuis, "💙"),
                             ("👥 <b>TOP 5 PARA IREM JUNTOS</b> – 2 ou mais quartos livres na mesma casa", juntos, "👥")):
    rc.telegram(titulo + ("" if lista else "\n(nenhuma neste momento)"), silencioso=True, para="grupo")
    for i, a in enumerate(lista, 1):
        ok &= rc.telegram(texto(a, f"{emoji} {i}/{len(lista)}"), rc.foto_url(a), silencioso=True, para="grupo")
        time.sleep(1.5)
rc.telegram("✅ Fim. Para afastar uma casa, pinta-a de vermelho no Radar_Casas_Cracovia.xlsx.", silencioso=True, para="grupo")
print(f"Enviadas: {len(verdes)} verdes, {len(azuis)} azuis, {len(juntos)} para irem juntos." if ok
      else "Alguma mensagem falhou – vê o Telegram.")
