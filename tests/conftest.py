# -*- coding: utf-8 -*-
"""Configuração comum dos testes: sem rede e sem Telegram.

Nenhum teste pode falar com a internet (OLX, Telegram, ktoto.info...): qualquer ligação de rede falha
logo, e as funções do Telegram são substituídas por uma versão que só guarda as mensagens numa lista.
"""
import os
import socket
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)


class SemRede(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    def recusar(*a, **k):
        raise SemRede("os testes não podem usar a rede")
    monkeypatch.setattr(socket.socket, "connect", recusar)
    monkeypatch.setattr(socket.socket, "connect_ex", recusar)
    monkeypatch.setattr(socket, "create_connection", recusar)
    monkeypatch.setattr(socket, "getaddrinfo", recusar)


@pytest.fixture(autouse=True)
def telegram_falso(monkeypatch):
    """Substitui o envio para o Telegram: devolve a lista das mensagens que teriam sido enviadas."""
    import radar_core
    enviadas = []

    def falso(texto, foto=None, silencioso=False, para=None):
        enviadas.append({"texto": texto, "foto": foto, "para": para})
        return True
    alvos = [radar_core]
    try:                                  # depois da divisão em módulos, o envio vive em radar.saidas
        from radar import saidas
        alvos.append(saidas)
    except ImportError:
        pass
    for m in alvos:
        monkeypatch.setattr(m, "telegram", falso)
        monkeypatch.setattr(m, "_tg_cfg", lambda: (None, None))
    return enviadas


@pytest.fixture(autouse=True)
def registo_temporario(monkeypatch, tmp_path):
    """O registo do pc_sync vai para uma pasta temporária: os testes não escrevem no local/sync_log.txt verdadeiro
    (antes apareciam lá linhas como "Reddit: 8 posts novos enviados para o grupo" que eram só dos testes)."""
    import pc_sync
    monkeypatch.setattr(pc_sync, "F_LOG", str(tmp_path / "sync_log_teste.txt"))


@pytest.fixture
def inspetor_limpo(monkeypatch, tmp_path):
    """Inspetor com a cache de domínios/telefones vazia numa pasta temporária (não toca em dados/)."""
    import inspetor
    monkeypatch.setattr(inspetor, "F_DOM", str(tmp_path / "dominios.json"))
    monkeypatch.setattr(inspetor, "_DOM", {})
    monkeypatch.setattr(inspetor, "_MED", {})
    monkeypatch.setattr(inspetor, "_TEL", {})
    return inspetor


class Resposta:
    def __init__(self, texto="", codigo=200, json_=None):
        self.text, self.status_code, self._json = texto, codigo, json_
        self.content = texto.encode("utf-8")
        self.headers = {"content-type": "application/json" if json_ is not None else "text/html"}

    def json(self):
        return self._json


class SessaoFalsa:
    """Imita requests.Session: devolve respostas preparadas por URL (pedaço do endereço → Resposta)."""

    def __init__(self, respostas=None):
        self.respostas = respostas or {}
        self.pedidos = []

    def get(self, url, **k):
        self.pedidos.append(url)
        for pedaco, r in self.respostas.items():
            if pedaco in url:
                return r
        return Resposta("", 404)

    post = get


@pytest.fixture
def sessao_falsa():
    return SessaoFalsa
