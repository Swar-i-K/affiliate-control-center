"""Download, validate and deduplicate configured images plus public Amazon product media."""
from __future__ import annotations

import argparse
import hashlib
import io
import ipaddress
import json
import logging
import socket
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
import yaml
from PIL import Image, ImageFile, UnidentifiedImageError

from app.amazon_media import (
    collect_amazon_product_urls,
    download_product_videos,
    extract_amazon_media,
)

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT / "projects"
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_REDIRECTS = 5
MIN_DIMENSION = 480
Image.MAX_IMAGE_PIXELS = MAX_PIXELS
ImageFile.LOAD_TRUNCATED_IMAGES = False
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger("image-downloader")


def safe_url(url: str) -> bool:
    try:
        p = urlparse(url)
        if p.scheme not in {"http", "https"} or not p.hostname:
            return False
        host = p.hostname.rstrip(".").lower()
        if host in {"localhost", "localhost.localdomain"} or host.endswith((".local", ".internal", ".localhost")):
            return False
        try:
            ips = {ipaddress.ip_address(host)}
        except ValueError:
            ips = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, None)}
        return bool(ips) and all(
            not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)
            for ip in ips
        )
    except (OSError, TypeError, ValueError):
        return False


def fetch_bytes(url: str) -> tuple[bytes, str]:
    current = url
    with requests.Session() as session:
        session.headers.update({
            "User-Agent": "SummerSectionAssetFetcher/1.0 (+https://summersection.com)",
            "Accept": "image/*",
        })
        for _ in range(MAX_REDIRECTS + 1):
            if not safe_url(current):
                raise ValueError("URL or redirect target is not a public HTTP(S) address")
            response = session.get(current, timeout=(10, 25), stream=True, allow_redirects=False)
            if response.is_redirect or response.is_permanent_redirect:
                target = response.headers.get("Location")
                response.close()
                if not target:
                    raise ValueError("Redirect has no Location header")
                current = urljoin(current, target)
                continue
            response.raise_for_status()
            ctype = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
            if not ctype.startswith("image/"):
                response.close()
                raise ValueError("Response is not an image: " + (ctype or "missing Content-Type"))
            if int(response.headers.get("Content-Length") or 0) > MAX_BYTES:
                response.close()
                raise ValueError("Image exceeds 20 MB limit")
            chunks, total = [], 0
            for chunk in response.iter_content(65536):
                if chunk:
                    total += len(chunk)
                    if total > MAX_BYTES:
                        response.close()
                        raise ValueError("Image exceeds 20 MB limit")
                    chunks.append(chunk)
            response.close()
            return b"".join(chunks), current
    raise ValueError("Too many redirects")


def inspect_image(data: bytes) -> tuple[str, int, bytes, int]:
    with Image.open(io.BytesIO(data)) as image:
        image.verify()
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"}:
            raise ValueError("Unsupported image format: " + str(image.format))
        image.seek(0)
        image = image.convert("RGB")
        width, height = image.size
        if width < MIN_DIMENSION or height < MIN_DIMENSION:
            raise ValueError(f"Image too small: {width}x{height}")
        if width * height > MAX_PIXELS:
            raise ValueError("Image exceeds pixel safety limit")
        gray = image.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
        pixels = list(gray.getdata())
        mean = sum(pixels) / len(pixels)
        phash = sum((1 << i) for i, px in enumerate(pixels) if px >= mean)
        image.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, "JPEG", quality=91, optimize=True)
        return hashlib.sha256(data).hexdigest(), phash, output.getvalue(), width


def load_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return value


def urls_from(value) -> list[str]:
    """Accept a URL/list or {url, fallback_urls}; preserve primary-first order."""
    if value is None:
        return []
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, dict):
        values = []
        primary = value.get("url")
        if isinstance(primary, str):
            values.append(primary)
        for key in ("fallback_urls", "urls", "fallbacks"):
            extra = value.get(key)
            if isinstance(extra, str):
                values.append(extra)
            elif isinstance(extra, list):
                values.extend(extra)
    elif isinstance(value, list):
        values = value
    else:
        raise ValueError("image_urls must be a URL, list, or mapping with url/fallback_urls")
    out = []
    for item in values:
        url = item.get("url") if isinstance(item, dict) else item
        if isinstance(url, str) and url.strip():
            out.append(url.strip())
    return list(dict.fromkeys(out))


def collect(project: str) -> dict[str, list[str]]:
    folder = PROJECTS / project
    if (folder / "facts.yaml").is_file():
        facts = load_yaml(folder / "facts.yaml")
        return {str(facts.get("asin") or project).strip(): urls_from(facts.get("image_urls"))}
    config_path = next((folder / name for name in ("list.yaml", "compare.yaml") if (folder / name).is_file()), None)
    if not config_path:
        raise FileNotFoundError(f"No facts.yaml, list.yaml or compare.yaml for {project}")
    config = load_yaml(config_path)
    result: dict[str, list[str]] = {}
    mapping = config.get("image_urls") or {}
    if isinstance(mapping, dict):
        for asin, values in mapping.items():
            result[str(asin).strip()] = urls_from(values)
    products = config.get("products") or []
    if not isinstance(products, list):
        raise ValueError("products must be a YAML list")
    for product in products:
        if isinstance(product, str):
            asin, inline = product.strip(), []
        elif isinstance(product, dict):
            asin = str(product.get("id") or product.get("asin") or "").strip()
            inline = urls_from(product.get("image_urls"))
        else:
            continue
        if not asin:
            continue
        facts = load_yaml(PROJECTS / asin / "facts.yaml")
        result.setdefault(asin, [])
        result[asin] = list(dict.fromkeys(result[asin] + urls_from(facts.get("image_urls")) + inline))
    return result


def hamming(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def existing_hashes(folder: Path) -> tuple[set[str], list[int]]:
    exact, perceptual = set(), []
    if not folder.exists():
        return exact, perceptual
    for path in folder.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
            try:
                sha, phash, _, _ = inspect_image(path.read_bytes())
                exact.add(sha)
                perceptual.append(phash)
            except Exception as exc:
                log.warning("Could not inspect existing asset %s: %s", path, exc)
    return exact, perceptual


def download_asin(asin: str, urls: list[str]) -> dict:
    assets = PROJECTS / asin / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    exact, perceptual = existing_hashes(assets)
    report = {"asin": asin, "saved": [], "duplicates": [], "rejected": [], "attempted": []}
    sequence = 1
    for index, url in enumerate(urls):
        try:
            data, final_url = fetch_bytes(url)
            sha, phash, jpeg, width = inspect_image(data)
            if sha in exact or any(hamming(phash, old) <= 5 for old in perceptual):
                report["duplicates"].append(url)
                continue
            while (assets / f"product-image-{sequence:02d}.jpg").exists():
                sequence += 1
            target = assets / f"product-image-{sequence:02d}.jpg"
            sequence += 1
            target.write_bytes(jpeg)
            exact.add(sha)
            perceptual.append(phash)
            report["saved"].append({
                "file": str(target.relative_to(PROJECTS.parent)),
                "source_url": url, "final_url": final_url,
                "sha256": sha, "width": width,
            })
            log.info("Saved %s", target)
            time.sleep(0.1)
        except (requests.RequestException, ValueError, OSError, UnidentifiedImageError) as exc:
            report["rejected"].append({"url": url, "reason": str(exc)})
            log.warning("Rejected image candidate %s for %s (%s/%s); trying fallback candidates: %s",
                        asin, index + 1, len(urls), url, exc)
    report["attempted"] = len(urls)
    report["fallbacks_used"] = bool(report["saved"] and report["rejected"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    if not args.project.replace("-", "").replace("_", "").isalnum():
        parser.error("Invalid project name")

    mapping = collect(args.project)
    product_pages = collect_amazon_product_urls(args.project, PROJECTS)
    report = {"project": args.project, "products": [], "missing_assets": []}

    for asin, configured_urls in mapping.items():
        if not asin.replace("-", "").replace("_", "").isalnum():
            raise SystemExit(f"Unsafe product folder ID: {asin!r}")
        assets = PROJECTS / asin / "assets"
        video_report = {"saved": [], "duplicates": [], "rejected": []}
        image_urls = list(configured_urls)
        page_urls = product_pages.get(asin, [])

        for page_url in page_urls:
            try:
                page_images, page_videos = extract_amazon_media(page_url, asin)
                image_urls = list(dict.fromkeys(image_urls + page_images))
                video_result = download_product_videos(asin, page_videos, PROJECTS)
                for key in video_report:
                    video_report[key].extend(video_result[key])
            except Exception as exc:
                video_report["rejected"].append({
                    "url": page_url,
                    "reason": f"Amazon page inspection failed: {exc}",
                })
                log.warning("Amazon page fallback failed for %s (%s); configured gallery candidates remain available: %s",
                            asin, page_url, exc)

        if image_urls:
            item = download_asin(asin, image_urls)
            item["configured_urls"] = len(image_urls)
        else:
            exact, _ = existing_hashes(assets)
            item = {
                "asin": asin, "configured_urls": 0, "saved": [],
                "duplicates": [], "rejected": [], "attempted": 0,
                "fallbacks_used": False,
                "existing_valid_images": len(exact),
            }

        item["amazon_product_pages_inspected"] = len(page_urls)
        exact, _ = existing_hashes(assets)
        item["existing_valid_images"] = len(exact)
        item["videos"] = video_report
        report["products"].append(item)

        if not exact:
            report["missing_assets"].append(asin)
            log.error(
                "No valid images remain for %s after trying %s candidates "
                "(%s rejected, %s duplicates).",
                asin, len(image_urls), len(item["rejected"]), len(item["duplicates"]),
            )
        elif item.get("fallbacks_used"):
            log.info("Image fallback succeeded for %s: %s valid images retained after %s rejected candidates.",
                     asin, len(exact), len(item["rejected"]))
        elif not image_urls:
            log.info("No image_urls configured for %s; keeping %s existing valid images", asin, len(exact))

    report_path = PROJECTS / args.project / "image-download-report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    saved = sum(len(item["saved"]) for item in report["products"])
    duplicates = sum(len(item["duplicates"]) for item in report["products"])
    rejected = sum(len(item["rejected"]) for item in report["products"])
    videos = sum(len(item["videos"]["saved"]) for item in report["products"])
    log.info(
        "Media stage finished: %s images, %s videos saved, %s image duplicates, "
        "%s image rejections, %s products missing images",
        saved, videos, duplicates, rejected, len(report["missing_assets"]),
    )
    if report["missing_assets"]:
        log.error("Downloader cannot hand off an incomplete project. Missing images for: %s",
                  ", ".join(report["missing_assets"]))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
