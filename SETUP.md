# Setting up your own Micky

A checklist. Tick each box in order. Paths use `~` for your home folder (on Windows, `C:\Users\<you>`). Easiest: click **Use this template** on GitHub to make your own copy, then clone it.

## 1. Get the code
- [ ] Clone your copy somewhere permanent, e.g. `~/micky`. The scheduled tasks run the scripts from here.
- [ ] Check Python: `python --version` shows 3.11 or newer. Note its full path (`where python` on Windows, `which python3` elsewhere).
- [ ] Copy `config.example.toml` to `config.toml` (it's git-ignored, so your details never get committed). Set `owner_email`, the only address Micky may ever email.

## 2. Make it yours
- [ ] **Name, colors, fonts:** fill in `[theme]` in `config.toml`: your agent's name (default Micky), the book agent's name (default Lucky), colors and fonts. Leave anything empty to keep the default.
- [ ] **Topics:** `topics.toml` (key = label). Keys are short, lower case, with dashes. `setup.py` copies them into the board.
- [ ] **Sources:** `sources.csv`. Columns: `name, topic, kind (rss | gnews | youtube | html), url, format, paywall (no | metered | partial | yes), notes`. `gnews` takes a Google News search (`site:example.com ...`); `youtube` takes a channel URL like `https://www.youtube.com/@handle`. Test them with `python check_sources.py`.
- [ ] **Reading profile:** `profile.md`. Replace every `<...>`; put each topic key in Core, Sometimes or Rarely. Leave the rubric, pick rules and the `explore` markers alone.
- [ ] Optional: keyword filters in `rules.toml`; trusted link domains in `trusted_domains.txt` (links publish only from these or your sources' domains).
- [ ] Optional, books: set `lucky = true` and fill `[bookshelf]` (copyright term where you live, your Amazon store) in `config.toml`, and `lucky/profile.md`. See [docs/LUCKY.md](docs/LUCKY.md).

## 3. A first collection run (optional, recommended)
- [ ] `python fetch_items.py --hours 30` should write `data/candidates-<today>.json`. Fix or drop any source that errors.

## 4. Create the board
- [ ] Run `python setup.py`. With no `board_slug` yet, it only writes `build/micky-board.html` (your name, colors, fonts, topics and Bookshelf switch applied) and stops.
- [ ] In the Claude Code desktop app, open a session in this folder and ask Claude: *"Publish `build/micky-board.html` as a new private artifact, and declare the capabilities in `board/capabilities.json`."* (claude-artifacts tools `publish_files` and `declare_capabilities`.)
- [ ] Copy the slug, the last part of `https://claude.ai/artifact/<slug>`, into `board_slug` in `config.toml`. Keep the board private: it shows your reading.

## 5. Install the Claude pieces
- [ ] Optional, for the morning email: connect Gmail in Claude and find its tool prefix (ask Claude for the full name of the Gmail `send_message` tool: `mcp__<connector-id>__send_message`; the prefix is `mcp__<connector-id>__`).
- [ ] Run `python setup.py` again (add `--no-email` to skip email). It copies, with your values filled in:
  - `claude/agents/micky-*.md` → `~/.claude/agents/`
  - `claude/hooks/micky_mail_guard.py` → `~/.claude/hooks/`
  - scheduled-task prompts → `build/*-prompt.md`
  - the board again → `build/micky-board.html`
  It won't overwrite existing files without `--force`.
- [ ] Add the hook entry `setup.py` prints to `hooks.PreToolUse` in `~/.claude/settings.json`:
  ```json
  {"matcher": "mcp__.*", "hooks": [{"type": "command", "command": "<python path>", "args": ["<home>/.claude/hooks/micky_mail_guard.py"], "timeout": 15, "onFailure": "block", "statusMessage": "Micky mail guard"}]}
  ```
- [ ] Restart the app so it picks up the agents and the hook.

## 6. Create the scheduled tasks
- [ ] `micky-daily-reading`: daily, at a time that suits you (e.g. an hour before you usually read), model **Sonnet**. Paste `build/micky-daily-reading-prompt.md` (everything below the `---` front matter) as its prompt. Keep its first line, "You are Micky, the user's daily reading agent": the mail guard uses it to recognise Micky runs.
- [ ] Only with `lucky = true`: `bookshelf-weekly` (once a week) and `bookshelf-daily-fetch` (the other days), from `build/bookshelf-weekly-prompt.md` and `build/bookshelf-daily-fetch-prompt.md`.
- [ ] Run `micky-daily-reading` once now. Approve the tool permissions it asks for (Python, the artifact database tools, the built-in browser, Gmail send) so later runs don't stop. The first run takes a while.
- [ ] Check: the board shows today's picks; every pick says "✓ Verified"; you got one email (if enabled); `data/runlog.md` has a line.

## 7. Use it
- React on the board (Not for me / Interested / Fine, but less) and answer the questions; that's how it learns. Use **Calibrate** in the first week.
- Changed `[theme]`, `topics.toml` or the Bookshelf switch? Run `python setup.py --force` and republish `build/micky-board.html` to the same artifact.
- Gmail reconnected and its id changed? Update `GMAIL` in `~/.claude/hooks/micky_mail_guard.py`.
- Never commit `config.toml` or `data/`; `.gitignore` already excludes them.
