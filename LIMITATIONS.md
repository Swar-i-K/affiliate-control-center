# Integration status and limitations

## Verified from upstream repository READMEs/workflows
- Video workflow dispatch inputs: `asin`, `mode` (`script`, `render`, `all`, `scenes`, `preview`), `length`, `template`, `voice`, paid TTS flags, angle, preview seconds, force.
- Video CLI is `python -m adagent <mode> <project>`. Rendering requires a populated project directory, source media, and valid facts.
- Research workflow runs `python main.py`, accepts `RESEARCH_QUESTION`, `RESEARCH_NICHE`, `RESEARCH_TERMS`, and requires `GROQ_API_KEY`.
- Keyword workflow runs `python main.py`, accepts `KEYWORD_SEEDS`, `KEYWORD_NICHE`, and requires no key for basic fallback (Groq improves clustering).
- SEO workflow runs `python main.py` against `articles/` and `jobs.csv`; it does not generate a new article.

## Not yet production-verified
- This central integration ZIP has not been pushed into your GitHub account or executed on your Actions runners.
- The four repositories are checked out at their current default branches, not pinned to immutable commit SHAs.
- AliExpress live product research is not implemented because the exact approved API credentials and response schema are not supplied. The video agent can already consume manually supplied AliExpress product facts/assets.
- Telegram approval callback/poller needs a live bot token and GitHub PAT test. Polling is scheduled every five minutes, not instant.
- The current release is an integration starter, not production-certified. It supports stage-by-stage Actions dispatch and Telegram approve/reject/automatic callbacks. Use the GitHub web editor to edit project files; Telegram is the approval channel, not a full file editor.
- Niche and product-stage web research uses the built-in free-first DuckDuckGo HTML search and guarded page extraction. Brave Search is optional when `BRAVE_SEARCH_API_KEY` is configured. Playwright provides a JavaScript rendering fallback, not a full interactive visual agent. It does not sign in, solve CAPTCHAs, bypass bot controls, or guarantee access to marketplace pages.
- `facts.yaml` creation requires mapping the research agent's exported skeleton into the selected video project and human-supplied notes. This mapping should be validated against the actual current output tree before enabling unattended rendering.
- No real render, live marketplace API call, or live Telegram callback has been verified.
