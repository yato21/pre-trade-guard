"""Сборщик стакана: вспомогательный инструмент для датасета модели, не часть приложения.

Запуск из корня репозитория: `python3 -m tools.collector [--once]`.
Пакет импортирует общий разбор стакана и MCP-клиент из backend, поэтому добавляет его в sys.path.
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2] / "backend"
if _BACKEND.is_dir() and str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
