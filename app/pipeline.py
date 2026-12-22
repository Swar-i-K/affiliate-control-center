from __future__ import annotations
import argparse, json, os, re, shutil, subprocess, sys, uuid
from pathlib import Path
import requests
import yaml
from app.telegram import send

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "state" / "pipeline.json"
OUT = ROOT / "output"
STAGES = ["niche_discovery", "product_research", "keyword_research", "facts_yaml",
          "assets_scenes", "script", "render", "seo"]
PROJECT_FILES = ("facts.yaml", "compare.yaml", "list.yaml", "scenes.md", "script.md")


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"job_id": uuid.uuid4().hex[:10], "stage_index": 0, "decisions": {}, "status": "new"}


def save(s):
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s, indent=2))


def run(cmd, cwd, env=None):
    e = os.environ.copy()
    e.update(env or {})
    print("+", " ".join(map(str, cmd)), "cwd=", cwd, flush=True)
    subprocess.run(cmd, cwd=cwd, env=e, check=True)


def checkout_path(name):
    return ROOT / "engines" / name


def valid_project(name):
    return bool(name) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) is not None and ".." not in name


def require_project(s):
    p = s.get("video_project") or ""
    if not valid_project(p):
        raise SystemExit("video_project is required (letters, digits, . _ - only). "
                         "Re-run Affiliate Pipeline with stage=resume and video_project=<folder>.")
    return p


def sync_in(video, p):
    """Central repo projects/<p> -> engines/video/projects/<p> (so your GitHub edits are used)."""
    src, dst = ROOT / "projects" / p, video / "projects" / p
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    if not dst.is_dir():
        raise SystemExit(f"Project '{p}' not found in projects/ (central repo) or in the video agent's projects/.")


def sync_out(video, p):
    """Generated files -> central repo, so they are committed, attachable and editable on GitHub."""
    src, dst = video / "projects" / p, ROOT / "projects" / p
    dst.mkdir(parents=True, exist_ok=True)
    for name in PROJECT_FILES:
        if (src / name).is_file():
            shutil.copy2(src / name, dst / name)


def notify_review(s, stage, detail, document_path=None):
    cb = f"decision:{s['job_id']}:{stage}"
    if document_path and Path(document_path).is_file():
        send(f"{stage} review file · {s['job_id']}", document_path=document_path)
    send(f"Affiliate pipeline · {s['job_id']}\nStage: {stage}\n{detail}\n\nEdit the file in the central GitHub repository if needed, then choose:",
         [[{"text": "Approve & continue", "callback_data": cb + ":approve"},
           {"text": "Reject / stop", "callback_data": cb + ":reject"}],
          [{"text": "Continue automatically", "callback_data": cb + ":auto"}]])


def stage_mode(profile, stage, settings):
    if profile == "automatic":
        return "auto"
    if profile == "review_all":
        return "review"
    return settings.get("stages", {}).get(stage, "review")


def dispatch_next(s):
    token = os.getenv("GH_PAT")
    repo = os.getenv("GITHUB_REPOSITORY")
    ref = os.getenv("GITHUB_REF_NAME", "main")
    if not token or not repo:
        send("The next stage is ready, but GH_PAT is missing. Add it as a repository secret and manually rerun Affiliate Pipeline with stage=resume.")
        return
    r = requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/pipeline.yml/dispatches",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        json={"ref": ref, "inputs": {"stage": "resume", "mode": s.get("mode", "provided_niche"),
              "niche": s.get("niche", ""), "sources": s.get("sources", "both"),
              "approval_profile": s.get("approval_profile", "review_all"),
              "video_project": s.get("video_project", ""),
              "run_seo": "true" if s.get("run_seo") else "false"}},
        timeout=30)
    r.raise_for_status()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["niche_discovery", "provided_niche"], default="provided_niche")
    ap.add_argument("--niche", default="")
    ap.add_argument("--sources", choices=["amazon", "aliexpress", "both"], default="both")
    ap.add_argument("--approval-profile", choices=["review_all", "automatic", "custom"], default="review_all")
    ap.add_argument("--stage", default="start")
    ap.add_argument("--video-project", default="")
    ap.add_argument("--run-seo", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config/settings.yml").read_text())
    defaults = cfg.get("defaults", {})

    if a.stage == "start":
        if a.mode == "provided_niche" and not a.niche.strip():
            raise SystemExit("mode=provided_niche needs a niche. Fill the 'niche' input or use mode=niche_discovery.")
        if a.video_project and not valid_project(a.video_project):
            raise SystemExit("video_project may only contain letters, digits, '.', '_' and '-'.")
        s = {"job_id": uuid.uuid4().hex[:10], "stage_index": 0, "decisions": {}, "status": "running",
             "mode": a.mode, "niche": a.niche.strip(), "sources": a.sources,
             "approval_profile": a.approval_profile, "video_project": a.video_project, "run_seo": a.run_seo}
    else:
        if not STATE.exists():
            raise SystemExit("No saved pipeline state to resume. Start a new run (stage=start).")
        s = load_state()
        s.setdefault("decisions", {})
        if s.get("status") == "rejected":
            raise SystemExit("This pipeline run was rejected. Start a new run (stage=start).")
        # A manual resume may supply values that were unknown at start (e.g. the chosen niche or project).
        if a.niche.strip():
            s["niche"] = a.niche.strip()
        if a.video_project:
            if not valid_project(a.video_project):
                raise SystemExit("video_project may only contain letters, digits, '.', '_' and '-'.")
            s["video_project"] = a.video_project
        s["status"] = "running"
    profile = s.get("approval_profile", a.approval_profile)

    # Find the next stage to execute, skipping stages that do not apply (in this run, no extra dispatch).
    while True:
        if s["stage_index"] >= len(STAGES):
            s["status"] = "complete"
            save(s)
            send(f"Pipeline {s['job_id']} completed. Check the Actions artifact for outputs.")
            return
        stage = STAGES[s["stage_index"]]
        mode = stage_mode(profile, stage, cfg)
        if stage == "niche_discovery" and s.get("mode") == "provided_niche":
            mode = "skip"
        if stage == "seo":
            mode = "skip" if not s.get("run_seo") else ("review" if mode == "skip" else mode)
        if mode != "skip":
            break
        s["decisions"][stage] = "skipped"
        s["stage_index"] += 1
        save(s)
        print(f"skipped {stage}", flush=True)

    research = checkout_path("research")
    keyword = checkout_path("keyword")
    video = checkout_path("video")
    seo = checkout_path("seo")
    env = {"GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""), "BRAVE_SEARCH_API_KEY": os.getenv("BRAVE_SEARCH_API_KEY", ""), "YOUTUBE_API_KEY": os.getenv("YOUTUBE_API_KEY", ""), "YOUTUBE_SEO_MODEL": os.getenv("YOUTUBE_SEO_MODEL", "llama-3.3-70b-versatile")}
    niche = s.get("niche", "")
    detail = ""
    OUT.mkdir(exist_ok=True)

    if stage in ("product_research", "keyword_research") and not niche:
        save(s)
        send(f"Affiliate pipeline {s['job_id']}: pick a niche from output/niche_discovery.json, then run Affiliate Pipeline "
             f"with stage=resume and niche=<your niche>. The pipeline is paused before {stage}.")
        return

    if stage == "niche_discovery":
        q = niche or "profitable affiliate niches for consumer products"
        from app.web_search import search
        hits = search(q + " market trends products buyer problems", cfg.get("search", {}).get("max_results", 8))
        (OUT / "niche_discovery.json").write_text(json.dumps({"query": q, "results": hits}, indent=2))
        detail = ("Niche discovery report: output/niche_discovery.json (see the Actions artifact). "
                  "Pick a niche, then rerun with stage=resume and niche=<niche>; do not approve this step without one."
                  if not niche else "Niche discovery report: output/niche_discovery.json")
    elif stage == "product_research":
        # Free public-web evidence runs alongside the existing Amazon research agent.
        # It is supplemental: ASIN identity and product claims still need source verification.
        from app.web_search import research as web_research
        web_queries = [
            f"{niche} products buying guide key features",
            f"{niche} common buyer problems alternatives product comparison",
        ]
        web_reports = []
        for query in web_queries:
            try:
                web_reports.append(web_research(query, count=6, fetch_top=3))
            except Exception as exc:
                web_reports.append({"query": query, "status": "failed", "error": str(exc)})
        (OUT / "web_research.json").write_text(json.dumps(web_reports, ensure_ascii=False, indent=2))
        if s["sources"] in ("amazon", "both"):
            run([sys.executable, "main.py"], research, env | {"RESEARCH_NICHE": niche, "RESEARCH_QUESTION": niche})
        if s["sources"] in ("aliexpress", "both"):
            (OUT / "aliexpress_status.md").write_text(
                "AliExpress research adapter is not yet live-connected. Supply an approved AliExpress Affiliate API app/credentials and confirm its API product-search response schema before enabling automated product discovery. The video agent already accepts supplied AliExpress project facts/media.")
        detail = "Research outputs are under engines/research/output/, output/web_research.json, and output/aliexpress_status.md"
    elif stage == "keyword_research":
        run([sys.executable, "main.py"], keyword, env | {"KEYWORD_NICHE": niche, "KEYWORD_SEEDS": niche})
        detail = "Keyword plan is under engines/keyword/output/"
    elif stage == "facts_yaml":
        detail = ("Review and complete facts.yaml (research agent's video_agent/projects export). Add only verified facts, sources, "
                  "affiliate URL, and your genuine hands_on_notes. Put the approved project in projects/<project>/ of this central "
                  "repository, and make sure video_project is set (rerun with stage=resume and video_project=<project> if not).")
    elif stage == "assets_scenes":
        p = require_project(s)
        sync_in(video, p)
        run([sys.executable, "-m", "adagent", "scenes", p], video, env)
        sync_out(video, p)
        detail = f"Scene plan created: projects/{p}/scenes.md. Check rights and product accuracy of every asset."
    elif stage == "script":
        p = require_project(s)
        sync_in(video, p)
        run([sys.executable, "-m", "adagent", "script", p, "--force"], video, env)
        sync_out(video, p)
        detail = f"Review projects/{p}/script.md."
    elif stage == "render":
        p = require_project(s)
        sync_in(video, p)  # picks up any edits you made to script.md / scenes.md on GitHub
        run([sys.executable, "-m", "adagent", "render", p,
             "--voice", defaults.get("video_voice", "edge_female"),
             "--template", defaults.get("video_template", "best"),
             "--length", str(defaults.get("video_length", "auto"))], video, env)
        # Run SEO after the existing video agent finishes; the upstream agent remains untouched.
        seo_project = video / "projects" / p
        run([sys.executable, "-m", "app.youtube_seo", "--mode", "project",
             "--project", str(seo_project)], ROOT, env)
        detail = (f"Render output: engines/video/projects/{p}/out/ (Actions artifact). "
                  f"YouTube SEO package: engines/video/projects/{p}/out/youtube-seo/.")
    elif stage == "seo":
        run([sys.executable, "main.py"], seo, env)
        detail = "SEO outputs are under engines/seo/output/; provide articles/ and jobs.csv first."

    s["decisions"][stage] = "pending" if mode == "review" else mode
    s["stage_index"] += 1
    s["status"] = "awaiting_approval" if mode == "review" else "running"
    save(s)
    if mode == "review":
        attachment = None
        p = s.get("video_project") or ""
        if stage == "facts_yaml":
            if valid_project(p):
                attachment = ROOT / "projects" / p / "facts.yaml"
            else:
                c = sorted((ROOT / "projects").glob("*/facts.yaml"))
                attachment = c[0] if c else None
        elif stage in ("assets_scenes", "script") and valid_project(p):
            attachment = ROOT / "projects" / p / ("scenes.md" if stage == "assets_scenes" else "script.md")
        elif stage == "product_research":
            r = sorted((research / "output").glob("**/report.md"))
            attachment = r[0] if r else None
        elif stage == "keyword_research":
            r = sorted((keyword / "output").glob("**/keyword_plan.md"))
            attachment = r[0] if r else None
        notify_review(s, stage, detail, attachment)
    else:
        send(f"Affiliate pipeline {s['job_id']}: completed {stage} automatically.\n{detail}")
        dispatch_next(s)


if __name__ == "__main__":
    main()
