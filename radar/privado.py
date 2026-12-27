# -*- coding: utf-8 -*-
"""O que não pode ir para o GitHub: telefones e emails que os senhorios escrevem nos anúncios.

Não se perdem: ficam na base completa (cifrada entre pesquisas), servem para comparar anúncios e seguem para o Supabase,
onde só as contas aprovadas do site os leem. Só as cópias que vão para o repositório saem sem eles.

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
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
ESTRANGEIRO = re.compile(r"(?<![\w+])(?:\+|00)\s?(?!48)[1-9]\d{0,2}(?:[\s.\-/()]{0,2}\d){7,12}(?!\d)")
POLACO = re.compile(r"(?<![\d+])(?:(?:\+|00)?\s?48[\s.-]?)?((?:[4-8]\d|12)\d)[\s.-]?(\d{3})[\s.-]?(\d{3})(?!\d)")
ARROBA = re.compile(r"[\w.+-]+\s?[(\[{]\s?(?:at|małpa|malpa|arroba)\s?[)\]}]\s?[\w-]+(?:\s?(?:\.|[(\[{]\s?(?:dot|kropka)\s?[)\]}])\s?[\w-]+)+", re.I)
PRIVADAS = ("tel_hash", "contactos")
SEM_ESPACOS = re.compile(r"\S+")
ESCRITOS = ("titulo", "descricao", "rua", "conta_nome")      # campos que o senhorio escreve: aqui até uma palavra só pode ser o número


def esconder(texto):
    """Esconde tudo o que contactos() reconhece, também colado a uma palavra ("tel600…", "WhatsApp/600…"), e emails
    disfarçados ("ana (at) sitio.pl"). Os endereços web ficam como estão: têm números que não são telefones."""
    texto = CONTACTO.sub(MARCA, texto)
    partes = re.split(r"(https?://\S+)", texto)
    return "".join(x if i % 2 else ARROBA.sub(MARCA, POLACO.sub(MARCA, x)) for i, x in enumerate(partes))


def contactos(texto, antes=None):
    """Telefones e emails escritos no anúncio, mais os que já lá estiveram (antes). None se nunca houve nenhum."""
    t = re.sub(r"https?://\S+", " ", texto or "")
    tel = ["".join(m.groups()) for m in POLACO.finditer(t)]
    tel += ["+" + re.sub(r"\D", "", m).removeprefix("00") for m in ESTRANGEIRO.findall(t)]
    antes = antes or {}
    d = {"telefones": list(dict.fromkeys(tel + (antes.get("telefones") or [])))[:5],
         "emails": list(dict.fromkeys([e.lower() for e in EMAIL.findall(t)] + (antes.get("emails") or [])))[:5]}
    return {k: v for k, v in d.items() if v} or None


def limpar(obj):
    """Cópia de um objeto JSON sem contactos nos textos. Endereços, números de anúncio e impressões digitais de fotos
    são palavras únicas e ficam como estão."""
    if isinstance(obj, dict):
        return {k: esconder(v) if k in ESCRITOS and isinstance(v, str) else limpar(v)
                for k, v in obj.items() if k not in PRIVADAS}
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
        novo = [esconder(x) if x else x for x in (titulo, rua, conta)]
        nova = json.dumps(limpar(json.loads(analise)), ensure_ascii=False, separators=(",", ":")) if analise else analise
        if novo != [titulo, rua, conta] or nova != analise:
            con.execute("UPDATE anuncios SET titulo=?, rua=?, conta_nome=?, analise=? WHERE id=?", (*novo, nova, k))
            mudados += 1
    con.commit()
    con.execute("VACUUM")
    con.close()
    return mudados


def rever_publicos(pasta=None):
    """Última barreira antes do git: volta a passar pelos ficheiros públicos e esconde o contacto que tenha escapado.
    Devolve os nomes dos ficheiros corrigidos (nunca os números)."""
    pasta = pasta or DADOS
    corrigidos = []
    for nome in sorted(f for f in os.listdir(pasta) if f.endswith(".json")):
        caminho = os.path.join(pasta, nome)
        antes = ler_json(caminho, None)
        depois = limpar(antes)
        if depois != antes:
            gravar_json(caminho, depois, compacto=True)
            corrigidos.append(nome)
    return corrigidos


if __name__ == "__main__":
    if "--base" in sys.argv:
        if os.path.exists(F_DB):
            print(f"radar.db: {limpar_base()} anúncios sem contactos.")
    else:
        maus = rever_publicos()
        print("Ficheiros públicos sem contactos." if not maus else "AVISO: escondi contactos que tinham escapado em " + ", ".join(maus))
    sys.exit(0)
