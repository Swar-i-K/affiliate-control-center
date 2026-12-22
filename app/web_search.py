"""Free, GitHub-Actions-native web search and page extraction.

Primary search: DuckDuckGo HTML (no API key).
Optional search: Brave Search when BRAVE_SEARCH_API_KEY is configured.
Page fetch: requests + BeautifulSoup, with optional Playwright rendering for JS pages.
This is a polite public-page extractor, not an anti-bot bypass or authenticated browser.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BRAVE = "https://api.search.brave.com/res/v1/web/search"
DDG = "https://html.duckduckgo.com/html/"
USER_AGENT = "AffiliateControlCenterResearch/1.0 (+https://github.com/Swar-i-K/affiliate-control-center)"
TIMEOUT = int(os.getenv("WEB_FETCH_TIMEOUT", "20"))
MAX_BODY = 3_000_000


def _check_public(url: str) -> None:
    """Reject non-HTTP and non-public destinations, including redirect targets."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("Only public HTTP(S) URLs are supported")
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve host: {p.hostname}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("Refusing to fetch a non-public address")



def _product_jsonld(soup: BeautifulSoup) -> dict:
    """Find Product JSON-LD without assuming a single schema layout."""
    def walk(value):
        if isinstance(value, list):
            for child in value:
                yield from walk(child)
        elif isinstance(value, dict):
            kind = value.get("@type", [])
            kinds = kind if isinstance(kind, list) else [kind]
            if any(str(k).lower() == "product" for k in kinds):
                yield value
            for key in ("@graph", "mainEntity", "itemListElement"):
                if key in value:
                    yield from walk(value[key])
    for node in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.string or node.get_text())
        except (json.JSONDecodeError, TypeError):
            continue
        for product in walk(data):
            brand = product.get("brand", {})
            if isinstance(brand, dict):
                brand = brand.get("name", "")
            images = product.get("image", [])
            if isinstance(images, str):
                images = [images]
            return {
                "product_name": product.get("name", ""),
                "brand": brand or "",
                "description": product.get("description", ""),
                "image_urls": images if isinstance(images, list) else [],
                "sku": product.get("sku", ""),
                "gtin": product.get("gtin13") or product.get("gtin") or "",
            }
    return {}


def _page_metadata(soup: BeautifulSoup) -> dict:
    def meta(*names):
        for name in names:
            node = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
            if node and node.get("content"):
                return node["content"].strip()
        return ""
    product = _product_jsonld(soup)
    images = list(product.get("image_urls", []))
    for value in (meta("og:image", "twitter:image"),):
        if value:
            images.append(value)
    for img in soup.select("#landingImage, #imgTagWrapperId img, img[data-old-hires]"):
        value = img.get("data-old-hires") or img.get("src")
        if value:
            images.append(value)
    for img in soup.select("[data-a-dynamic-image]"):
        raw = img.get("data-a-dynamic-image", "")
        try:
            images.extend(json.loads(raw).keys())
        except (json.JSONDecodeError, TypeError):
            pass
    product["image_urls"] = list(dict.fromkeys(
        url for url in images if isinstance(url, str) and url.startswith(("https://", "http://"))
    ))[:20]
    product["meta_title"] = meta("og:title", "twitter:title")
    product["meta_description"] = meta("og:description", "description")
    return product

def _clean_text(soup: BeautifulSoup) -> str:
    for node in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        node.decompose()
    return re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))[:30000]


def _brave_search(query: str, count: int) -> list[dict]:
    key = os.getenv("BRAVE_SEARCH_API_KEY")
    if not key:
        return []
    response = requests.get(
        BRAVE, params={"q": query, "count": min(max(count, 1), 20)},
        headers={"X-Subscription-Token": key, "Accept": "application/json",
                 "User-Agent": USER_AGENT}, timeout=TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    return [
        {"title": item.get("title", ""), "url": item.get("url", ""),
         "description": item.get("description", ""), "source": "brave"}
        for item in data.get("web", {}).get("results", [])
        if item.get("url")
    ]


def _ddg_search(query: str, count: int) -> list[dict]:
    response = requests.get(
        DDG, params={"q": query}, headers={"User-Agent": USER_AGENT,
        "Accept": "text/html"}, timeout=TIMEOUT,
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    results: list[dict] = []
    for item in soup.select(".result"):
        link = item.select_one("a.result__a")
        if not link or not link.get("href"):
            continue
        url = link["href"]
        if url.startswith("//"):
            url = "https:" + url
        snippet = item.select_one(".result__snippet")
        results.append({
            "title": link.get_text(" ", strip=True),
            "url": url,
            "description": snippet.get_text(" ", strip=True) if snippet else "",
            "source": "duckduckgo",
        })
        if len(results) >= min(max(count, 1), 20):
            break
    return results


def search(query: str, count: int = 8) -> list[dict]:
    """Search without a paid key; Brave is an optional preferred provider."""
    if not query or not query.strip():
        raise ValueError("Search query cannot be empty")
    errors = []
    if os.getenv("BRAVE_SEARCH_API_KEY"):
        try:
            hits = _brave_search(query.strip(), count)
            if hits:
                return hits
        except requests.RequestException as exc:
            errors.append(f"Brave: {exc}")
    try:
        hits = _ddg_search(query.strip(), count)
        if hits:
            return hits
        return [{"status": "no_results", "provider": "duckduckgo",
                 "message": "The search page returned no parseable results; try again later or inspect the source directly."}]
    except requests.RequestException as exc:
        errors.append(f"DuckDuckGo: {exc}")
    return [{"status": "search_unavailable", "message": "; ".join(errors)}]


def _fetch_static(url: str) -> dict:
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    current = url
    response = None
    for _ in range(6):
        _check_public(current)
        response = requests.get(current, headers=headers, timeout=TIMEOUT,
                                allow_redirects=False, stream=True)
        if response.is_redirect and response.headers.get("Location"):
            next_url = urljoin(current, response.headers["Location"])
            response.close()
            current = next_url
            continue
        break
    else:
        raise ValueError("Too many redirects")
    assert response is not None
    try:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "")
        if "html" not in content_type.lower() and "text" not in content_type.lower():
            raise ValueError(f"Unsupported content type: {content_type or 'unknown'}")
        body = response.raw.read(MAX_BODY + 1, decode_content=True)
        if len(body) > MAX_BODY:
            raise ValueError("Page exceeded the 3 MB extraction limit")
        encoding = response.encoding or "utf-8"
        html = body.decode(encoding, errors="replace")
        soup = BeautifulSoup(html, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        metadata = _page_metadata(soup)
        return {"url": current, "status": response.status_code,
                "title": title, "text": _clean_text(soup), "rendered": False,
                "product": metadata}
    finally:
        response.close()


def _fetch_playwright(url: str) -> dict:
    """Optional JS renderer. It does not log in, solve CAPTCHAs or evade access controls."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed; enable the browser dependency in Actions.") from exc
    _check_public(url)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            def guard_route(route):
                try:
                    _check_public(route.request.url)
                    route.continue_()
                except Exception:
                    route.abort()
            page.route("**/*", guard_route)
            response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if response is None:
                raise RuntimeError("The browser did not receive a page response")
            if response.status >= 400:
                raise RuntimeError(f"Page returned HTTP {response.status}")
            final_url = page.url
            _check_public(final_url)
            page.wait_for_timeout(1200)
            html = page.content()
            soup = BeautifulSoup(html, "html.parser")
            title = soup.title.get_text(" ", strip=True) if soup.title else ""
            metadata = _page_metadata(soup)
            return {"url": final_url, "status": response.status,
                    "title": title, "text": _clean_text(soup), "rendered": True,
                    "product": metadata}
        finally:
            browser.close()


def fetch(url: str, render_js: bool | None = None) -> dict:
    """Extract a public page; optionally render JavaScript pages with Playwright."""
    result = _fetch_static(url)
    use_browser = render_js if render_js is not None else os.getenv("WEB_RENDER_JS", "").lower() in ("1", "true", "yes")
    if use_browser and len(result.get("text", "").strip()) < 500:
        try:
            return _fetch_playwright(result["url"])
        except Exception as exc:
            result["render_warning"] = str(exc)
    result["fetched_at"] = int(time.time())
    return result

def extract_product(url: str, render_js: bool | None = None) -> dict:
    """Extract evidence-backed product identity and image candidates from a public product page."""
    result = fetch(url, render_js=render_js)
    product = result.get("product") or {}
    asin_match = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?]|$)", result["url"], re.I)
    name = product.get("product_name") or product.get("meta_title") or result.get("title", "")
    description = product.get("description") or product.get("meta_description", "")
    status = "needs_review" if not name or result.get("status", 500) >= 400 else "extracted"
    return {
        "asin": asin_match.group(1).upper() if asin_match else "",
        "product_name": name,
        "brand": product.get("brand", ""),
        "description": description,
        "image_urls": product.get("image_urls", []),
        "source_url": result["url"],
        "http_status": result.get("status"),
        "rendered": result.get("rendered", False),
        "extraction_status": status,
        "evidence_note": "Page metadata/schema extraction only; verify claims against the cited source before publishing.",
    }



def research(query: str, count: int = 8, fetch_top: int = 3) -> dict:
    """Search and fetch a small, bounded set of public source pages for a research brief."""
    hits = search(query, count)
    pages = []
    for hit in hits:
        url = hit.get("url", "")
        if not url.startswith(("https://", "http://")) or len(pages) >= max(0, min(fetch_top, 5)):
            continue
        try:
            pages.append(fetch(url))
        except Exception as exc:
            pages.append({"url": url, "extraction_status": "failed", "error": str(exc)})
    return {"query": query, "search_results": hits, "fetched_sources": pages}


if __name__ == "__main__":
    import argparse
    import json as _json

    parser = argparse.ArgumentParser(description="Free web search and product-page extraction")
    parser.add_argument("--query", help="Search the public web")
    parser.add_argument("--url", help="Fetch a public page")
    parser.add_argument("--research", action="store_true", help="Search and fetch a bounded set of source pages")
    parser.add_argument("--extract-product", action="store_true", help="Extract product metadata and image candidates")
    parser.add_argument("--render-js", action="store_true", help="Use Playwright when the static page is sparse")
    parser.add_argument("--count", type=int, default=8)
    args = parser.parse_args()
    if args.query and args.research:
        output = research(args.query, args.count)
    elif args.query:
        output = search(args.query, args.count)
    elif args.url and args.extract_product:
        output = extract_product(args.url, render_js=args.render_js)
    elif args.url:
        output = fetch(args.url, render_js=args.render_js)
    else:
        parser.error("Provide --query or --url")
    print(_json.dumps(output, ensure_ascii=False, indent=2))
