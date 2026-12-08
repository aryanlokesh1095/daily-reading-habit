"""Per-model token use for Micky's daily runs (lead + every sub-agent). No AI.

Run: py -3 -I team_usage.py [number_of_runs]   (default 5)

The lead session and each sub-agent write their own transcripts; sub-agents write theirs
transcripts under <session>/subagents/. This adds both up, per model.
"""
import glob
import json
import os
import sys

PROJECTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")
TAG = '<scheduled-task name=\\"micky-daily-reading\\"'  # as it appears inside the JSON line


def usage_by_model(path, agg):
    seen = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") != "assistant":
                continue
            m = e.get("message", {})
            u = m.get("usage")
            if not u or m.get("id") in seen:
                continue
            seen.add(m.get("id"))
            a = agg.setdefault(m.get("model", "?"), [0, 0, 0, 0, 0])
            a[0] += u.get("input_tokens", 0) or 0
            a[1] += u.get("cache_creation_input_tokens", 0) or 0
            a[2] += u.get("cache_read_input_tokens", 0) or 0
            a[3] += u.get("output_tokens", 0) or 0
            a[4] += 1


def is_run(path):
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            if TAG in line:
                return True
            if i > 30:
                return False
    return False


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    files = sorted(glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")), key=os.path.getmtime, reverse=True)
    runs = [p for p in files[:400] if is_run(p)][:n]
    if not runs:
        print("No Micky runs found.")
        return
    for p in runs:
        agg = {}
        usage_by_model(p, agg)
        subs = glob.glob(os.path.join(p[:-6], "subagents", "*.jsonl"))
        for s in subs:
            usage_by_model(s, agg)
        sid = os.path.basename(p)[:8]
        print(f"\nRun {sid}  ({len(subs)} sub-agent transcript(s))")
        print(f"  {'model':<22}{'calls':>6}{'input':>9}{'cache wr':>10}{'cache rd':>11}{'output':>9}{'total':>11}")
        for model, a in sorted(agg.items()):
            print(f"  {model:<22}{a[4]:>6}{a[0]:>9,}{a[1]:>10,}{a[2]:>11,}{a[3]:>9,}{sum(a[:4]):>11,}")


if __name__ == "__main__":
    main()

