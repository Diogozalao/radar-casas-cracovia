# -*- coding: utf-8 -*-
"""O cofre leva a base e os contactos de uma pesquisa para a outra sem que se leiam na cache pública."""
import os
import shutil
import subprocess

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pytestmark = pytest.mark.skipif(os.name == "nt" or not shutil.which("openssl"), reason="só corre no Linux (GitHub Actions)")


@pytest.fixture
def pasta(tmp_path):
    shutil.copy(os.path.join(RAIZ, "cofre.sh"), tmp_path)
    (tmp_path / "dados" / "privado").mkdir(parents=True)
    (tmp_path / "dados" / "radar.db").write_text("base completa 600 100 200")
    (tmp_path / "dados" / "privado" / "textos.json").write_text("tel 600 100 200")
    return tmp_path


def cofre(pasta, acao, chave="chave-de-teste"):
    return subprocess.run(["bash", str(pasta / "cofre.sh"), acao], env={**os.environ, "CHAVE_COFRE": chave},
                          capture_output=True, text=True)


def test_fecha_e_abre(pasta):
    assert cofre(pasta, "fechar").returncode == 0
    d = pasta / "dados"
    assert (d / "cofre.enc").read_bytes().startswith(b"Salted__")
    shutil.rmtree(d / "privado")
    (d / "radar.db").write_text("a do git")
    assert cofre(pasta, "abrir").returncode == 0
    assert (d / "radar.db").read_text() == "base completa 600 100 200"
    assert (d / "privado" / "textos.json").read_text() == "tel 600 100 200"
    assert not (d / "cofre.enc").exists()


def test_chave_errada_fica_a_base_do_git(pasta):
    cofre(pasta, "fechar")
    (pasta / "dados" / "radar.db").write_text("a do git")
    r = cofre(pasta, "abrir", "outra")
    assert r.returncode == 0 and "::warning::" in r.stdout
    assert (pasta / "dados" / "radar.db").read_text() == "a do git"


def test_sem_chave_nao_guarda_nada(pasta):
    assert cofre(pasta, "fechar", "").returncode != 0
    assert not (pasta / "dados" / "cofre.enc").exists()
