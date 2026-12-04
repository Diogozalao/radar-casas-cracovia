# -*- coding: utf-8 -*-
"""Envia para o grupo do Telegram todas as casas VERDES da última pesquisa (com fotos e contas)."""
import json, os, subprocess, sys, time

PASTA = os.path.dirname(os.path.abspath(__file__))
os.chdir(PASTA)
sys.path.insert(0, PASTA)
try:
    subprocess.run(["git", "pull", "--ff-only", "-q"], timeout=60)
except Exception:
    pass
import radar_core as rc

ler = lambda f, d: json.load(open(f, encoding="utf-8")) if os.path.exists(f) else d
est = ler(os.path.join("dados", "estado.json"), {})
rc.TG["grupo"] = est.get("tg_grupo")
radar = ler(os.path.join("dados", "radar.json"), {})
quando = (ler(os.path.join("dados", "execucao.json"), {}).get("quando") or "?").replace("T", " às ")
verdes = sorted([a for a in radar.get("candidatos", []) if a.get("cor") == "99FF33"],
                key=lambda a: (-(a.get("pontos") or 0), a.get("total") or 9999))
if not verdes:
    print("Não há casas verdes na última pesquisa.")
    sys.exit()

cab = (f"💚 <b>As {len(verdes)} casas VERDES do radar</b> (pesquisa de {quando} UTC)\n\n"
       "Como ler:\n"
       "💶 = o que pagas por mês, por pessoa (renda + despesas). “despesas estimadas” = o anúncio não diz, "
       "pergunta ao senhorio\n"
       "🚪 = quartos que te alugam / quartos da casa (“1 de 3” = 1 quarto numa casa de 3)\n"
       "🚶 = minutos a pé até à PK e ao Rynek\n\n"
       "Antes de pagar caução ou reserva: ver o quarto (ao vivo ou videochamada) e ler o contrato.")
ok = rc.telegram(cab, para="grupo")
for i, a in enumerate(verdes, 1):
    ok &= rc.telegram(rc.mensagem(a, f"💚 {i}/{len(verdes)}"), rc.foto_url(a), silencioso=True, para="grupo")
    time.sleep(1.5)
rc.telegram("✅ Fim da lista. Para afastar uma casa, pinta-a de vermelho no Radar_Casas_Cracovia.xlsx.",
            silencioso=True, para="grupo")
print(f"Enviadas {len(verdes)} casas verdes para o Telegram." if ok else "Alguma mensagem falhou – vê o Telegram.")
