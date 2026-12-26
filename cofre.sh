#!/usr/bin/env bash
# Fecha e abre os dados que passam de pesquisa em pesquisa pela cache do GitHub Actions.
# Num repositório público, qualquer pessoa que abra um pull request consegue ler essa cache: por isso a base completa
# (dados/radar.db) e os contactos dos anúncios (dados/privado/) só lá entram cifrados.
# Uso: CHAVE_COFRE=... ./cofre.sh fechar | abrir
set -euo pipefail
cd "$(dirname "$0")/dados"
: "${CHAVE_COFRE:?falta a chave do cofre}"
export CHAVE_COFRE
CIFRA=(openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -md sha256 -pass env:CHAVE_COFRE)

case "${1:-}" in
  fechar)
    lista=()
    [ -f radar.db ] && lista+=(radar.db)
    [ -d privado ] && lista+=(privado)
    [ ${#lista[@]} -gt 0 ] || { echo "Nada para guardar."; exit 0; }
    tar -cz "${lista[@]}" | "${CIFRA[@]}" -salt -out cofre.enc
    ;;
  abrir)
    [ -f cofre.enc ] || { echo "Ainda não há cofre."; exit 0; }
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp" cofre.enc' EXIT
    # só substitui os ficheiros se o cofre abrir inteiro (chave mudada ou ficheiro estragado: fica a base do git)
    if "${CIFRA[@]}" -d -in cofre.enc | tar -xz -C "$tmp"; then
      cp -r "$tmp"/. .
    else
      echo "::warning::O cofre não abriu: esta pesquisa parte da base guardada no repositório."
    fi
    ;;
  *) echo "Uso: ./cofre.sh fechar | abrir" >&2; exit 2 ;;
esac
