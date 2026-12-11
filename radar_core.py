# -*- coding: utf-8 -*-
"""
Radar de quartos em Cracóvia – núcleo (corre na nuvem com GitHub Actions; no PC só se a nuvem falhar)

Em cada execução:
  1. Percorre TODOS os quartos de Cracóvia no OLX (para saber o que continua ativo) e
     apartamentos inteiros com 3+ quartos (para dividir com amigos).
  2. Aplica os critérios do Diogo (ver CRITERIOS) lendo os anúncios em polaco.
  3. Mede minutos a pé até à PK e ao Rynek (OpenStreetMap/OSRM), paragens de elétrico/
     autocarro e supermercados perto (Overpass/OpenStreetMap).
  4. Procura sinais de fachada (fotos repetidas noutras contas, texto copiado, conta nova...).
  5. Procura promoções/ofertas de grupo nas residências privadas.
  6. Guarda tudo em dados/*.json e avisa no Telegram.

Uso:  python radar_core.py              (pasta dados/ – nuvem)
      python radar_core.py --local      (pasta local/ – modo de reserva no PC)
      python radar_core.py --teste-telegram

O código vive no pacote radar/ (config, armazenamento, fontes, limpeza, localizacao, inspetor,
avaliacao, saidas, recolha). Este ficheiro é a fachada: reexporta tudo o que o pc_sync.py, o
enviar_verdes.py, o workflow e os testes usam, para continuarem a funcionar como antes.
"""
from radar.config import (  # noqa: F401
    AGORA, AGORA_ISO, API, BBOX, CRITERIOS, DADOS, DISTRITOS, EUR, F_ESTADO, F_EXEC, F_GEO, F_LOG, F_OFERTAS,
    F_OSM, F_RADAR, LOCAL, NOMINATIM, OSRM, OVERPASS, PASTA, PK, RESIDENCIAS, RYNEK, SESSAO, TZ, UA, UA_OSM,
    _int, _ok, haversine, log,
)
from radar.armazenamento import (  # noqa: F401
    ESQUEMA, F_DB, gravar_anuncios, gravar_db, gravar_execucao, gravar_json, ler_json, ligar,
)
from radar.limpeza import (  # noqa: F401
    NAO_RUA, NUM, NUM_PL, R, RUA_RX, RUA_TIT, RX, RX_NIEZALEZNE, RX_OFERECE, RX_SALON, RX_SEM_SALON,
    RX_SYPIALNIE, _NUM, _extrair_rua, _num_pl, _rua_base, analisar, extrair_rua, info_quartos, limpar,
    numero, quartos_reais, variantes_rua,
)
from radar.fontes import (  # noqa: F401
    CLIENTE, NAV, OUTRAS_CIDADES, PAGINAS, PROMO_LIXO, PROMO_RX, cambio_do_dia, estado_pagina, normalizar,
    normalizar_pagina, promocoes, sessao, varrer, varrer_paginas,
)
from radar.localizacao import (  # noqa: F401
    PRECISAO_TXT, arredores, carregar_osm, geocodificar, link_maps, longe_do_mapa, minutos_a_pe, precisao,
)
from radar.inspetor import (  # noqa: F401
    MESMO_DONO_CONFIRMADO, detetar_duplicados, dhash,
)
from radar.avaliacao import (  # noqa: F401
    ALERTAS_FORTES, CORES, avaliar, calcular_disponiveis, classificar, passa_filtros,
)
from radar.saidas import (  # noqa: F401
    ZEROS_PARA_AVISO, verificar_saude_fontes,
    BOLAS, F_README, ORDEM_AVISO, PRECO_EUR, PRECO_TXT, TG, URL_RX, _md, _tg_cfg, avisar_fontes_novas,
    avisar_reddit, boas_vindas_grupo, esc, escrever_readme, foto_url, linha_curta, lista_completa,
    membro_do_grupo, mensagem, processar_telegram, registar_grupo, responder_numero, resumo_diario,
    resumo_fontes, silencio, telegram,
)
from radar.recolha import (  # noqa: F401
    guardar_na_base,
    INICIO, executar, main,
)
from radar import inspetor  # noqa: F401,E402

if __name__ == "__main__":
    main()
