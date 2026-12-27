# -*- coding: utf-8 -*-
import datetime as dt

from radar import verificacao as V

HOJE = dt.date(2026, 12, 26)


def base(**kw):
    a = {"id": "1", "titulo": "Pokój 1-os.", "descricao": "Ładny pokój.", "categoria": 11, "distrito": "Krowodrza",
         "total": 1300, "rua": "Długa 84", "coord": [50.07, 19.93], "lat": 50.07, "lon": 19.93, "local_exato": True,
         "fotos": ["a", "b", "c", "d"], "hashes": [1], "conta_id": 7, "conta_desde": "2019-01-01"}
    a.update(kw)
    return a


def todos_com(a, n=10):
    t = {str(i): {"id": str(i), "total": 1300, "categoria": 11, "distrito": "Krowodrza", "conta_id": 100 + i} for i in range(2, n + 2)}
    t[a["id"]] = a
    return t


def estado(v, k):
    return next(x["estado"] for x in v["criterios"] if x["id"] == k)


def test_casa_normal_sem_sinais():
    a = base()
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert len(v["criterios"]) == 16
    assert v["burla"] == "sem-sinais" and v["conta"] == "parece-verdadeira"


def test_fotos_noutra_conta_nunca_sao_ok():
    a = base(copiado_por=["999 (Ana, 3 fotos em comum)"])
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "fotos_outra_conta") == "suspeito"
    a = base(dup_fotos=["999 (Ana, 3 fotos em comum)"])
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "fotos_outra_conta") == "falha" and v["burla"] == "atencao"      # um sinal indireto não é prova
    a = base(republicado=["999 (Ana, 3 fotos em comum)"])
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "fotos_anuncio_apagado") == "falha" and v["burla"] == "atencao"


def test_provavel_burla_precisa_de_provas():
    burla = lambda **k: V.verificar(a := base(**k), todos_com(a), hoje=HOJE)["burla"]
    assert burla(descricao="Pay the deposit before viewing via Western Union.") == "provavel"           # um sinal direto chega
    assert burla(dup_fotos=["5 (Ana)"], total=500) == "provavel"                                       # dois sinais fortes
    assert burla(dup_fotos=["5 (Ana)"], conta_desde="2026-12-10", fotos=["a"]) == "provavel"           # um forte e dois fracos
    assert burla(total=500) == burla(dup_texto=["5 (Ana)"]) == "atencao"
    assert burla(descricao="Nr konta: PL 61 1090 1014 0000 0712 1981 2874") in ("atencao", "sem-sinais")


def test_sem_comparar_as_fotos_nao_diz_que_nao_ha_sinais():
    a = base(hashes=None)
    assert V.verificar(a, todos_com(a), hoje=HOJE)["burla"] == "incompleta"
    a = base(hashes=None, fotos=["a"])                                      # com um sinal, continua a pedir atenção
    assert V.verificar(a, todos_com(a), hoje=HOJE)["burla"] == "atencao"


def test_quarto_partilhado_barato_pode_ser_preco_por_pessoa():
    a = base(total=550, tipo_quarto="two")
    todos = {k: {**x, "tipo_quarto": "two"} for k, x in todos_com(a).items()}
    v = V.verificar(a, todos, hoje=HOJE)
    assert estado(v, "preco_bairro") == "suspeito"
    assert "por pessoa" in next(x["detalhe"] for x in v["criterios"] if x["id"] == "preco_bairro")


def test_os_detalhes_nao_chamam_burlao_a_ninguem():
    a = base(dup_fotos=["5 (Ana)"], republicado=["6 (Rui)"], dup_texto=["5 (Ana)"], total=500, conta_desde="2026-12-10")
    assert not any("burl" in x["detalhe"].lower() for x in V.verificar(a, todos_com(a), hoje=HOJE)["criterios"])


def test_portal_sem_conta_nao_acusa_texto_repetido():
    a = base(plataforma="Morizon", conta_id="Morizon:1", conta_desde="")                # conta_id aqui é o n.º do anúncio
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "texto_copiado") == "?" and estado(v, "conta_espalhada") == "?"


def test_mesmo_telefone_continua_a_ser_alerta():
    a = base(mesmo_dono=["5 (Ana)"])
    assert estado(V.verificar(a, todos_com(a), hoje=HOJE), "fotos_outra_conta") == "suspeito"


def test_frases_de_burla():
    a = base(descricao="I am currently abroad, keys will be sent by courier. Pay the deposit before viewing via Western Union.")
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "sem_visita") == "falha" and estado(v, "dinheiro_antes") == "falha"


def test_conta_nova_e_espalhada_e_telefone_estrangeiro():
    a = base(conta_desde="2026-12-10", descricao="Call +44 7700 900123")
    t = todos_com(a)
    for i, d in enumerate(["Podgórze", "Bieżanów", "Nowa Huta", "Dębniki", "Czyżyny"]):
        t[f"c{i}"] = {"id": f"c{i}", "conta_id": 7, "distrito": d}
    v = V.verificar(a, t, hoje=HOJE)
    assert estado(v, "conta_nova") == "suspeito"
    assert estado(v, "conta_espalhada") == "suspeito"
    assert estado(v, "telefone_estrangeiro") == "suspeito"
    assert v["conta"] == "suspeita" and v["burla"] == "provavel"


def test_preco_bom_demais_no_bairro():
    a = base(total=500)
    assert estado(V.verificar(a, todos_com(a), hoje=HOJE), "preco_bairro") == "falha"
    a = base(total=500, categoria=15)
    assert estado(V.verificar(a, todos_com(a), hoje=HOJE), "preco_bairro") == "?"


def test_outros_portais_sem_dados_de_conta():
    a = base(plataforma="Otodom", conta_id=None, conta_desde=None)
    v = V.verificar(a, todos_com(a), hoje=HOJE)
    assert estado(v, "conta_nova") == "?" and estado(v, "conta_espalhada") == "?"


def test_lista_cert_polska(tmp_path):
    from radar import inspetor as I
    lista = {"olx-dostawa.pl", "platnosc-kurier.com"}
    assert I.na_lista_cert("pagamento.olx-dostawa.pl", lista)
    assert I.na_lista_cert("platnosc-kurier.com", lista)
    assert not I.na_lista_cert("olx.pl", lista)
    # sem internet: usa a cópia guardada
    (tmp_path / "cert_dominios.txt").write_text("olx-dostawa.pl\n", encoding="utf-8")
    I._LISTAS = None

    class Falha:
        def get(self, *a, **k):
            raise OSError("sem rede")
    assert I.lista_cert(Falha(), str(tmp_path), log=lambda *_: None) == {"olx-dostawa.pl"}
    I._LISTAS = None


def test_letras_disfarcadas_e_punycode():
    from radar import inspetor as I
    assert I.disfarcados_no_texto("Płatność na оlx.pl/pay") == [("оlx.pl", "olx.pl")]
    p = "оlx.pl".encode("idna").decode()
    assert I.disfarcados_no_texto(f"zapłać: {p}/x") == [(p, "olx.pl")]
    assert I.disfarcados_no_texto("Mieszkanie Kraków, ul. Długa, kraków.pl, olx.pl") == []


def test_varias_listas(tmp_path):
    from radar import inspetor as I
    (tmp_path / "cert_dominios.txt").write_text("olx-dostawa.pl\n", encoding="utf-8")
    (tmp_path / "phishdb_dominios.txt").write_text("otodom-pay.site\nolx-dostawa.pl\n", encoding="utf-8")
    I._LISTAS = None

    class Falha:
        def get(self, *a, **k):
            raise OSError("sem rede")
    ls = I.listas_burla(Falha(), str(tmp_path), log=lambda *_: None)
    assert I.na_lista("x.otodom-pay.site", ls) == "Phishing.Database"
    assert I.na_lista("olx-dostawa.pl", ls) == "CERT Polska"
    I._LISTAS = None


def test_conta_com_dezenas_de_casas_e_agencia_nao_burla():
    a = base()
    t = todos_com(a)
    for i in range(25):
        t[f"g{i}"] = {"id": f"g{i}", "conta_id": 7, "distrito": f"B{i % 10}"}
    assert estado(V.verificar(a, t, hoje=HOJE), "conta_espalhada") == "ok"


def test_verificacao_vai_para_a_analise_do_site():
    import json
    from radar import armazenamento as A
    d = json.loads(A._analise({"id": "1", "verificacao": {"burla": "atencao", "criterios": []}, "tel_hash": ["ab"]}))
    assert d["verificacao"]["burla"] == "atencao" and d["tel_hash"] == ["ab"]
