# -*- coding: utf-8 -*-
"""Envio para o Supabase: o que é enviado, só o que mudou, e falhas não perdem nada."""
import pytest

from radar import armazenamento as arm
from radar import privado
from radar import supabase as sb


class ClienteFalso:
    """Guarda o que seria enviado, em vez de falar com o Supabase."""
    def __init__(self, falhar_em=None):
        self.enviado = {}
        self.falhar_em = falhar_em

    def upsert(self, tabela, linhas, conflito):
        if tabela == self.falhar_em:
            raise RuntimeError("Supabase em baixo")
        self.enviado.setdefault(tabela, []).extend(linhas)


def _a(id_, preco, **k):
    a = {"id": id_, "url": f"https://x/{id_}", "titulo": f"Pokój {id_}", "categoria": 11, "preco": preco,
         "total": preco + 300, "primeira_vez": "2026-12-01T10:00", "distrito": "Krowodrza", "rua": "Mazowiecka",
         "coord": [50.07, 19.93], "kaucja": 1300, "quarto_m2": 12, "inspecao": ["fotos noutra conta"],
         "fotos": ["https://f/1.jpg"]}
    a.update(k)
    return a


def _exec(quando):
    return {"quando": quando, "ok": True, "local": False, "quartos": 500, "candidatos": 2, "novos_avisados": 1}


def _db(tmp_path):
    db = str(tmp_path / "radar.db")
    arm.gravar_db(_exec("2026-12-11T10:00"), {"OLX": {"n": 2, "codigos": [200]}},
                  {1: _a(1, 1300), 2: _a(2, 1500)}, [{"id": 1, "cor": "99FF33", "pontos": 90, "risco": "médio"}],
                  duracao_s=60, caminho=db)
    return db


def test_primeiro_envio_manda_tudo_no_formato_do_site(tmp_path):
    db = _db(tmp_path)
    c = ClienteFalso()
    n = sb.enviar(c, db)
    assert n == {"casas": 2, "precos_historico": 2, "execucoes": 1, "fontes_estado": 1}
    casa = next(x for x in c.enviado["casas"] if x["id"] == "1")
    assert casa["preco_zl"] == 1300 and casa["despesas_zl"] == 300 and casa["total_zl"] == 1600
    assert casa["risco"] == "medio"                      # sem acento, como o Supabase aceita
    assert casa["bairro"] == "Krowodrza" and casa["morada"] == "Mazowiecka"
    assert (casa["lat"], casa["lon"]) == (50.07, 19.93)
    assert casa["caucao_zl"] == 1300 and casa["m2"] == 12
    assert casa["sinais_burla"] == ["fotos noutra conta"] and casa["fotos"] == ["https://f/1.jpg"]
    assert casa["ativo"] is True and casa["cor"] == "99FF33" and casa["pontos"] == 90
    assert casa["primeiro_visto"] == "2026-12-01T10:00:00+00:00"     # hora de Lisboa com fuso
    assert c.enviado["execucoes"][0]["ok"] is True
    assert c.enviado["fontes_estado"][0] == {"quando": "2026-12-11T10:00:00+00:00", "fonte": "OLX", "n": 2,
                                             "codigos": ["200"]}


def test_contactos_vao_para_o_site_mas_nao_para_o_git(tmp_path):
    f = str(tmp_path / "radar.db")
    con = arm.ligar(f)
    a = _a(1, 1300, titulo="Pokój 600 100 200", descricao="WhatsApp +351 912 345 678, Ana@example.com", conta_nome="Ana")
    arm.gravar_anuncios(con, {"1": a}, "2026-12-01T10:00")
    # o senhorio tirou os contactos do texto: os antigos continuam guardados
    arm.gravar_anuncios(con, {"1": {**a, "titulo": "Pokój", "descricao": "Ładny"}}, "2026-12-01T11:00")
    con.commit()
    con.close()
    c = ClienteFalso()
    sb.enviar(c, f)
    (casa,) = c.enviado["casas"]
    assert casa["analise"]["contactos"] == {"telefones": ["600100200", "+351912345678"], "emails": ["ana@example.com"]}
    privado.limpar_base(f)
    texto = "".join(map(str, arm.ligar(f).execute("SELECT * FROM anuncios").fetchall()))
    assert "600100200" not in texto and "912345678" not in texto and "@" not in texto and "Ana" in texto


def test_segundo_envio_so_manda_o_que_mudou(tmp_path):
    db = _db(tmp_path)
    sb.enviar(ClienteFalso(), db)
    # nova pesquisa: casa 1 igual, casa 2 baixou o preço
    arm.gravar_db(_exec("2026-12-11T11:00"), {}, {1: _a(1, 1300), 2: _a(2, 1400)},
                  [{"id": 1, "cor": "99FF33", "pontos": 90, "risco": "médio"}], caminho=db)
    c = ClienteFalso()
    n = sb.enviar(c, db)
    assert [x["id"] for x in c.enviado["casas"]] == ["2"]
    assert n["precos_historico"] == 1 and c.enviado["precos_historico"][0]["preco_zl"] == 1400
    assert n["execucoes"] == 1


def test_casa_que_desaparece_fica_inativa(tmp_path):
    db = _db(tmp_path)
    sb.enviar(ClienteFalso(), db)
    arm.gravar_db(_exec("2026-12-11T17:00"), {}, {1: _a(1, 1300)},
                  [{"id": 1, "cor": "99FF33", "pontos": 90, "risco": "médio"}], caminho=db)
    c = ClienteFalso()
    sb.enviar(c, db)
    (casa,) = c.enviado["casas"]
    assert casa["id"] == "2" and casa["ativo"] is False and casa["removido_em"]


def test_falha_no_supabase_volta_a_tentar_na_proxima(tmp_path):
    db = _db(tmp_path)
    with pytest.raises(RuntimeError):
        sb.enviar(ClienteFalso(falhar_em="precos_historico"), db)
    c = ClienteFalso()
    n = sb.enviar(c, db)
    assert n["casas"] == 0                    # as casas já tinham chegado
    assert n["precos_historico"] == 2         # o histórico que falhou vai agora
    assert n["execucoes"] == 1


def test_sem_segredos_nao_faz_nada(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    assert sb.principal() == 0
    assert "nada enviado" in capsys.readouterr().out


def test_cliente_usa_so_o_cabecalho_apikey_e_nao_mostra_a_chave():
    class Resp:
        status_code = 401
        text = "Invalid API key"

    class Sessao:
        def __init__(self):
            self.headers, self.pedidos = {}, []

        def post(self, url, **k):
            self.pedidos.append((url, k))
            return Resp()

    s = Sessao()
    cli = sb.Supabase("https://abc.supabase.co/", "sb_secret_XYZ", sessao=s)
    assert s.headers["apikey"] == "sb_secret_XYZ" and "Authorization" not in s.headers
    with pytest.raises(RuntimeError) as e:
        cli.upsert("casas", [{"id": "1"}], "id")
    assert "sb_secret_XYZ" not in str(e.value)
    url, k = s.pedidos[0]
    assert url == "https://abc.supabase.co/rest/v1/casas" and k["params"] == {"on_conflict": "id"}
    assert "merge-duplicates" in k["headers"]["Prefer"]
