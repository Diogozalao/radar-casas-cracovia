# -*- coding: utf-8 -*-
"""Envia os dados do radar para o Supabase do site (ver radar/supabase.py). Corre no GitHub Actions."""
import sys

from radar.supabase import principal

if __name__ == "__main__":
    sys.exit(principal())
