# -*- coding: utf-8 -*-
"""O inspetor de burlas passou para radar/inspetor.py. Este nome continua a funcionar
(`import inspetor` devolve o mesmo módulo, com o mesmo estado)."""
import sys

from radar import inspetor as _m

sys.modules[__name__] = _m
