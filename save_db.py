"""Mirror the dashboard database into data/db/ for learn.py, verify_saved.py and scorecard.py (incl. books, book_progress).

The artifact database tools (db_list / db_query / db_get) return documents into the conversation,
not to disk. Micky copies the returned lines, verbatim, into a .jsonl file and runs this script.

Usage:
  python save_db.py since
      Prints, per collection, the filter to use with db_query so only new or changed docs come back:
      reactions -> field "at", reading -> field "updated", answers -> field "at" (value = newest local one).
  python save_db.py save <collection> <file.jsonl> [--mirror]
      Writes each document to data/db/<collection>/<id>.json (pretty JSON, same shape as before).
      Each line may be a tool line {"id": ..., "data": {...}, ...} or {"id": ..., ...fields}.
      --mirror: the file holds the WHOLE collection (a full db_list); local docs not in it are removed.
"""
import json, sys
from pathlib import Path

DB = Path(__file__).resolve().parent / "data" / "db"
FIELDS = {"reactions": "at", "reading": "updated", "answers": "at"}
# questions: Micky's own, mirrored (db_list + --mirror) so the micky-learner sub-agent never re-asks one (5 Dec 2026).
# books, book_progress: Lucky's Bookshelf, mirrored read-only (db_list + --mirror) for scorecard.py's book goal (6 Dec 2026).
# Micky never writes them on the board.
ALLOWED = set(FIELDS) | {"questions", "books", "book_progress"}


def since():
    for col, field in FIELDS.items():
        newest = ""
        for f in (DB / col).glob("*.json"):
            try:
                v = str(json.loads(f.read_text(encoding="utf-8")).get(field) or "")
            except (OSError, ValueError):
                continue
            newest = max(newest, v)
        if newest:
            print(f'{col}: db_query where [{{"field": "{field}", "op": ">", "value": "{newest}"}}]')
        else:
            print(f"{col}: no local copy yet; use db_list (full collection) and save with --mirror")


def save(col, path, mirror):
    if col not in ALLOWED:
        sys.exit(f"unknown collection {col!r}; expected one of {sorted(ALLOWED)}")
    out = DB / col
    out.mkdir(parents=True, exist_ok=True)
    seen, written = set(), 0
    for n, line in enumerate(Path(path).read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except ValueError as e:
            sys.exit(f"line {n} is not valid JSON ({e}); nothing after it was saved")
        doc_id = str(o.get("id") or "")
        data = o.get("data") if isinstance(o.get("data"), dict) else {k: v for k, v in o.items() if k != "id"}
        if not doc_id or "/" in doc_id or "\\" in doc_id or doc_id.startswith("."):
            sys.exit(f"line {n}: bad or missing id {doc_id!r}")
        (out / f"{doc_id}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        seen.add(doc_id)
        written += 1
    removed = 0
    if mirror:
        if not seen:
            sys.exit("--mirror with an empty file would delete every local doc; refused")
        for f in out.glob("*.json"):
            if f.stem not in seen:
                f.unlink()
                removed += 1
    total = len(list(out.glob("*.json")))
    print(f"{col}: saved {written}, removed {removed}, local total {total}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["since"]:
        since()
    elif len(a) >= 3 and a[0] == "save":
        save(a[1], a[2], "--mirror" in a[3:])
    else:
        sys.exit(__doc__)
