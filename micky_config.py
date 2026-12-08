"""Micky's settings, read by the scripts that need them. No AI.

- config.toml (yours, git-ignored): owner_email and board_slug. Copy config.example.toml to start.
- topics.toml (shared, in git): topic keys and labels. Keep it in step with the `topic` column of
  sources.csv; setup.py copies it into the board.
"""
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).parent


def _load(name):
    p = HERE / name
    return tomllib.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def config():
    c = _load("config.toml")
    missing = [k for k in ("owner_email", "board_slug") if not str(c.get(k, "")).strip() or "REPLACE" in str(c.get(k, ""))]
    if missing:
        sys.exit(f"config.toml is missing {', '.join(missing)}. Copy config.example.toml to config.toml and fill it in (see SETUP.md).")
    return c


def board_url():
    return "https://claude.ai/artifact/" + config()["board_slug"]


THEME_DEFAULTS = {
    "name": "Micky", "book_agent_name": "Lucky",
    "accent": "#0B6E4F", "accent_soft": "#E2EFE8", "ink": "#18211D", "muted": "#56625C",
    "bg": "#F6F5F0", "surface": "#FDFDFA", "line": "#E2E1D8", "highlight": "#C8EE5A",
    "font_sans": '"Instrument Sans", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
    "font_mono": '"JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace',
    "fonts_url": "",
}


def theme():
    """[theme] from config.toml over the defaults (empty values keep the default)."""
    t = dict(THEME_DEFAULTS)
    t.update({k: v for k, v in _load("config.toml").get("theme", {}).items() if str(v).strip()})
    return t


def topics():
    """{key: label} from topics.toml."""
    return dict(_load("topics.toml").get("topics", {}))
