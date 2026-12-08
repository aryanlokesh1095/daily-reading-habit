"""Install Micky's Claude Code pieces with your values. Python 3.11+, standard library only.

What it does:
  1. Reads config.toml (copy config.example.toml first) for owner_email and board_slug.
  2. Asks for your Gmail connector's tool prefix (optional) and the Python path to use.
  3. Copies, with your values filled in:
       claude/agents/*.md                     -> ~/.claude/agents/
       claude/hooks/micky_mail_guard.py       -> ~/.claude/hooks/
       claude/scheduled-tasks/.../SKILL.md    -> ./build/micky-daily-reading-prompt.md (paste it into the
                                                 scheduled task you create in the app; see SETUP.md)
       lucky/claude/scheduled-tasks/*         -> ./build/bookshelf-*-prompt.md (only when lucky = true)
       board/micky-board.html                 -> ./build/micky-board.html, with your [theme] (name, colors,
                                                 fonts), topics.toml and the Bookshelf switch applied: publish this one
  4. Prints the settings.json hook entry to add by hand.
It never overwrites an existing file unless you pass --force, and it never edits settings.json.

Usage:  python setup.py [--force] [--gmail-prefix mcp__<id>__] [--python <path>]
"""
import argparse, json, re, shutil, sys, tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME_CLAUDE = Path.home() / ".claude"


def fill(text, values):
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", text)
    if left:
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    return text


def write(dest, text, force):
    if dest.exists() and not force:
        print(f"  skip (exists; use --force to replace): {dest}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    print(f"  wrote {dest}")


CSS_VARS = {"accent": "--accent", "accent_soft": "--accent-soft", "ink": "--ink", "muted": "--muted", "bg": "--bg",
            "surface": "--surface", "line": "--line", "highlight": "--highlight", "font_sans": "--font-sans", "font_mono": "--font-mono"}


def render_board(cfg, lucky):
    """board/micky-board.html with your name, colors, fonts, topics and the Bookshelf switch applied."""
    t = (HERE / "board" / "micky-board.html").read_text(encoding="utf-8")
    theme = {k: str(v).strip() for k, v in cfg.get("theme", {}).items() if str(v).strip()}
    name, book = theme.get("name", "Micky"), theme.get("book_agent_name", "Lucky")
    for k in ("name", "book_agent_name"):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{0,30}", theme.get(k, "x")):
            sys.exit(f"[theme] {k} should be a short plain name (letters, digits, spaces).")
    t = re.sub(r"\bMicky\b", name, t)
    t = re.sub(r"\bLucky\b", book, t)
    sys.path.insert(0, str(HERE))
    import micky_config
    topics = micky_config.topics()
    t, n = re.subn(r"^const TOPICS = \{.*?\};$", "const TOPICS = " + json.dumps(topics, ensure_ascii=False) + ";", t, count=1, flags=re.M)
    if n != 1:
        sys.exit("couldn't find the TOPICS line in the board")
    t = t.replace("window.MICKY_LUCKY = false;", f"window.MICKY_LUCKY = {'true' if lucky else 'false'};", 1)
    lc = cfg.get("bookshelf", {})
    if lc.get("amazon_domain"):
        t = t.replace('"www.amazon.com", "play.google.com"', json.dumps(str(lc["amazon_domain"]).lower()) + ', "play.google.com"', 1)
    css = []
    for k, var in CSS_VARS.items():
        v = theme.get(k)
        if v:
            if re.search(r"[;{}<>]", v):
                sys.exit(f"[theme] {k} has characters that aren't allowed in CSS here: {v!r}")
            css.append(f"{var}:{v}")
    if css:
        t = t.replace("</style>", "</style>\n<style id=\"theme\">/* from [theme] in config.toml */ :root:root{" + ";".join(css) + "}</style>", 1)
    if theme.get("fonts_url"):
        if not theme["fonts_url"].startswith("https://"):
            sys.exit("[theme] fonts_url must be an https:// stylesheet URL.")
        t = re.sub(r'<link rel="stylesheet" href="https://fonts\.googleapis\.com/[^"]*">', f'<link rel="stylesheet" href="{theme["fonts_url"]}">', t, count=1)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--gmail-prefix", default=None, help='e.g. "mcp__<connector-id>__" (leave empty for no email)')
    ap.add_argument("--no-email", action="store_true", help="no Gmail connector: the guard keeps all Gmail sends blocked")
    ap.add_argument("--python", default=sys.executable)
    a = ap.parse_args()

    cfg_p = HERE / "config.toml"
    if not cfg_p.exists():
        sys.exit("Copy config.example.toml to config.toml and fill it in first.")
    cfg = tomllib.loads(cfg_p.read_text(encoding="utf-8"))
    email, slug = str(cfg.get("owner_email", "")).strip().lower(), str(cfg.get("board_slug", "")).strip()
    lucky = bool(cfg.get("lucky", False))
    if not slug or "REPLACE" in slug:
        # first pass: you need the board published before you have a slug
        write(HERE / "build" / "micky-board.html", render_board(cfg, lucky), True)
        sys.exit("No board_slug yet. Publish build/micky-board.html as your board (SETUP.md step 4), put its slug in "
                 "config.toml, then run setup.py again.")
    if "@" not in email or "REPLACE" in email.upper():
        sys.exit("config.toml still has a placeholder owner_email.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", slug):
        sys.exit("board_slug should be only the last part of the artifact URL, e.g. 'AbC123...'.")

    gmail = "" if a.no_email else a.gmail_prefix
    if gmail is None:
        gmail = input("Gmail connector tool prefix (like mcp__<id>__), or Enter to skip email: ")
    gmail = gmail.strip().lstrip("\ufeff").strip()
    if gmail and not re.fullmatch(r"mcp__[A-Za-z0-9_-]+__", gmail):
        sys.exit("The Gmail prefix should look like mcp__<connector-id>__ (with the trailing double underscore).")

    values = {"MICKY_DIR": str(HERE), "PYTHON": a.python, "BOARD_SLUG": slug}

    print("Agents:")
    for f in sorted((HERE / "claude" / "agents").glob("*.md")):
        write(HOME_CLAUDE / "agents" / f.name, fill(f.read_text(encoding="utf-8"), values), a.force)

    print("Mail guard hook:")
    guard = (HERE / "claude" / "hooks" / "micky_mail_guard.py").read_text(encoding="utf-8")
    guard = guard.replace('ALLOWED = "REPLACE_OWNER_EMAIL"', f'ALLOWED = {json.dumps(email)}')
    guard = guard.replace('BOARD_SLUG = "REPLACE_BOARD_SLUG"', f'BOARD_SLUG = {json.dumps(slug)}')
    if gmail:
        guard = guard.replace('GMAIL = "REPLACE_GMAIL_TOOL_PREFIX"', f'GMAIL = {json.dumps(gmail)}')
    else:
        print("  no Gmail prefix: the guard stays closed for Gmail sends (no email), which is safe.")
    hook_dest = HOME_CLAUDE / "hooks" / "micky_mail_guard.py"
    write(hook_dest, guard, a.force)

    print("Scheduled-task prompts:")
    skill = (HERE / "claude" / "scheduled-tasks" / "micky-daily-reading" / "SKILL.md").read_text(encoding="utf-8")
    write(HERE / "build" / "micky-daily-reading-prompt.md", fill(skill, values), True)
    if lucky:
        for task in ("bookshelf-weekly", "bookshelf-daily-fetch"):
            s = (HERE / "lucky" / "claude" / "scheduled-tasks" / task / "SKILL.md").read_text(encoding="utf-8")
            write(HERE / "build" / f"{task}-prompt.md", fill(s, values), True)

    print("Board:")
    write(HERE / "build" / "micky-board.html", render_board(cfg, lucky), True)

    entry = {"matcher": "mcp__.*", "hooks": [{"type": "command", "command": a.python, "args": [str(hook_dest)],
                                               "timeout": 15, "onFailure": "block", "statusMessage": "Micky mail guard"}]}
    print("\nAdd this to hooks.PreToolUse in ~/.claude/settings.json (by hand; setup.py never edits it):")
    print(json.dumps(entry, indent=2))
    print("\nThen follow SETUP.md from step 5 (create the board artifact if you haven't, then the scheduled task).")


if __name__ == "__main__":
    main()
