"""Micky stage 3b: turn Claude's one-line scores into data/scored-DATE.json, and check them (added 4 Dec 2026).

Claude writes data/scores-DATE-01.txt, -02.txt, ... (one per chunk of the scoring sheet). One line per item:
    id | interest hook quality ease | hook | minutes | lean | why | interesting
e.g. 5c2ffa | 30 22 14 15 | scoop | 4 | | Anthropic's own post-quantum statement; primary source | Primary text of the pledge: ...
"interesting" is required at a score of 50 or more and may be left off below that. Lines for the whole day:
    #note: One or two sentences on what stands out today.
    #calibrate: id id id ...         (optional: #picks: / #wildcards: / #skip_picks: id ..., #bonus: id)
Other lines starting with # are ignored. Text never contains "|".
Team mode (5 Dec 2026): data/edits-DATE.txt holds the micky-editor's revisions in the same format. Its score lines
replace the scorers' lines for those items, its day lines replace theirs, and "#note+:" appends to the note.

Checks (any failure = nothing written, exit 1, every problem listed):
every candidate scored exactly once; no unknown or ambiguous ids; four whole-number parts within the rubric
(35/30/20/15); a known hook; minutes 1-300; a known lean or none; a why on every item; an interesting line at 50+.
Missing items are written to data/score-missing-DATE.txt (their sheet lines) so only those need scoring.
Usage: python merge_scores.py --date YYYY-MM-DD
"""
import argparse, json, re, sys
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).parent / "data"
MAX = (35, 30, 20, 15)
HOOKS = {"scoop", "argument", "useful", "explainer", "none"}
LEANS = {"", "left", "center-left", "center", "center-right", "right", "libertarian"}
LISTS = ("calibrate", "picks", "wildcards", "skip_picks")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()
    cand = json.loads((DATA / f"candidates-{a.date}.json").read_text(encoding="utf-8"))
    ids = [it["id"] for it in cand["items"]]
    files = sorted(DATA.glob(f"scores-{a.date}*.txt"))
    if not files:
        raise SystemExit(f"No data/scores-{a.date}-NN.txt files found.")

    def resolve(short, where, errors):
        hits = [i for i in ids if i.startswith(short)] if len(short) >= 6 else []
        if len(hits) != 1:
            errors.append(f"{where}: id '{short}' is {'ambiguous' if hits else 'unknown'}")
            return None
        return hits[0]

    errors, warns, scored, extra = [], [], {}, {}

    def parse_score(line, where):
        """One score line -> (full id, record), or (None, None) after logging the problem."""
        p = [x.strip() for x in line.split("|")]
        if len(p) not in (6, 7):
            errors.append(f"{where}: expected 6 or 7 fields separated by |, found {len(p)} (a | inside the text?)")
            return None, None
        full = resolve(p[0], where, errors)
        if not full:
            return None, None
        parts = p[1].split()
        if len(parts) != 4 or not all(x.isdigit() for x in parts):
            errors.append(f"{where}: parts must be 4 whole numbers, got '{p[1]}'")
            return None, None
        parts = [int(x) for x in parts]
        if any(v > mx for v, mx in zip(parts, MAX)):
            errors.append(f"{where}: parts {parts} exceed the rubric maximums {list(MAX)}")
        hook = p[2].lower()
        if hook not in HOOKS:
            errors.append(f"{where}: unknown hook '{p[2]}'")
        if not p[3].isdigit() or not 1 <= int(p[3]) <= 300:
            errors.append(f"{where}: minutes must be 1-300, got '{p[3]}'")
        lean = next((l for l in LEANS if l == p[4].lower()), None)
        if lean is None:
            errors.append(f"{where}: unknown lean '{p[4]}'")
        why, intr = p[5], (p[6] if len(p) == 7 else "")
        if not why:
            errors.append(f"{where}: why is empty")
        if sum(parts) >= 50 and not intr:
            errors.append(f"{where}: score {sum(parts)} needs an interesting line")
        if len(why.split()) > 18:
            warns.append(f"{where}: why has {len(why.split())} words (limit 18)")
        return full, {"id": full, "s": parts, "why": why, "int": intr, "hook": hook,
                      "min": int(p[3]) if p[3].isdigit() else 0, "lean": p[4], "_at": where}

    def day_line(line, where, target, replace):
        """#note / #bonus / list lines. In the editor's file (replace=True) a line replaces the scorers' value;
        '#note+:' always appends (the lead uses it for facts known only after verification)."""
        m = re.match(r"#\s*(note\+?|bonus|" + "|".join(LISTS) + r")\s*:\s*(.*)$", line, re.I)
        if not m:
            return line.startswith("#")
        key, val = m.group(1).lower(), m.group(2).strip()
        if key == "note+" or (key == "note" and not replace):
            target["note"] = (target.get("note", "") + " " + val).strip()
        elif key == "note":
            target["note"] = val
        elif key == "bonus":
            target["bonus"] = resolve(val, where, errors) if val else ""
        else:
            ids_ = [x for x in (resolve(s, where, errors) for s in val.replace(",", " ").split()) if x]
            target[key] = ids_ if replace else target.get(key, []) + ids_
        return True

    for f in files:
        for n, raw in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
            line, where = raw.strip(), f"{f.name}:{n}"
            if not line or day_line(line, where, extra, False):
                continue
            full, rec = parse_score(line, where)
            if not full:
                continue
            if full in scored:
                errors.append(f"{where}: {line.split('|')[0].strip()} scored twice (also {scored[full]['_at']})")
                continue
            scored[full] = rec

    # Team mode (5 Dec 2026): the micky-editor's revisions. A full score line here REPLACES the scorer's line for
    # that item (it must already be scored); day lines replace the scorers' values. Every change is printed.
    edits_f, changed = DATA / f"edits-{a.date}.txt", []
    if edits_f.exists():
        seen_edit = set()
        for n, raw in enumerate(edits_f.read_text(encoding="utf-8-sig").splitlines(), 1):
            line, where = raw.strip(), f"{edits_f.name}:{n}"
            if not line or day_line(line, where, extra, True):
                continue
            full, rec = parse_score(line, where)
            if not full:
                continue
            if full not in scored:
                errors.append(f"{where}: {full[:8]} isn't in the scorers' files; the editor only revises scored items")
                continue
            if full in seen_edit:
                errors.append(f"{where}: {full[:8]} edited twice")
                continue
            seen_edit.add(full)
            changed.append((full, sum(scored[full]["s"]), sum(rec["s"])))
            scored[full] = rec

    missing = [i for i in ids if i not in scored]
    if missing:
        sheet = DATA / f"score-sheet-{a.date}.txt"
        rows = sheet.read_text(encoding="utf-8").splitlines() if sheet.exists() else []
        keep = [r for r in rows if r and not r.startswith("#") and any(i.startswith(r.split(" | ")[0]) for i in missing)]
        (DATA / f"score-missing-{a.date}.txt").write_text("\n".join(keep) + "\n", encoding="utf-8")
        errors.append(f"{len(missing)} candidates not scored: see data/score-missing-{a.date}.txt ({len(keep)} lines)")
    for w in warns[:20]:
        print("warning:", w)
    if errors:
        print(f"NOT WRITTEN: {len(errors)} problem(s)")
        for e in errors[:60]:
            print("  " + e)
        sys.exit(1)

    # "by" = which file the final line came from (a scorer part or the editor's edits); editor_view.py uses it.
    out = {"items": [dict({k: v for k, v in scored[i].items() if k != "_at"}, by=scored[i]["_at"].split(":")[0]) for i in ids]}
    for k in ("calibrate", "note", "picks", "wildcards", "skip_picks", "bonus"):
        if k in extra:
            out[k] = extra[k]
    out.setdefault("calibrate", [])
    out.setdefault("note", "")
    dest = DATA / f"scored-{a.date}.json"
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    scores = [sum(i["s"]) for i in out["items"]]
    if edits_f.exists():
        moved = [c for c in changed if c[1] != c[2]]
        print(f"Editor: {len(changed)} item(s) revised, {len(moved)} with a new score"
              + "".join(f"\n  {i[:6]} {o} -> {n}" for i, o, n in moved[:40]))
    print(f"OK: {len(scores)} scored from {len(files)} file(s); 85+: {sum(s >= 85 for s in scores)}, 70+: {sum(s >= 70 for s in scores)}, "
          f"50+: {sum(s >= 50 for s in scores)}; {len(warns)} warning(s) -> {dest}")


if __name__ == "__main__":
    main()
