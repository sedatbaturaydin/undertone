"""Skor yapılandırmasının yüklenmesi.

Ağırlıklar kodda sabit değil: DESIGN_NOTES §1.7 golden dataset üzerinde kalibrasyon
şart koşuyor ve sabit değerler Faz 6'da ayarlanamaz olurdu. Yükleme deseni 2C'nin
ontology yüklemesiyle aynı (packages/domain-data + lru_cache).
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_CONFIG_FILE = "scoring_config.v1.json"


def _data_dir() -> Path:
    # parents: [0]=recommendation [1]=services [2]=app [3]=api [4]=apps [5]=repo kökü
    # (metadata/ontology.py ile aynı desen; iki paketin ayrı kopya tutması bu repoda
    # yerleşik — metadata/http.py ile spotify/http.py de öyle.)
    return Path(__file__).resolve().parents[5] / "packages" / "domain-data"


@lru_cache(maxsize=1)
def scoring_config() -> dict:
    return json.loads((_data_dir() / _CONFIG_FILE).read_text(encoding="utf-8"))
