from __future__ import annotations
import json, os
from pathlib import Path
import requests
from app.telegram import updates, answer_callback

ROOT = Path(__file__).resolve().parents[1]
OFFSET = ROOT / "state" / "telegram_offset.txt"
STATE = ROOT / "state" / "pipeline.json"


def save_state(state):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))


def dispatch(state):
    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GH_PAT"]
    r = requests.post(
        f"https://api.github.com/repos/{repo}/actions/workflows/pipeline.yml/dispatches",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json={"ref": os.getenv("GITHUB_REF_NAME", "main"),
              "inputs": {"stage": "resume", "mode": state.get("mode", "provided_niche"),
                         "niche": state.get("niche", ""), "sources": state.get("sources", "both"),
                         "approval_profile": state.get("approval_profile", "review_all"),
                         "video_project": state.get("video_project", ""),
                         "run_seo": "true" if state.get("run_seo") else "false"}},
        timeout=30)
    r.raise_for_status()


def main():
    allowed_chat = os.getenv("TELEGRAM_CHAT_ID", "")
    if not allowed_chat:
        raise SystemExit("TELEGRAM_CHAT_ID is required so only you can approve stages")
    off = int(OFFSET.read_text().strip()) if OFFSET.exists() and OFFSET.read_text().strip() else None
    items = updates(off, 0)
    if not items:
        return
    newoff = max(u["update_id"] for u in items) + 1
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    state.setdefault("decisions", {})
    try:
        for u in items:
            cb = u.get("callback_query")
            if not cb:
                continue
            if str(cb.get("from", {}).get("id")) != allowed_chat:
                answer_callback(cb["id"], "Not authorised.")
                continue
            parts = (cb.get("data") or "").split(":")
            if len(parts) != 4 or parts[0] != "decision":
                continue
            _, job, stage, decision = parts
            if job != state.get("job_id"):
                answer_callback(cb["id"], "This approval belongs to an old run.")
                continue
            if state["decisions"].get(stage) != "pending":
                answer_callback(cb["id"], "This stage was already decided.")
                continue
            if decision == "reject":
                state["status"] = "rejected"
                state["decisions"][stage] = "rejected"
                save_state(state)
                answer_callback(cb["id"], "Pipeline stopped.")
                continue
            if decision not in ("approve", "auto"):
                continue
            if decision == "auto":
                # "Continue automatically" must persist, otherwise the next run still asks for review.
                state["approval_profile"] = "automatic"
            state["decisions"][stage] = decision
            state["status"] = "running"
            save_state(state)
            try:
                dispatch(state)
                answer_callback(cb["id"], "Approved. Next stage dispatched.")
            except Exception as e:  # keep the decision retryable instead of looping forever
                print("dispatch failed:", type(e).__name__, e)
                state["decisions"][stage] = "pending"
                state["status"] = "awaiting_approval"
                save_state(state)
                answer_callback(cb["id"], "Could not start the next run. Check GH_PAT, then tap again.")
    finally:
        OFFSET.parent.mkdir(exist_ok=True)
        OFFSET.write_text(str(newoff))


if __name__ == "__main__":
    main()
