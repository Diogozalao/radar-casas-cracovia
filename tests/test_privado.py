# -*- coding: utf-8 -*-
"""Os ficheiros que vão para o GitHub não levam telefones nem emails (números inventados)."""
import json
import re
import sqlite3
import subprocess

import pytest

from radar import privado as P


@pytest.mark.parametrize("texto", [
    "Zadzwoń 600 100 200", "tel.600100200", "tel:600-100-200", "(+48) 600 100 200", "+48600100200", "0048 600 100 200",
    "WhatsApp +351 912 345 678", "6 0 0 1 0 0 2 0 0", "600 10 02 00", "12 345 67 89", "anna.k@example.com", "600.100.200", "6/0/0/1/0/0/2/0/0_lub_6/0/0/1/0/0/3/0/0",
])
def test_esconde(texto):
    s = P.esconder(texto)
    assert P.MARCA in s and len(re.sub(r"\D", "", s)) <= 4, s


@pytest.mark.parametrize("texto", [
    "1300 zł + 250 zł czynsz, 14 m2", "od 01.03.2027 do 30.06.2027", "kod 31-155 Kraków", "ul. Długa 84/12", "1200-1400 zł",
    "15 min a pé (1,2 km)", "50.0713, 19.9437",
])
def test_nao_estraga_o_resto(texto):
    assert P.esconder(texto) == texto


def test_ids_enderecos_e_fotos_ficam():
    d = {"notificados": ["611222333"], "url": "https://www.olx.pl/d/600100200", "pdq": ["a600100200f"], "id": 600100200}
    assert P.limpar(d) == d
    assert P.limpar({"tel_hash": ["ab"], "x": 1}) == {"x": 1}


def test_memoria_sem_contactos_mas_o_radar_nao_os_perde(tmp_path, monkeypatch):
    monkeypatch.setattr(P, "PASTA_PRIVADA", str(tmp_path / "privado"))
    f = str(tmp_path / "estado.json")
    est = {"cache_detalhes": {"u1": {"descricao": "Pokój, tel. 600 100 200", "preco": 900}, "u2": {"descricao": "Ładny pokój"}}}
    P.gravar_estado(f, est)
    assert "600 100 200" not in open(f, encoding="utf-8").read()
    assert est["cache_detalhes"]["u1"]["descricao"].endswith("200")      # quem gravou continua com o texto completo
    assert P.ler_estado(f, {}) == est
    (tmp_path / "privado" / "textos.json").unlink()                      # cache do Actions perdida: volta a ler o anúncio
    assert list(P.ler_estado(f, {})["cache_detalhes"]) == ["u2"]


def test_base_que_vai_para_o_git(tmp_path):
    f = str(tmp_path / "radar.db")
    con = sqlite3.connect(f)
    con.execute("CREATE TABLE anuncios (id TEXT, titulo TEXT, rua TEXT, conta_nome TEXT, analise TEXT)")
    con.execute("INSERT INTO anuncios VALUES ('1', 'Pokój 600 100 200', NULL, 'Ola', ?)",
                (json.dumps({"tel_hash": ["abcdef"], "fortes": ["telefone 600 100 200: ok"], "preco": 900}),))
    con.execute("INSERT INTO anuncios VALUES ('2', 'Ładny pokój', 'Długa', 'Jan', NULL)")
    con.commit(), con.close()
    assert P.limpar_base(f) == 1
    bruto = open(f, "rb").read()
    assert b"600 100 200" not in bruto and b"abcdef" not in bruto
    con = sqlite3.connect(f)
    assert con.execute("SELECT titulo, conta_nome FROM anuncios WHERE id='2'").fetchone() == ("Ładny pokój", "Jan")


def test_a_pasta_privada_esta_fora_do_git():
    r = subprocess.run(["git", "check-ignore", "dados/privado/textos.json"], capture_output=True, text=True)
    assert r.returncode in (0, 128), "dados/privado/ tem de estar no .gitignore"


def test_numero_sozinho_no_titulo_ou_no_nome():
    d = P.limpar({"titulo": "600100200", "conta_nome": "600-100-200", "conta_id": "600100200"})
    assert d == {"titulo": P.MARCA, "conta_nome": P.MARCA, "conta_id": "600100200"}


def test_ultima_barreira_antes_do_git(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"titulo": "Pokój 600 100 200"}), encoding="utf-8")
    (tmp_path / "b.json").write_text(json.dumps({"titulo": "Pokój 14 m2"}), encoding="utf-8")
    assert P.rever_publicos(str(tmp_path)) == ["a.json"]
    assert P.rever_publicos(str(tmp_path)) == []
    assert "600" not in (tmp_path / "a.json").read_text(encoding="utf-8")


@pytest.mark.parametrize("texto,tel,mail", [
    ("tel. +48 600 100 200 lub 600-100-200", ["600100200"], None),
    ("0048600100200", ["600100200"], None),
    ("0044 7911 123456", ["+447911123456"], None),
    ("Kaucja 1300 zł, od 01.03.2027, 31-155 Kraków", None, None),
    ("A.B@Example.com https://x.pl/600100200", None, ["a.b@example.com"]),
])
def test_contactos(texto, tel, mail):
    c = P.contactos(texto) or {}
    assert c.get("telefones") == tel and c.get("emails") == mail
    assert P.limpar({"contactos": c}) == {}


def test_esconde_tudo_o_que_reconhece_como_contacto():
    from radar import privado as P
    for t in ("Pokój, tel600100200", "WhatsApp/600100200 pisz", "pisz: ana (at) example.com", "ana[małpa]example.com ok",
              "ana (at) example (dot) com", "tel. 600 100 200", "48600100200x"):
        x = P.esconder(t)
        assert P.MARCA in x and "600100200" not in x and "example" not in x, t
        assert P.contactos(x) is None
    for t in ("https://www.olx.pl/d/oferta/x-CID3-ID600100200.html ładny", "czynsz 1200 zł, 14 m2, od 01.03.2027", "Kraków (at the centre)"):
        assert P.esconder(t) == t
