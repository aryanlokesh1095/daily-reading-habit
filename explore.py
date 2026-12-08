"""Micky: new topics to try (the user's request, 6 Dec 2026). No AI in this script.

Every Sunday Micky proposes a few topics it doesn't cover yet; the user picks any on the board; Micky shows a light,
daily slot of pieces from them (outside the 30-minute picks) and asks for feedback; each Sunday the feedback decides
what stays. Everything lives in data/explore.json:
  {"topics": {key: {"label", "desc", "why", "queries": [...], "option", "status", "proposed", "started",
                    "history": [{"date", "status", "why"}]}},
   "rounds": [{"date", "question", "keys": [...]}]}
Status: proposed -> trial (you picked it) | declined (you didn't) -> kept | light | dropped.
Items from these topics carry topic "x-<key>".

Commands:
  python explore.py apply                 your answers to explore-* questions -> trial / declined (run in step 1)
  python explore.py review [--date D]     Sundays: feedback -> kept / light / dropped / still trial; writes
                                          data/explore-review-D.md for the learner
  python explore.py propose FILE [--date D]
                                          checks the learner's proposals (data/explore-proposals-D.json) and writes
                                          the board question data/explore-question-D.json
  python explore.py status                one line per topic
Also used by fetch_items.py (rows) and build_day.py (slot, labels).
"""
import argparse, json, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
STATE = DATA / "explore.json"
PROFILE = HERE / "profile.md"
# Topics Micky already covers (board keys, from topics.toml). A proposal must be something else.
sys.path.insert(0, str(HERE))
import micky_config  # noqa: E402
COVERED = set(micky_config.topics())
# Free, broad publishers already on trusted_domains.txt. Trial topics are searched only on these, so the strict
# link rule and free-only rule hold without adding any domain (only the user adds domains).
SITES = ["apnews.com", "npr.org", "pbs.org", "bbc.com", "theguardian.com", "vox.com", "propublica.org", "wired.com",
         "arstechnica.com", "theverge.com", "quantamagazine.org", "axios.com", "time.com", "cnn.com"]
ACTIVE = ("trial", "kept", "light")
SLOT_MAX, SLOT_MIN_SCORE, SLOT_MAX_MIN = 2, 50, 15
BLOCK_START = "<!-- explore:start (written by explore.py; don't edit by hand) -->"
BLOCK_END = "<!-- explore:end -->"


def load():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8-sig"))
    return {"topics": {}, "rounds": []}


def save(st):
    STATE.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")


def setstatus(t, status, why, day):
    t["status"] = status
    t.setdefault("history", []).append({"date": day, "status": status, "why": why})
    if status == "trial" and not t.get("started"):
        t["started"] = day


# ---------- used by fetch_items.py and build_day.py ----------
def rows():
    """One Google News search per active topic (its queries OR-ed), limited to the free trusted publishers.
    One request per topic, because Google rate-limits bursts of searches (429 in testing, 6 Dec 2026)."""
    sites = " OR ".join(f"site:{d}" for d in SITES)
    out = []
    for key, t in load()["topics"].items():
        qs = t.get("queries", [])[:3]
        if t.get("status") not in ACTIVE or not qs:
            continue
        # Google News reads spaces as AND and drops parenthesised groups, so each query is a short phrase, quoted,
        # and the phrases are OR-ed (tested 6 Dec: grouped queries returned 0, quoted phrases 55-100).
        q = " OR ".join(f'"{x}"' if " " in x else x for x in qs)
        out.append({"name": f"Explore: {t['label']}", "topic": f"x-{key}", "kind": "gnews",
                    "url": f"{q} when:2d ({sites})", "format": "news", "paywall": "no", "notes": "explore"})
    return out


def labels():
    return {f"x-{k}": t["label"] for k, t in load()["topics"].items() if t.get("status") in ACTIVE}


def recent_shows(today, days=7):
    """topic -> how many explore-slot pieces it had in the last `days` digests."""
    shows = {}
    for f in DATA.glob("day-*.json"):
        d = f.stem[4:]
        if not (today - timedelta(days=days)).isoformat() <= d < today.isoformat():
            continue
        try:
            doc = json.loads(f.read_text(encoding="utf-8-sig"))
        except ValueError:
            continue
        by = {i["id"]: i for i in doc.get("items", [])}
        for i in doc.get("explore", []):
            if i in by:
                shows[by[i]["topic"]] = shows.get(by[i]["topic"], 0) + 1
    return shows


def slot(items, today):
    """Pick today's 'New topics to try': at most 2 pieces, one per topic, score 50+, 15 minutes or less.
    Trial topics first (fewest pieces shown this week), then kept ones; 'light' topics at most twice a week."""
    topics = load()["topics"]
    shows = recent_shows(today)
    best = {}
    for it in sorted(items, key=lambda x: -x["score"]):
        tp = it["topic"]
        if not tp.startswith("x-") or tp in best or it.get("paywall") == "yes":
            continue
        if it["score"] < SLOT_MIN_SCORE or it.get("minutes", 99) > SLOT_MAX_MIN:
            continue
        best[tp] = it
    rank = {"trial": 0, "kept": 1, "light": 2}
    order = []
    for tp, it in best.items():
        st = topics.get(tp[2:], {}).get("status")
        if st not in ACTIVE or (st == "light" and shows.get(tp, 0) >= 2):
            continue
        order.append((rank[st], shows.get(tp, 0), -it["score"], tp))
    return [best[tp]["id"] for *_, tp in sorted(order)[:SLOT_MAX]]


def trial_topics():
    return {f"x-{k}" for k, t in load()["topics"].items() if t.get("status") == "trial"}


# ---------- profile block ----------
def write_profile_block(st):
    groups = {"trial": [], "kept": [], "light": []}
    for k, t in st["topics"].items():
        if t.get("status") in groups:
            groups[t["status"]].append(f"{t['label']} (`x-{k}`): {t.get('desc', '')}")
    lines = [BLOCK_START, "### Topics Micky is trying with you (the user's request, 6 Dec 2026)",
             "Shown in a small daily slot outside the 30-minute picks. The user's feedback each week decides what stays."]
    if groups["trial"]:
        lines.append("- **Trial** (Interest 15–28). Score each piece as an entry point to the topic: accessible to a smart "
                     "newcomer, a strong hook, no assumed expertise. Explainers and big-picture pieces suit a trial best: "
                     + "; ".join(groups["trial"]))
    if groups["kept"]:
        lines.append("- **Kept** (Interest 12–25, like Sometimes; the user said Interested): " + "; ".join(groups["kept"]))
    if groups["light"]:
        lines.append("- **Fine, but less** (Interest 8–20; at most two pieces a week): " + "; ".join(groups["light"]))
    if not any(groups.values()):
        lines.append("- None right now.")
    lines.append(BLOCK_END)
    block = "\n".join(lines)
    text = PROFILE.read_text(encoding="utf-8-sig")
    if BLOCK_START in text:
        text = re.sub(re.escape(BLOCK_START) + r".*?" + re.escape(BLOCK_END), lambda m: block, text, flags=re.S)
    else:
        anchor = "## What makes a piece worth reading"
        text = text.replace(anchor, block + "\n\n" + anchor, 1) if anchor in text else text + "\n\n" + block + "\n"
    PROFILE.write_text(text, encoding="utf-8")


# ---------- commands ----------
def cmd_apply(today):
    st = load()
    applied_p = DATA / "answers_applied.json"
    applied = json.loads(applied_p.read_text(encoding="utf-8-sig")) if applied_p.exists() else []
    n = 0
    for f in sorted((DATA / "db" / "answers").glob("explore-*.json")):
        qid = f.stem
        if qid in applied:
            continue
        a = json.loads(f.read_text(encoding="utf-8-sig"))
        a = a.get("data", a)
        picked = a.get("answer") or []
        picked = picked if isinstance(picked, list) else [picked]
        rnd = next((r for r in st["rounds"] if r["question"] == qid), None)
        keys = rnd["keys"] if rnd else []
        for k in keys:
            t = st["topics"].get(k)
            if not t or t.get("status") != "proposed":
                continue
            if t.get("option") in picked or t["label"] in picked:
                setstatus(t, "trial", "you picked it", today)
                print(f"trial: {t['label']}")
            else:
                setstatus(t, "declined", "not picked", today)
        applied.append(qid)
        n += 1
    applied_p.write_text(json.dumps(applied, indent=1), encoding="utf-8")
    save(st)
    write_profile_block(st)
    print(f"{n} explore answer(s) applied; active: " + ", ".join(f"{t['label']} ({t['status']})" for t in st["topics"].values() if t.get("status") in ACTIVE))


def feedback_counts(key, since):
    c = {"interested": 0, "less": 0, "skip": 0, "skip_before": 0, "finished_silent": 0}
    rx = {}
    for f in (DATA / "db" / "reactions").glob("*.json"):
        r = json.loads(f.read_text(encoding="utf-8-sig"))
        r = r.get("data", r)
        if r.get("topic") != f"x-{key}" or str(r.get("at", ""))[:10] < since:
            continue
        rx[f.stem] = r
        a = r.get("action")
        if a == "skip" and r.get("stage") == "before":
            c["skip_before"] += 1
        elif a in c:
            c[a] += 1
    for f in (DATA / "db" / "reading").glob("*.json"):
        s = json.loads(f.read_text(encoding="utf-8-sig"))
        s = s.get("data", s)
        if s.get("topic") == f"x-{key}" and s.get("status") == "completed" and f.stem not in rx:
            c["finished_silent"] += 1
    return c


def verdict(t, c, weeks):
    """The weekly rule. I = Interested, L = Fine but less, S = Not for me (after reading), B = Not for me from the card."""
    i, l, s, b = c["interested"], c["less"], c["skip"], c["skip_before"]
    no = s + b
    st = t["status"]
    if i >= 2 and i > l + no:
        return "kept", f"{i} Interested vs {l} less / {no} not for me"
    if no >= 2 and i == 0:
        return "dropped", f"{no} Not for me, no Interested"
    if l >= 2 and l >= i:
        return "light", f"{l} Fine-but-less vs {i} Interested"
    if st == "trial" and i + l + no < 2:
        if weeks >= 3:
            return "dropped", "3 weeks with almost no feedback"
        return "trial", f"not enough feedback yet ({i + l + no}); another week"
    if st == "trial" and weeks >= 3:
        return ("light", "mixed after 3 weeks") if i >= no else ("dropped", "mixed, leaning no, after 3 weeks")
    return st, f"no change ({i} Interested, {l} less, {no} not for me)"


def cmd_review(today):
    st = load()
    out = [f"# Explore review {today}", "", "topic | status | weeks | Interested | Fine-but-less | Not for me (after / card) | finished, no feedback | new status | why"]
    for k, t in st["topics"].items():
        if t.get("status") not in ACTIVE or not t.get("started"):
            continue
        started = date.fromisoformat(t["started"])
        weeks = max(0, (today - started).days) // 7
        since = (today - timedelta(days=14)).isoformat() if t["status"] != "trial" else t["started"]
        if t["status"] == "trial" and (today - started).days < 6:
            out.append(f"{t['label']} | trial | 0 | - | - | - | - | trial | started {t['started']}, too soon")
            continue
        c = feedback_counts(k, since)
        new, why = verdict(t, c, weeks)
        if new != t["status"]:
            setstatus(t, new, why, today.isoformat())
        out.append(f"{t['label']} | {t['status'] if new == t['status'] else new} | {weeks} | {c['interested']} | {c['less']} | "
                   f"{c['skip']} / {c['skip_before']} | {c['finished_silent']} | {new} | {why}")
    save(st)
    write_profile_block(st)
    hist = [f"{t['label']} ({t['status']})" for t in st["topics"].values() if t.get("status") in ("dropped", "declined")]
    out += ["", "Not proposed again for 8 weeks: " + (", ".join(hist) or "none")]
    p = DATA / f"explore-review-{today}.md"
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


def cmd_propose(path, today):
    st = load()
    props = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    props = props.get("topics", props) if isinstance(props, dict) else props
    errors, keys = [], []
    recent = (today - timedelta(weeks=8)).isoformat()
    for n, p in enumerate(props, 1):
        key = str(p.get("key", "")).strip().lower()
        label, desc, why = (str(p.get(x, "")).strip() for x in ("label", "desc", "why"))
        queries = [str(q).strip() for q in p.get("queries", []) if str(q).strip()]
        where = f"proposal {n} ({key or label})"
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", key) or len(key) > 30:
            errors.append(f"{where}: key must be a short slug like urban-planning")
        if key in COVERED:
            errors.append(f"{where}: Micky already covers this topic")
        old = st["topics"].get(key)
        if old and (old.get("status") in ACTIVE + ("proposed",) or (old.get("history") or [{}])[-1].get("date", "") >= recent):
            errors.append(f"{where}: already {old.get('status')} (proposed or decided in the last 8 weeks)")
        if not label or len(label) > 40 or not desc or len(desc) > 90 or not why:
            errors.append(f"{where}: needs a label (40 chars max), a desc (90 max) and a why")
        if not 1 <= len(queries) <= 3 or any(re.search(r'site:|["()]|\bOR\b', q) or len(q.split()) > 3 for q in queries):
            errors.append(f"{where}: 1-3 queries, each a plain phrase of 1-3 words (e.g. urban planning); no quotes, "
                          "OR, brackets or site: (Micky quotes them and adds the trusted publishers)")
        keys.append(key)
    if not 3 <= len(props) <= 6:
        errors.append(f"propose 3 to 6 topics (got {len(props)})")
    if len(set(keys)) != len(keys):
        errors.append("duplicate keys")
    if errors:
        print("NOT WRITTEN:", *errors, sep="\n  ")
        sys.exit(1)
    qid = f"explore-{today}"
    options = []
    for p in props:
        key = p["key"].strip().lower()
        opt = f"{p['label'].strip()}: {p['desc'].strip()}"
        st["topics"][key] = {"label": p["label"].strip(), "desc": p["desc"].strip(), "why": p["why"].strip(),
                             "queries": [q.strip() for q in p["queries"]][:3], "option": opt,
                             "status": "proposed", "proposed": today.isoformat(), "started": None, "history": []}
        setstatus(st["topics"][key], "proposed", "Sunday proposal", today.isoformat())
        options.append(opt)
    st["rounds"] = [r for r in st["rounds"] if r["question"] != qid] + [{"date": today.isoformat(), "question": qid, "keys": [p["key"].strip().lower() for p in props]}]
    save(st)
    ctx = "Topics Micky doesn't cover yet, to stretch your reading. Pick any; Micky shows a piece or two a day from them " \
          "(outside your 30 minutes), asks how each was, and every Sunday keeps what you liked. Why these: " + \
          " ".join(f"{p['label'].strip()}: {p['why'].strip()}" for p in props)
    q = {"id": qid, "doc": {"order": 0, "type": "multi", "options": options,
                            "q": "New topics to try this week: pick any you'd like to see", "context": ctx[:1200],
                            "asked": today.isoformat(), "kind": "explore"}}
    out = DATA / f"explore-question-{today}.json"
    out.write_text(json.dumps(q, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"OK: {len(props)} topics proposed -> {out.name} (write it as questions/{qid})")


def cmd_status():
    for k, t in load()["topics"].items():
        print(f"{k:24} {t.get('status', ''):9} started {t.get('started') or '-':10} {t['label']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["apply", "review", "propose", "status"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()
    today = date.fromisoformat(a.date)
    if a.cmd == "apply":
        cmd_apply(today.isoformat())
    elif a.cmd == "review":
        cmd_review(today)
    elif a.cmd == "propose":
        if not a.file:
            sys.exit("propose needs the proposals file")
        cmd_propose(a.file, today)
    else:
        cmd_status()


if __name__ == "__main__":
    main()
