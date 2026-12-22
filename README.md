# Affiliate Control Center

A GitHub Actions control plane for the four existing Swar-i-K agents. No local Python, Docker, or local server is required.

## What this repository does
- Checks out the existing agents into `engines/` at run time; it does not fork or overwrite their source repositories.
- Provides one central `workflow_dispatch` entry point.
- Uses Telegram for stage notifications and approval decisions.
- Runs niche/product research, keyword planning, optional SEO article optimization, and the existing video agent's `scenes`, `script`, and `render` modes.
- Preserves each agent's own code and configuration.

## Important architecture truth
This is a **central orchestrator repository**, not a destructive merge of the four upstream repositories. Their original repositories remain the source of truth; Actions checks them out into the central runner. This is safer and preserves upstream functionality. If you literally want every source file copied into one repository, that should be a separate, version-pinned vendoring migration.

## Setup
1. Create a **private** GitHub repository, e.g. `affiliate-control-center`.
2. Upload the contents of this ZIP to its root.
3. Add Actions secrets (Settings → Secrets and variables → Actions):
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID` (your numeric Telegram user/chat ID)
   - `GH_PAT` (fine-grained PAT with Actions: write and Contents: read/write on this central repo; needed for Telegram poller to dispatch a new run). If the four agent repositories are private, the same PAT also needs Contents: read on them, because the default token cannot check out other repositories.
   - `GROQ_API_KEY`
   - Optional YouTube SEO research: `BRAVE_SEARCH_API_KEY` (US web evidence) and `YOUTUBE_API_KEY` (public video metadata, tags and statistics for URL audits; no channel OAuth required)
   - Optional model/service keys required by the video agent: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `INWORLD_API_KEY`, `ELEVENLABS_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `NVIDIA_API_KEY`, `ZAI_API_KEY`, `SAMBANOVA_API_KEY`
   - Add marketplace API secrets only when you have approved access. The AliExpress adapter is a scaffold; it does not pretend credentials or API access exist.
4. In Settings → Actions → General, enable read/write workflow permissions.
5. Run Actions → Affiliate Pipeline → Run workflow.

## Project files
Put or edit project files in `projects/<PROJECT_ID>/`: `facts.yaml`, `assets/`, optional `compare.yaml` or `list.yaml`. The pipeline copies these into the checked-out video agent before scene/script/render stages. Add only assets you have permission to use.

## Telegram approval
The pipeline sends Telegram messages with inline buttons for review checkpoints. The Telegram poller runs every 5 minutes (GitHub scheduled workflows are not real-time). It consumes callback decisions and dispatches the next stage. You can also manually run the workflow from Actions.

The first release sends available research reports, `facts.yaml`, `scenes.md`, and `script.md` as Telegram documents, with approve/reject/automatic buttons. Editing files inside Telegram is not the editing path: edit the corresponding file in the central repo on GitHub, then approve the checkpoint. Large MP4s are delivered as GitHub Actions artifacts, not Telegram attachments. The pipeline includes file paths in each Telegram message.

## Workflow inputs
- `mode`: `niche_discovery` or `provided_niche`
- `niche`: optional topic
- `sources`: `amazon`, `aliexpress`, or `both`
- `approval_profile`: `review_all`, `automatic`, or `custom`
- `run_seo`: optional article branch
- `video_project`: project folder name in the video agent

## Generate a video from a prepared project
Use **Actions → Generate Video from Project** after a research run or your own verified project files have been committed. The workflow automatically downloads, validates and deduplicates configured image URLs into each product's ASIN assets folder; see [IMAGE_ASSETS.md](IMAGE_ASSETS.md). It supports a single-product review from `projects/<ASIN>/facts.yaml`, or a ranked list from `projects/<PROJECT_ID>/list.yaml` plus one `facts.yaml` and rights-cleared `assets/` folder per product. Ranked lists support 3–10 products, including 5, 7, and 10. See [SCRAPER_HANDOFF.md](SCRAPER_HANDOFF.md) for the exact file structure, research rules, and handoff prompt guidance. The workflow defaults to the configured Inworld female voice; paid TTS providers are not silently selected as fallbacks.

## What is and isn't automatic
- Amazon Research Agent: its current `main.py` pipeline is invoked using its current config and workflow environment variables. Its README warns Amazon cloud scraping can be blocked. The pipeline must not be treated as guaranteed.
- Keyword Agent: invokes its current `main.py`.
- SEO Agent: optional; requires you to provide article files and `jobs.csv`. It does not create an article from scratch.
- Video Agent: calls its actual CLI `python -m adagent scenes|script|render <project>`. It needs valid `facts.yaml`/`compare.yaml`/`list.yaml`, your real hands-on notes where required, and rights-cleared assets. AliExpress is supported by the video agent as a supplied project type; it is not scraped by that agent.
- Searcher: `app/web_search.py` is the in-repository, free-first research engine. It searches DuckDuckGo HTML without an API key, optionally prefers Brave when `BRAVE_SEARCH_API_KEY` is configured, extracts public pages with guarded HTTP requests, parses Product JSON-LD/OpenGraph metadata and image candidates, and can use Playwright in GitHub Actions for sparse JavaScript pages. It does not log in, solve CAPTCHAs, bypass anti-bot controls, or guarantee marketplace access. Run it in Actions/cloud; no local setup is required. CLI examples: `python -m app.web_search --query "portable air purifier buying guide"` and `python -m app.web_search --url "https://www.amazon.com/dp/ASIN" --extract-product --render-js`.
- No automatic YouTube publishing.

## Cost and limits
GitHub-hosted runners are cloud compute, not unlimited free compute. Rendering can take a long time and GitHub plan quotas apply. Telegram polling has up to ~5-minute approval latency. Store API keys only as GitHub secrets.

## Safety
The pipeline does not invent hands-on testing, product facts, sales, keyword volume, or asset rights. Unverified fields are explicitly marked. Respect marketplace API terms, website terms, robots rules, rate limits, and affiliate program policies. Never bypass CAPTCHA, paywalls, or access controls.

## Summer Section YouTube SEO

The YouTube SEO engine is separate from the upstream video agent and does not modify that repository.

- **Existing videos:** Run **Actions → Summer Section YouTube SEO**, enter a public YouTube URL, and optionally paste a transcript. It creates title options, a description suggestion, tags, hashtags, thumbnail text, keyword candidates and an evidence report. It does not publish or edit the live video.
- **New videos:** Both **Generate Video from Project** and the main **Affiliate Pipeline** automatically run the SEO engine after the existing video-agent render step and include the SEO package in the workflow artifact.
- **Audience:** US English-speaking product researchers and buyers. Keyword planning prioritizes buying questions, problem-solving searches, comparisons and product-specific queries.
- **Optional secrets:** `GROQ_API_KEY` enables AI-assisted metadata drafting; `BRAVE_SEARCH_API_KEY` adds US web-search evidence; `YOUTUBE_API_KEY` enriches existing-video URL audits with public metadata and one US YouTube search-result sample (about 100 API quota units per run). Without these, deterministic fallback output is produced and missing research is labelled.
- **No fabricated metrics:** The engine does not claim search volume or keyword difficulty unless a verified metric provider is integrated. Search result presence is not search-volume evidence.
- **Disclosure and links:** When the source description is available (via the YouTube API key for existing videos, or the video agent output for new videos), its first disclosure line and affiliate links are preserved. If it was not retrieved, the report warns you not to replace the live description. Review all suggestions before publishing.

Outputs include `SEO_REPORT.md`, `seo_package.json`, `title_options.txt`, `description_suggestion.txt`, `tags.txt`, `hashtags.txt` and `thumbnail_text.txt`.
