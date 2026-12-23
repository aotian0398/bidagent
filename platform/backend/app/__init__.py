# -*- coding: utf-8 -*-
"""BidAgent 平台后端。复用仓库根目录的 bidagent 核心模块。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
