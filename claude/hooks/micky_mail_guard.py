"""Micky mail guard: a PreToolUse hook on every MCP tool call (matcher "mcp__.*"; see SETUP.md).

Rule: in a Micky run, Micky may send email ONLY to the owner's address, at most one email per day,
and may take no other Gmail write action. It also limits Micky's browser to reading pages and its
artifact database writes to its own board's days, questions and meta collections.

SETUP: fill in the three values below (setup.py does it for you). While any of them still says
REPLACE, every Gmail send and every board write in a Micky run is refused (fail closed).

How it decides:
- Not a Micky session (its transcript doesn't contain Micky's run prompt) -> no effect, exit 0.
- Micky session:
  * read-only Gmail tools (get/search/list/download) -> allowed
  * send_message -> allowed only if: to == [the one address], no cc, no bcc, no draftId,
    no replyThreadId/replyToMessageId, no attachments, and no email already sent today
  * every other Gmail tool (forward, reply, drafts, labels, trash, spam...) -> denied
  * any other connector tool whose name sounds like messaging, posting or changing data -> denied
  * db_write -> only on the board slug below, only days/questions/meta, only set/merge/update
  * built-in browser -> only open and read tools
If anything goes wrong while checking a Micky session, the call is denied (fail closed).
"""
import json, re, sys
from datetime import date, datetime
from pathlib import Path

# ---- SETUP: your values ----------------------------------------------------------------------
ALLOWED = "REPLACE_OWNER_EMAIL"          # the one address Micky may email (yours)
BOARD_SLUG = "REPLACE_BOARD_SLUG"        # your board artifact's slug (claude.ai/artifact/<slug>)
GMAIL = "REPLACE_GMAIL_TOOL_PREFIX"      # your Gmail connector's tool prefix: "mcp__<connector-id>__"
# ------------------------------------------------------------------------------------------------

MARKER = "You are Micky, the user's daily reading agent"   # first line of the scheduled task's prompt
STATE = Path.home() / ".claude" / "hooks" / "micky_mail_state.json"
LOG = Path.home() / ".claude" / "hooks" / "micky_mail_guard.log"
READ_ONLY = re.compile(r"__(get_|search_|list_|download_)")
OUTBOUND = re.compile(r"(send|forward|reply|draft|post|message|comment|invite|share|publish|email|mail|notify|respond|event|"
                      r"create|update|delete|upload|copy|move|label|trash|spam|edit|merge|transition|write|set_|run_|start|stop|pause)", re.I)
BROWSER_READ = {"navigate", "javascript_tool", "tabs_create", "tabs_close", "tabs_context", "get_page_text", "read_page", "find"}
CONFIGURED = not any("REPLACE" in v for v in (ALLOWED, BOARD_SLUG, GMAIL))


def decide(kind, reason=""):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": kind}}
    if reason:
        out["hookSpecificOutput"]["permissionDecisionReason"] = reason
    print(json.dumps(out))
    sys.exit(0)


def is_micky(transcript_path):
    try:
        with open(transcript_path, "r", encoding="utf-8", errors="replace") as f:
            head = f.read(400_000)
        return MARKER in head
    except OSError:
        return False


def is_gmail(tool):
    if CONFIGURED:
        return tool.startswith(GMAIL)
    return "gmail" in tool.lower()  # not configured yet: still catch anything that looks like Gmail


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
    except Exception as e:  # can't tell what this call is: refuse it rather than let it through
        decide("deny", f"Micky mail guard: blocked because the hook input couldn't be read ({type(e).__name__}).")
    tool = data.get("tool_name", "")
    name = tool.split("__")[-1]
    try:  # audit log: Gmail calls and any messaging-style call (not every MCP call); no message content is logged
        if is_gmail(tool) or OUTBOUND.search(name):
            with open(LOG, "a", encoding="utf-8") as lf:
                lf.write(f"{datetime.now().isoformat(timespec='seconds')} {name} micky={is_micky(data.get('transcript_path', ''))}\n")
    except OSError:
        pass
    if not is_micky(data.get("transcript_path", "")):
        sys.exit(0)  # other sessions: this guard does nothing
    try:
        if tool.startswith("mcp__Claude_Browser__"):
            # Micky's browser may only open and read pages (link checks). No clicking, typing or form filling.
            if name not in BROWSER_READ:
                decide("deny", f"Micky mail guard: Micky's browser may only open and read pages; {name} is not allowed.")
            sys.exit(0)
        if tool == "mcp__claude-artifacts__db_write":
            ti = data.get("tool_input", {}) or {}
            ops = ti.get("ops") or []
            ok_slug = CONFIGURED and str(ti.get("slug", "")).rstrip("/").endswith(BOARD_SLUG)
            ok_ops = bool(ops) and all(
                str(op.get("path", "")).split("/")[0] in ("days", "questions", "meta")
                and op.get("op") in ("set", "merge", "update")
                for op in ops)
            if ok_slug and ok_ops:
                sys.exit(0)
            decide("deny", "Micky mail guard: db_write is allowed only on Micky's board (days, questions, meta)"
                           + ("" if CONFIGURED else "; the guard isn't configured yet (see SETUP.md)") + ".")
        if not is_gmail(tool):
            # Any other connector: in Micky runs, refuse anything that could message, post, share or change data.
            if OUTBOUND.search(name):
                decide("deny", f"Micky mail guard: Micky may not use {tool}. Its only outbound message is one daily email to its owner"
                               f" (if Gmail was reconnected and its id changed, update GMAIL in micky_mail_guard.py).")
            sys.exit(0)
        if READ_ONLY.search(tool):
            sys.exit(0)
        if not CONFIGURED:
            decide("deny", "Micky mail guard: blocked; the guard isn't configured yet (fill in ALLOWED, BOARD_SLUG and GMAIL, see SETUP.md).")
        if not tool.endswith("__send_message"):
            decide("deny", f"Micky mail guard: Micky may not use {name}. Its only Gmail write is one daily email to its owner.")
        ti = data.get("tool_input", {}) or {}
        to = [str(x).strip().lower() for x in (ti.get("to") or [])]
        problems = []
        if to != [ALLOWED.strip().lower()]:
            problems.append(f"recipient must be exactly the owner's address (got {len(to)} recipient(s), not a match)")
        for field in ("cc", "bcc", "attachments", "draftId", "replyThreadId", "replyToMessageId"):
            if ti.get(field):
                problems.append(f"{field} not allowed")
        state = {}
        if STATE.exists():
            state = json.loads(STATE.read_text(encoding="utf-8") or "{}")
        today = date.today().isoformat()
        if state.get("last_sent") == today:
            problems.append("already sent today's email (limit: one per day)")
        if problems:
            decide("deny", "Micky mail guard: blocked. " + "; ".join(problems))
        state["last_sent"] = today
        STATE.write_text(json.dumps(state), encoding="utf-8")
        sys.exit(0)  # allowed: falls through to the normal permission flow
    except SystemExit:
        raise
    except Exception as e:  # fail closed inside Micky sessions
        decide("deny", f"Micky mail guard: blocked because the check failed ({type(e).__name__}).")


if __name__ == "__main__":
    main()
