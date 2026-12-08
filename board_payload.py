"""Make the compact day doc that Micky writes to the board with db_write.

db_write takes the document inline (no file path), so the full day file (up to ~240 KB) is too big
to pass safely: every link would be copied by hand. This keeps the board doc small and every link
exactly as verified.

Usage: python board_payload.py --date YYYY-MM-DD [--max-kb 20]

Keeps, in order: picks, bonus, wildcards, calibration items, then the highest-scoring items until the
size limit. Summaries and cert issuers are blanked (the board shows why/what's interesting instead).
Writes data/day-upload-DATE.json (compact JSON) and prints every id + url it contains, so Micky can
compare them against the board after writing (db_get days/DATE).
"""
import argparse, json, sys
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

ap = argparse.ArgumentParser()
ap.add_argument("--date", required=True)
ap.add_argument("--max-kb", type=float, default=20)
args = ap.parse_args()

src = DATA / f"day-{args.date}.json"
if not src.exists():
    sys.exit(f"{src.name} not found: run build_day.py first")
day = json.loads(src.read_text(encoding="utf-8"))
items = day["items"]
by_id = {i["id"]: i for i in items}
if any(not i.get("verified") for i in items):
    sys.exit("day file contains an unverified item; refusing (strict link rule)")

must = []
for key in ("picks", "wildcards", "explore", "calibrate"):
    for i in day.get(key) or []:
        if i in by_id and i not in must:
            must.append(i)
if day.get("bonus") and day["bonus"] in by_id and day["bonus"] not in must:
    must.insert(len(day.get("picks") or []), day["bonus"])
rest = [i["id"] for i in sorted(items, key=lambda x: -x.get("score", 0)) if i["id"] not in must]


def slim(i):
    return dict(i, summary="", cert_issuer="")


def build(ids):
    out = dict(day)
    keep = set(ids)
    out["items"] = [slim(i) for i in sorted(items, key=lambda x: -x.get("score", 0)) if i["id"] in keep]
    out["calibrate"] = [c for c in day.get("calibrate") or [] if c in keep]
    hidden = len(items) - len(out["items"])
    out["stats"] = dict(day.get("stats") or {}, skip_hidden=(day.get("stats") or {}).get("skip_hidden", 0) + hidden,
                        board_items=len(out["items"]))
    if hidden:
        ranked = [i["score"] for i in out["items"] if i["id"] not in must]
        cut = f" plus the top-scoring items down to {min(ranked)}" if ranked else ""
        out["note"] = (day.get("note") or "").rstrip() + (
            f" The board shows the picks, calibration items{cut};"
            f" {hidden} lower-scoring items are saved locally.")
    return out, json.dumps(out, ensure_ascii=False, separators=(",", ":"))


limit = args.max_kb * 1024
chosen = list(must)
doc, s = build(chosen)
for i in rest:
    trial, ts = build(chosen + [i])
    if len(ts.encode("utf-8")) > limit:
        break
    chosen.append(i)
    doc, s = trial, ts
(DATA / f"day-upload-{args.date}.json").write_text(s, encoding="utf-8")
print(f"{len(doc['items'])} of {len(items)} items, {len(s.encode('utf-8')) / 1024:.1f} KB -> data/day-upload-{args.date}.json")
for i in doc["items"]:
    print(f"  {i['id']}  {i['url']}")
