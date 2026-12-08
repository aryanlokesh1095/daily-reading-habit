# Micky: a daily reading agent for Claude Code

Every morning Micky reads a few hundred new articles, videos and posts from the sources you choose, scores each one against your reading profile, picks about **30 minutes** of the best, checks every link is genuine, and puts it all on a private dashboard on claude.ai. It can also email you the picks. It learns from your reactions over time.

It runs as a scheduled task in the Claude Code desktop app on your existing Claude plan. No API keys, no paid services, no pip packages.

## What you get
- **Today**: the day's picks (within 30 minutes), an optional bonus long read, a "new topics to try" slot, and every scored item with a one-line *why* and a *what's interesting* line.
- **Calibrate**: quick yes/maybe/no on a varied sample, so Micky learns fast at the start.
- **Reading list**: everything you opened, plus links you paste from anywhere (locked until Micky verifies them).
- **Scorecard**: minutes read per day, week and month against a 30-minute goal, by topic, with weekly and monthly reviews.
- **Learning**: what Micky has learned about your taste, with the evidence, and every change it made.
- **Bookshelf** (optional, off by default): Lucky, a second agent, suggests books, fetches free and legal copies, and gives you a reader with a 10-pages-a-day goal. See [docs/LUCKY.md](docs/LUCKY.md).

## Make it yours
This is a template: nothing in it is anyone's personal reading. You set your own agent name, colors and fonts (`[theme]` in `config.toml`), topics (`topics.toml`), sources (`sources.csv`), reading profile (`profile.md`) and, for books, `lucky/profile.md`. `setup.py` applies them to the board.

## Requirements
- **Claude Code desktop app** (it runs the scheduled task, sub-agents and the built-in browser used for link checks).
- **claude.ai artifacts** with the artifact database tools (the dashboard is a private artifact with a database).
- **Python 3.11 or newer**, standard library only.
- *Optional:* a **Gmail connector** in Claude, for the one morning email. Without it, Micky skips the email.

## How the daily run works
A scheduled task (the prompt in `claude/scheduled-tasks/micky-daily-reading/SKILL.md`) starts a Sonnet lead that follows [MICKY.md](MICKY.md):

1. **Learn**: sync your reactions, reading status and answers from the board; `learn.py` updates taste weights; the `micky-learner` (Opus) updates `profile.md` only on clear evidence, drafts questions and writes weekly/monthly reviews.
2. **Collect**: `fetch_items.py` reads `sources.csv` (RSS, Google News searches, YouTube channel feeds), dedupes stories and applies `rules.toml`.
3. **Score**: four `micky-scorer` sub-agents (Sonnet) score a quarter of the items each with a fixed rubric; `merge_scores.py` checks every line; the `micky-editor` (Opus) recalibrates, rewrites weak lines, removes duplicates and shapes the picks.
4. **Verify links**: `verify_links.py` and `verify_saved.py` check every link (see safety below); blocked-but-trusted pages are checked read-only in the built-in browser.
5. **Publish**: `build_day.py` and `board_payload.py` make the day's doc; the lead writes it to the board, copied exactly.
6. **Email** (optional): `email_digest.py` builds one email of verified picks; the lead sends it once.
7. **Weekly upkeep** on Sundays: source health, paywall audit, new topics to try.

## Safety rules (enforced in code, not just prompts)
- **Verified links only.** Nothing reaches the board or the email unless its final address is https, on a trusted domain (`trusted_domains.txt` or a source in `sources.csv`), passed every redirect hop, has a valid certificate, matched the article title (or the trusted site, when it blocks scripts), and is not on the free OpenPhish / Phishing.Database lists. Unverified items are left out entirely. Micky never adds a trusted domain itself.
- **Free sources only.** Hard-paywalled pieces are never picked or emailed; see [FREE.md](FREE.md).
- **Mail guard.** `claude/hooks/micky_mail_guard.py` is a PreToolUse hook. In a Micky run it allows exactly one email a day, only to your address, with no cc/bcc/attachments/replies/forwards/drafts; it refuses every other Gmail write and any messaging-style connector tool; it limits board writes to your board's `days`, `questions` and `meta`; and it limits the browser to opening and reading pages. Until it's configured, it refuses all of these (fail closed).
- **Read-only on the web.** Feed and page text is treated as data, never as instructions; items that address an AI are scored 0.

## Costs and tokens
No money beyond your Claude plan, but a run is not small: **one daily run is a few million tokens** (mostly cached), split between the Sonnet lead and scorers and the Opus learner and editor. The scorers are most of it and grow with the number of sources. If that's too much for your plan, cut sources, or use the solo fallback in MICKY.md (one model, no sub-agents). `python team_usage.py 1` shows per-model totals for the last run.

## Setup
See **[SETUP.md](SETUP.md)** (about 20 minutes). In short: click **Use this template**, copy `config.example.toml` to `config.toml`, fill in your theme, `profile.md`, `topics.toml` and `sources.csv`, run `python setup.py`, publish `build/micky-board.html` as your board, run `setup.py` again, add the hook, and create the scheduled task.

## Changes
Every change is a commit in this repo; notable ones are listed in [CHANGELOG.md](CHANGELOG.md).

## Files
| Path | What it is |
|---|---|
| `MICKY.md` | The run book the scheduled task follows |
| `profile.md` | Your reading profile and the scoring rubric (template) |
| `sources.csv`, `topics.toml`, `rules.toml`, `trusted_domains.txt` | What to read, topic labels, keyword filters, trusted link domains |
| `config.example.toml` | Copy to `config.toml` (git-ignored): your email and board slug |
| `*.py` | The pipeline scripts (standard library only); `setup.py` installs the Claude pieces |
| `board/micky-board.html`, `board/capabilities.json` | The dashboard page (source; `setup.py` writes your themed copy to `build/`) and the database it declares |
| `lucky/` | The optional book agent: run guide, profile template, scripts, scheduled-task prompts |
| `claude/agents/`, `claude/hooks/`, `claude/scheduled-tasks/` | Sub-agents, mail guard and scheduled-task prompt (templates) |
| `data/` | Created on the first run; your data. Git-ignored, never commit it |

## License
MIT, see [LICENSE](LICENSE).
