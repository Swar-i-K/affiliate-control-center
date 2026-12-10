"""TinyFish-inspired search/fetch/extract primitives (not a visual browser agent)."""
from __future__ import annotations
import ipaddress, os, re, socket, requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse, urljoin

BRAVE = "https://api.search.brave.com/res/v1/web/search"


def search(query: str, count: int = 8) -> list[dict]:
    key = os.getenv("BRAVE_SEARCH_API_KEY")
    if not key:
        return [{"status": "needs_api_key", "message": "Set BRAVE_SEARCH_API_KEY to enable live web search."}]
    r = requests.get(BRAVE, params={"q": query, "count": min(max(count, 1), 20)},
                     headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=20)
    r.raise_for_status()
    data = r.json()
    return [{"title": x.get("title", ""), "url": x.get("url", ""), "description": x.get("description", "")}
            for x in data.get("web", {}).get("results", [])]


def _check_public(url: str) -> None:
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Only public HTTP(S) URLs are supported")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as e:
        raise ValueError(f"Cannot resolve host: {p.hostname}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise ValueError("Refusing to fetch a non-public address")


def fetch(url: str) -> dict:
    headers = {"User-Agent": "AffiliateResearchBot/1.0 (+respectful public-page fetch)"}
    for _ in range(6):  # follow redirects manually so every hop is checked
        _check_public(url)
        r = requests.get(url, headers=headers, timeout=20, allow_redirects=False)
        if r.is_redirect and r.headers.get("Location"):
            url = urljoin(url, r.headers["Location"])
            continue
        break
    else:
        raise ValueError("Too many redirects")
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    for node in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        node.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
    return {"url": url, "status": r.status_code, "title": title, "text": text[:30000]}
