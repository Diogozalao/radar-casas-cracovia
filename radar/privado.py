# -*- coding: utf-8 -*-
"""O que não pode ir para o GitHub: telefones e emails que os senhorios escrevem nos anúncios.

O repositório é público, por isso os ficheiros de dados/ saem daqui sem números. O inspetor precisa deles de uma
pesquisa para a outra (queixas do número, mesmo dono em duas contas): os textos completos ficam em dados/privado/,
que está no .gitignore e só passa de pesquisa em pesquisa pela cache do GitHub Actions, cifrada (cofre.sh).

Uma impressão digital (sha256) também não serve para publicar: há poucos números possíveis e testam-se todos em segundos.
"""
import json
import os
import re
import sqlite3
import sys

from .armazenamento import F_DB, gravar_json, ler_json
from .config import DADOS

PASTA_PRIVADA = os.path.join(DADOS, "privado")
MARCA = "[contacto escondido]"
_ANTES = r"(?<![^\W_])(?<![/-])(?<!\d[.,])"      # não apanha o meio de um número maior, de uma data ou de um endereço
CONTACTO = re.compile("|".join((
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",                                                     # email
    r"(?<![\w+])(?:\+|00)\s?[1-9]\d{0,2}(?:[\s.\-/()]{0,2}\d){7,12}(?!\d)",               # +48 600 100 200, +351 912 345 678
    _ANTES + r"(?:48[\s.-]?)?(?:[4-8]\d|12)\d[\s.-]{0,3}\d{3}[\s.-]{0,3}\d{3}(?!\d)",     # 600100200, 600-100-200
    _ANTES + r"[4-8](?:[\s.\-/]{1,3}\d){8}(?!\d)",                                        # 6 0 0 1 0 0 2 0 0
    _ANTES + r"[4-8]\d{2}(?:[\s.\-/]{1,3}\d{2}){3}(?!\d)",                                # 600 10 02 00
    _ANTES + r"\(?12\)?[\s.-]\d{3}[\s.-]\d{2}[\s.-]\d{2}(?!\d)",                          # fixo de Cracóvia: 12 345 67 89
)))
SEM_ESPACOS = re.compile(r"\S+")


def esconder(texto):
    return CONTACTO.sub(MARCA, texto)


def limpar(obj):
    """Cópia de um objeto JSON sem contactos nos textos. Endereços, números de anúncio e impressões digitais de fotos
    são palavras únicas e ficam como estão."""
    if isinstance(obj, dict):
        return {k: limpar(v) for k, v in obj.items() if k != "tel_hash"}
    if isinstance(obj, list):
        return [limpar(v) for v in obj]
    if isinstance(obj, str) and (not SEM_ESPACOS.fullmatch(obj) or "@" in obj and not obj.startswith("http")):
        return esconder(obj)
    return obj


def _ficheiro(nome):
    return os.path.join(PASTA_PRIVADA, nome)


def gravar_estado(caminho, est):
    """Grava a memória sem contactos; os textos completos da cache dos portais vão para a pasta privada."""
    publico = limpar(est)
    completos = {}
    for url, d in (est.get("cache_detalhes") or {}).items():
        if publico["cache_detalhes"][url] != d:
            completos[url] = {k: d[k] for k in d if publico["cache_detalhes"][url].get(k) != d[k]}
    os.makedirs(PASTA_PRIVADA, exist_ok=True)
    gravar_json(_ficheiro("textos.json"), completos, compacto=True)
    gravar_json(caminho, publico, compacto=True)


def ler_estado(caminho, padrao):
    est = ler_json(caminho, padrao)
    cache = est.get("cache_detalhes") or {}
    completos = ler_json(_ficheiro("textos.json"), {})
    for url in list(cache):
        if MARCA not in json.dumps(cache[url], ensure_ascii=False):
            continue
        if url in completos:
            cache[url].update(completos[url])
        else:
            del cache[url]          # sem a parte privada: o anúncio volta a ser lido no portal
    return est


def ler_telefones():
    return ler_json(_ficheiro("telefones.json"), {})


def gravar_telefones(reputacoes):
    os.makedirs(PASTA_PRIVADA, exist_ok=True)
    gravar_json(_ficheiro("telefones.json"), reputacoes, compacto=True)


def limpar_base(caminho=None):
    """Tira os contactos e as impressões digitais dos telefones da base que vai para o git. Corre depois de a base
    completa ficar guardada na cache; o VACUUM apaga também o que o SQLite deixa nas páginas livres."""
    con = sqlite3.connect(caminho or F_DB)
    mudados = 0
    for k, titulo, rua, conta, analise in con.execute("SELECT id, titulo, rua, conta_nome, analise FROM anuncios").fetchall():
        novo = [limpar(x) if x else x for x in (titulo, rua, conta)]
        nova = json.dumps(limpar(json.loads(analise)), ensure_ascii=False, separators=(",", ":")) if analise else analise
        if novo != [titulo, rua, conta] or nova != analise:
            con.execute("UPDATE anuncios SET titulo=?, rua=?, conta_nome=?, analise=? WHERE id=?", (*novo, nova, k))
            mudados += 1
    con.commit()
    con.execute("VACUUM")
    con.close()
    return mudados


if __name__ == "__main__":
    if os.path.exists(F_DB):
        print(f"radar.db: {limpar_base()} anúncios sem contactos.")
    sys.exit(0)
