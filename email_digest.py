"""Build Micky's morning email from data/day-DATE.json.

Writes data/email-DATE.json = {"to": [...], "subject": "...", "body": "...", "htmlBody": "..."}.
The daily run passes these fields to Gmail send_message unchanged. The recipient is owner_email in
config.toml, and the mail guard hook (~/.claude/hooks/micky_mail_guard.py) enforces the same address.
Usage: python email_digest.py --date YYYY-MM-DD
"""
import argparse, html, json, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import micky_config  # noqa: E402

DATA = Path(__file__).parent / "data"
TO = micky_config.config()["owner_email"].strip().lower()  # the ONLY recipient Micky may ever email
BOARD = micky_config.board_url()
TOPICS = micky_config.topics()
T = micky_config.theme()  # name, colors and fonts from [theme] in config.toml


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()
    d = json.loads((DATA / f"day-{a.date}.json").read_text(encoding="utf-8"))
    by = {i["id"]: i for i in d["items"]}
    # STRICT LINK RULE: only items Micky verified (and only their verified https address) go in the email.
    def ok(i):
        return (bool(i) and i.get("verified") is True and str(i.get("url", "")).startswith("https://")
                and i.get("paywall") != "yes")  # free only: no hard-paywalled pieces in the email
    picks = [by[p] for p in d.get("picks", []) if ok(by.get(p))]
    bonus = by.get(d.get("bonus") or "")
    bonus = bonus if ok(bonus) else None
    mins = sum(p["minutes"] for p in picks)
    day = datetime.strptime(a.date, "%Y-%m-%d").strftime("%a %d %b")
    subject = f"{T['name']}: {len(picks)} picks today (~{mins} min) · {day}"

    def safe(u):
        return u if isinstance(u, str) and u.startswith("https://") else BOARD

    def short(t, n=110):
        t = " ".join(str(t).split())
        return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"

    for p in picks + ([bonus] if bonus else []):
        p["title"] = short(p["title"])
    rows_h, rows_t = [], []
    for n, p in enumerate(picks, 1):
        meta = f"{p['score']} · {TOPICS.get(p['topic'], p['topic'])} · {p['source']} · {p['minutes']} min" + (" · paywall" if p.get("paywall") not in ("no", "", None) else "") + (f" · ✓ verified site ({p.get('host', '')})" if p.get("verify_level") == "site" else f" · ✓ verified article ({p.get('host', '')})")
        rows_h.append(
            f'<tr><td style="padding:14px 0;border-bottom:1px solid #E2E1D8">'
            f'<div style="font:600 17px/1.35 Instrument Sans,-apple-system,Segoe UI,sans-serif"><a href="{html.escape(safe(p["url"]))}" style="color:#18211D;text-decoration:none">{n}. {html.escape(p["title"])}</a></div>'
            f'<div style="font:13px/1.4 -apple-system,Segoe UI,sans-serif;color:#56625C;margin-top:4px">{html.escape(meta)}</div>'
            f'<div style="font:15px/1.45 -apple-system,Segoe UI,sans-serif;color:#18211D;margin-top:6px">{html.escape(p["why"])}</div></td></tr>')
        rows_t.append(f"{n}. {p['title']}\n   {meta}\n   {p['why']}\n   {safe(p['url'])}\n")
    bonus_h = bonus_t = ""
    if bonus:
        kind = "listen" if bonus["format"] in ("video", "podcast") else "read"
        bonus_h = (f'<p style="font:14px/1.45 -apple-system,Segoe UI,sans-serif;color:#56625C;margin:18px 0 0">Bonus long {kind} ({bonus["minutes"]} min, outside your 30): '
                   f'<a href="{html.escape(safe(bonus["url"]))}" style="color:#0B6E4F">{html.escape(bonus["title"])}</a></p>')
        bonus_t = f"\nBonus long {kind} ({bonus['minutes']} min): {bonus['title']}\n{safe(bonus['url'])}\n"
    note = d.get("note", "")
    html_body = (
        '<div style="max-width:600px;margin:0 auto;padding:8px 4px;background:#F6F5F0">'
        f'<h1 style="font:600 24px/1.2 Instrument Sans,-apple-system,Segoe UI,sans-serif;color:#18211D;margin:8px 0 4px">Your reading for {html.escape(day)}</h1>'
        f'<p style="font:14px/1.45 -apple-system,Segoe UI,sans-serif;color:#56625C;margin:0 0 6px">{len(picks)} picks · about {mins} minutes · {d["stats"].get("scored", len(d["items"]))} articles scored</p>'
        + (f'<p style="font:15px/1.5 -apple-system,Segoe UI,sans-serif;color:#18211D;background:#E2EFE8;border-radius:8px;padding:10px 12px">{html.escape(note)}</p>' if note else "")
        + f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0">{"".join(rows_h)}</table>{bonus_h}'
        f'<p style="margin:22px 0"><a href="{BOARD}" style="display:inline-block;background:#0B6E4F;color:#FDFDFA;text-decoration:none;font:500 15px -apple-system,Segoe UI,sans-serif;padding:12px 18px;border-radius:8px">Open your board →</a></p>'
        f'<p style="font:12px/1.4 -apple-system,Segoe UI,sans-serif;color:#56625C">Sent by {html.escape(T["name"])}, your reading agent. Mark what you read on the board so your minutes count.</p></div>')
    # apply the theme: the defaults above are the stock colors; swap in yours
    for old, key in (("#0B6E4F", "accent"), ("#18211D", "ink"), ("#56625C", "muted"), ("#F6F5F0", "bg"),
                     ("#E2EFE8", "accent_soft"), ("#E2E1D8", "line"), ("#FDFDFA", "surface")):
        html_body = html_body.replace(old, T[key])
    html_body = html_body.replace("Instrument Sans,-apple-system", T["font_sans"].replace(chr(34), chr(39)).split(",")[0] + ",-apple-system")
    body = (f"Your reading for {day}: {len(picks)} picks, about {mins} minutes.\n\n" + (note + "\n\n" if note else "")
            + "\n".join(rows_t) + bonus_t + f"\nOpen your board: {BOARD}\n")
    out = {"to": [TO], "subject": subject, "body": body, "htmlBody": html_body}
    (DATA / f"email-{a.date}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(subject, "->", DATA / f"email-{a.date}.json")


if __name__ == "__main__":
    main()
