# -*- coding: utf-8 -*-
"""Anúncios de exemplo para os testes (no formato de radar_core.normalizar)."""
import radar_core as rc

TEXTO_BASE = ("Pokój do wynajęcia dla studenta, 14 m2, łóżko 140x200, kuchnia z płytą indukcyjną i lodówką, "
              "pralka, internet. Umowa na kilka miesięcy, od marca. Czynsz 1300 zł + media 200 zł.")


def anuncio(id_, conta, criado, **extra):
    a = {"id": id_, "url": f"https://www.olx.pl/d/oferta/pokoj-ID{id_}.html", "titulo": f"Pokój ul. Długa {id_ % 50 + 1}",
         "descricao": TEXTO_BASE, "categoria": 11, "preco": 1300, "czynsz": None, "pref": None, "tipo_quarto": "one",
         "quartos_apto": None, "m2_apto": None, "construcao": None, "mobilado": None, "distrito": "Krowodrza",
         "lat": 50.07, "lon": 19.93, "mapa_exato": False, "fotos": ["f1", "f2", "f3", "f4"],
         "conta_id": conta, "conta_nome": f"Conta {conta}", "conta_desde": "2020-01-01", "empresa": False,
         "criado": criado, "estado": "active"}
    a.update(extra)
    rc.analisar(a)
    a.update(coord=[50.07, 19.93], local_exato=True, min_pk=10, min_rynek=12, m_pk=800,
             primeira_vez="2026-12-01T10:00", base=False)
    return a


def avaliar_e_classificar(a, todos):
    a["alertas"], a["fortes"], a["pontos"] = rc.avaliar(a, todos)
    a["cor"] = rc.classificar(a)
    return a
