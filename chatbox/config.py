"""Paths and shared runtime limits. Runtime dependencies: Python standard library."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = PROJECT_ROOT / "web"
DEFAULT_DB = PROJECT_ROOT / "data" / "chat.db"
QUEUE_SIZE = 100
IO_TIMEOUT = 2.0
REQUEST_TIMEOUT = 10.0
