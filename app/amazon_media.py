"""Inspect Amazon product-page HTML for public product images and direct MP4 videos."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import re
import socket
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import yaml
from bs4 import BeautifulSoup

log = logging.getLogger("amazon-media")
PAGE_LIMIT = 8 * 1024 * 1024
VIDEO_LIMIT = 250 * 1024 * 1024
UA = "Mozilla/5.0 (compatible; SummerSectionAssetFetcher/1.0; +https://summersection.com)"
AMAZON_PAGE_HOSTS = {"amazon.com", "www.amazon.com"}
AMAZON_MEDIA_SUFFIXES = (".media-amazon.com", ".ssl-images-amazon.com", ".amazon.com")
VIDEO_EXTENSIONS = (".mp4", ".m4v")


def _public_http_url(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme not in {"http", "https"} or not p.hostname:
            return False
        host = p.hostname.rstrip(".").lower()
        if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
            return False
        try:
            addresses = {ipaddress.ip_address(host)}
        except ValueError:
            addresses = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, None)}
        return bool(addresses) and all(
            not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)
            for ip in addresses
        )
    except (OSError, ValueError, TypeError):
        return False


def _amazon_page_url(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower().rstrip(".")
    return p.scheme == "https" and host in AMAZON_PAGE_HOSTS and bool(re.search(r"/(?:dp|gp/product)/[A-Z0-9]{10}", p.path, re.I))


def _amazon_media_url(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower().rstrip(".")
    return p.scheme == "https" and (
        host.endswith(AMAZON_MEDIA_SUFFIXES) or host in {"m.media-amazon.com", "images-na.ssl-images-amazon.com"}
    )


def collect_amazon_product_urls(project: str, projects_root: Path) -> dict[str, list[str]]:
    """Read product_url(s) from per-ASIN facts and project list/compare configuration."""
    folder = projects_root / project
    found: dict[str, list[str]] = {}

    def add(asin: str, value) -> None:
        if not asin:
            return
        values = [value] if isinstance(value, str) else value if isinstance(value, list) else []
        for url in values:
            if isinstance(url, str) and _amazon_page_url(url.strip()):
                found.setdefault(asin, [])
                if url.strip() not in found[asin]:
                    found[asin].append(url.strip())

    facts_path = folder / "facts.yaml"
    if facts_path.is_file():
        facts = yaml.safe_load(facts_path.read_text(encoding="utf-8")) or {}
        asin = str(facts.get("asin") or project).strip()
        add(asin, facts.get("product_url") or facts.get("amazon_product_url"))

    for name in ("list.yaml", "compare.yaml"):
        cfg_path = folder / name
        if not cfg_path.is_file():
            continue
        cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        mapping = cfg.get("product_urls") or cfg.get("amazon_product_urls") or {}
        if isinstance(mapping, dict):
            for asin, value in mapping.items():
                add(str(asin).strip(), value)
        for product in cfg.get("products", []) or []:
            if isinstance(product, dict):
                asin = str(product.get("id") or product.get("asin") or "").strip()
                add(asin, product.get("product_url") or product.get("amazon_product_url"))
                product_facts = projects_root / asin / "facts.yaml"
                if asin and product_facts.is_file():
                    facts = yaml.safe_load(product_facts.read_text(encoding="utf-8")) or {}
                    add(asin, facts.get("product_url") or facts.get("amazon_product_url"))
            elif isinstance(product, str):
                product_facts = projects_root / product / "facts.yaml"
                if product_facts.is_file():
                    facts = yaml.safe_load(product_facts.read_text(encoding="utf-8")) or {}
                    add(product, facts.get("product_url") or facts.get("amazon_product_url"))
    return found


def _fetch_amazon_source(url: str) -> str:
    if not _amazon_page_url(url) or not _public_http_url(url):
        raise ValueError("Only public Amazon.com product pages are supported")
    response = requests.get(url, headers={"User-Agent": UA, "Accept": "text/html"}, timeout=(10, 30), stream=True)
    response.raise_for_status()
    content_type = response.headers.get("Content-Type", "").lower()
    if "html" not in content_type:
        response.close()
        raise ValueError("Amazon product page did not return HTML")
    chunks, total = [], 0
    for chunk in response.iter_content(65536):
        if chunk:
            total += len(chunk)
            if total > PAGE_LIMIT:
                response.close()
                raise ValueError("Amazon page source exceeds 8 MB limit")
            chunks.append(chunk)
    response.close()
    return b"".join(chunks).decode("utf-8", errors="replace")


def extract_amazon_media(page_url: str, asin: str) -> tuple[list[str], list[str]]:
    """Extract image URLs and direct MP4 URLs exposed in Amazon's page source."""
    html = _fetch_amazon_source(page_url)
    soup = BeautifulSoup(html, "html.parser")
    images: list[str] = []
    videos: list[str] = []

    def add(target: list[str], raw: str | None, video: bool = False) -> None:
        if not raw:
            return
        raw = raw.strip().replace("\\/", "/").replace("&amp;", "&").strip(chr(92) + "\"' ")
        if raw.startswith("//"):
            raw = "https:" + raw
        url = urljoin(page_url, raw)
        if not _public_http_url(url):
            return
        if video:
            if _amazon_media_url(url) and urlparse(url).path.lower().endswith(VIDEO_EXTENSIONS):
                target.append(url)
        elif _amazon_media_url(url) and re.search(r"\.(?:jpe?g|png|webp)(?:$|[?#])", url, re.I):
            target.append(url)

    for tag in soup.find_all(["img", "source", "video"]):
        for attr in ("src", "data-src", "data-old-hires", "data-a-dynamic-image", "srcset", "data-video-url", "data-video-src"):
            value = tag.get(attr)
            if not value:
                continue
            is_video = (
                tag.name == "video"
                or (tag.name == "source" and "video" in (tag.get("type") or ""))
                or attr in {"data-video-url", "data-video-src"}
            )
            if attr == "srcset":
                for candidate in value.split(","):
                    add(videos if is_video else images, candidate.strip().split(" ")[0], video=is_video)
            elif attr == "data-a-dynamic-image":
                try:
                    for candidate in json.loads(value).keys():
                        add(images, candidate)
                except (ValueError, TypeError):
                    pass
            else:
                add(videos if is_video else images, value, video=is_video)

    # Structured product/video metadata is frequently embedded as JSON-LD.
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw_json = script.string or script.get_text()
        if not raw_json:
            continue
        try:
            payload = json.loads(raw_json)
        except (ValueError, TypeError):
            continue

        def walk_json(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key.lower() in {"contenturl", "embedurl", "content_url", "video"}:
                        values = value if isinstance(value, list) else [value]
                        for candidate in values:
                            if isinstance(candidate, str):
                                add(videos, candidate, video=True)
                    elif key.lower() in {"image", "thumbnailurl", "thumbnail_url"}:
                        values = value if isinstance(value, list) else [value]
                        for candidate in values:
                            if isinstance(candidate, str):
                                add(images, candidate)
                            elif isinstance(candidate, dict):
                                walk_json(candidate)
                    else:
                        walk_json(value)
            elif isinstance(node, list):
                for value in node:
                    walk_json(value)

        walk_json(payload)

    for meta in soup.find_all("meta"):
        key = (meta.get("property") or meta.get("name") or "").lower()
        value = meta.get("content")
        if key in {"og:image", "twitter:image"}:
            add(images, value)
        if key in {"og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"}:
            add(videos, value, video=True)

    # Amazon embeds media URLs in serialized page-state JSON as well as HTML tags.
    for match in re.findall(r'https?:\\?/\\?/[^\\"\s<>]+', html):
        candidate = match.replace("\\/", "/").rstrip("\\' ,;)")
        if _amazon_media_url(candidate):
            if urlparse(candidate).path.lower().endswith(VIDEO_EXTENSIONS):
                add(videos, candidate, video=True)
            elif re.search(r"\.(?:jpe?g|png|webp)(?:$|[?#])", candidate, re.I):
                add(images, candidate)

    return list(dict.fromkeys(images)), list(dict.fromkeys(videos))


def download_product_videos(asin: str, urls: list[str], projects_root: Path) -> dict:
    assets = projects_root / asin / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    report = {"saved": [], "duplicates": [], "rejected": []}
    known = set()
    for path in assets.glob("product-video-*"):
        if path.is_file():
            try:
                known.add(hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:
                pass
    sequence = 1
    for url in dict.fromkeys(urls):
        try:
            if not _amazon_media_url(url) or not _public_http_url(url):
                raise ValueError("Video URL is not on an Amazon media host")
            with requests.get(url, headers={"User-Agent": UA, "Accept": "video/mp4,*/*"}, timeout=(10, 60), stream=True) as response:
                response.raise_for_status()
                ctype = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if ctype not in {"video/mp4", "application/octet-stream", "binary/octet-stream"}:
                    raise ValueError("Unsupported video response type: " + (ctype or "missing Content-Type"))
                if int(response.headers.get("Content-Length") or 0) > VIDEO_LIMIT:
                    raise ValueError("Video exceeds 250 MB limit")
                chunks, total = [], 0
                for chunk in response.iter_content(1024 * 1024):
                    if chunk:
                        total += len(chunk)
                        if total > VIDEO_LIMIT:
                            raise ValueError("Video exceeds 250 MB limit")
                        chunks.append(chunk)
            data = b"".join(chunks)
            if len(data) < 12 or data[4:8] != b"ftyp":
                raise ValueError("Downloaded file is not a valid MP4 container")
            digest = hashlib.sha256(data).hexdigest()
            if digest in known:
                report["duplicates"].append(url)
                continue
            while (assets / f"product-video-{sequence:02d}.mp4").exists():
                sequence += 1
            target = assets / f"product-video-{sequence:02d}.mp4"
            sequence += 1
            target.write_bytes(data)
            known.add(digest)
            report["saved"].append({"file": str(target.relative_to(projects_root.parent)), "source_url": url, "sha256": digest, "bytes": len(data)})
            log.info("Saved Amazon product video %s", target)
        except (requests.RequestException, OSError, ValueError) as exc:
            report["rejected"].append({"url": url, "reason": str(exc)})
            log.warning("Rejected Amazon product video %s: %s", url, exc)
    return report
