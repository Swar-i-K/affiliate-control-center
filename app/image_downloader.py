"""Download and validate image_urls from project YAML into per-ASIN assets folders."""
from __future__ import annotations
import argparse, hashlib, io, ipaddress, json, logging, socket, time
from pathlib import Path
from urllib.parse import urljoin, urlparse
import requests, yaml
from PIL import Image, ImageFile, UnidentifiedImageError
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT / "projects"
MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_REDIRECTS = 5
MIN_DIMENSION = 480          # the video agent skips photos under 480 px (assets.min_image_px), so reject them here instead of saving dead files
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
        return bool(ips) and all(not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified) for ip in ips)
    except (OSError, TypeError, ValueError):
        return False

def fetch_bytes(url: str) -> tuple[bytes, str]:
    current = url
    with requests.Session() as session:
        session.headers.update({"User-Agent": "SummerSectionAssetFetcher/1.0 (+https://summersection.com)", "Accept": "image/*"})
        for _ in range(MAX_REDIRECTS + 1):
            if not safe_url(current):
                raise ValueError("URL or redirect target is not a public HTTP(S) address")
            r = session.get(current, timeout=(10, 25), stream=True, allow_redirects=False)
            if r.is_redirect or r.is_permanent_redirect:
                target = r.headers.get("Location")
                r.close()
                if not target:
                    raise ValueError("Redirect has no Location header")
                current = urljoin(current, target)
                continue
            r.raise_for_status()
            ctype = r.headers.get("Content-Type", "").split(";", 1)[0].lower()
            if not ctype.startswith("image/"):
                r.close()
                raise ValueError("Response is not an image: " + (ctype or "missing Content-Type"))
            if int(r.headers.get("Content-Length") or 0) > MAX_BYTES:
                r.close()
                raise ValueError("Image exceeds 20 MB limit")
            chunks, total = [], 0
            for chunk in r.iter_content(65536):
                if chunk:
                    total += len(chunk)
                    if total > MAX_BYTES:
                        r.close()
                        raise ValueError("Image exceeds 20 MB limit")
                    chunks.append(chunk)
            r.close()
            return b"".join(chunks), current
    raise ValueError("Too many redirects")

def inspect_image(data: bytes) -> tuple[str, int, bytes, int]:
    with Image.open(io.BytesIO(data)) as im:
        im.verify()
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"}:
            raise ValueError("Unsupported image format: " + str(im.format))
        im.seek(0)
        im = im.convert("RGB")
        width, height = im.size
        if width < MIN_DIMENSION or height < MIN_DIMENSION:
            raise ValueError(f"Image too small: {width}x{height}")
        if width * height > MAX_PIXELS:
            raise ValueError("Image exceeds pixel safety limit")
        gray = im.convert("L").resize((8, 8), Image.Resampling.LANCZOS)
        pixels = list(gray.getdata())
        mean = sum(pixels) / len(pixels)
        phash = sum((1 << i) for i, px in enumerate(pixels) if px >= mean)
        im.thumbnail((1800, 1800), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=91, optimize=True)
        return hashlib.sha256(data).hexdigest(), phash, out.getvalue(), width

def load_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a YAML mapping")
    return value

def urls_from(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, dict)):
        value = [value]
    if not isinstance(value, list):
        raise ValueError("image_urls must be a URL or list of URLs")
    out = []
    for item in value:
        url = item.get("url") if isinstance(item, dict) else item
        if isinstance(url, str) and url.strip():
            out.append(url.strip())
    return list(dict.fromkeys(out))

def collect(project: str) -> dict[str, list[str]]:
    folder = PROJECTS / project
    if (folder / "facts.yaml").is_file():
        facts = load_yaml(folder / "facts.yaml")
        return {str(facts.get("asin") or project).strip(): urls_from(facts.get("image_urls"))}
    cfg_path = next((folder / n for n in ("list.yaml", "compare.yaml") if (folder / n).is_file()), None)
    if not cfg_path:
        raise FileNotFoundError(f"No facts.yaml, list.yaml or compare.yaml for {project}")
    cfg = load_yaml(cfg_path)
    result: dict[str, list[str]] = {}
    mapping = cfg.get("image_urls") or {}
    if isinstance(mapping, dict):
        for asin, values in mapping.items():
            result[str(asin).strip()] = urls_from(values)
    products = cfg.get("products") or []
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

def discover_amazon_image_urls(asin: str) -> list[str]:
    """Read image candidates exposed by the ASIN-matched Amazon listing."""
    current = "https://www.amazon.com/dp/" + asin
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", "Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"}
    with requests.Session() as session:
        for _ in range(MAX_REDIRECTS + 1):
            if not safe_url(current):
                raise ValueError("Amazon listing redirect is not a public HTTP(S) address")
            response = session.get(current, headers=headers, timeout=(10, 25), allow_redirects=False)
            if response.is_redirect or response.is_permanent_redirect:
                target = response.headers.get("Location")
                response.close()
                if not target:
                    raise ValueError("Amazon listing redirect has no Location header")
                current = urljoin(current, target)
                continue
            response.raise_for_status()
            html = response.text
            response.close()
            break
        else:
            raise ValueError("Too many Amazon listing redirects")
    soup = BeautifulSoup(html, "html.parser")
    found = []
    image = soup.select_one("#landingImage, #imgBlkFront, #main-image")
    if image:
        for attr in ("data-old-hires", "src"):
            value = image.get(attr)
            if value and value.startswith(("https://", "http://")):
                found.append(value)
        dynamic = image.get("data-a-dynamic-image")
        if dynamic:
            try:
                found.extend(json.loads(dynamic).keys())
            except (TypeError, ValueError):
                pass
    for node in soup.select("[data-a-dynamic-image]"):
        try:
            found.extend(json.loads(node.get("data-a-dynamic-image") or "{}").keys())
        except (TypeError, ValueError):
            continue
    return list(dict.fromkeys(x for x in found if isinstance(x, str) and x.startswith("https://")))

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
    report = {"asin": asin, "saved": [], "duplicates": [], "rejected": []}
    seq = 1
    for url in urls:
        try:
            data, final_url = fetch_bytes(url)
            sha, phash, jpeg, width = inspect_image(data)
            if sha in exact or any(hamming(phash, old) <= 5 for old in perceptual):
                report["duplicates"].append(url)
                continue
            while (assets / f"product-image-{seq:02d}.jpg").exists():
                seq += 1
            target = assets / f"product-image-{seq:02d}.jpg"
            seq += 1
            target.write_bytes(jpeg)
            exact.add(sha)
            perceptual.append(phash)
            report["saved"].append({"file": str(target.relative_to(PROJECTS.parent)), "source_url": url, "final_url": final_url, "sha256": sha, "width": width})
            log.info("Saved %s", target)
            time.sleep(0.1)
        except (requests.RequestException, ValueError, OSError, UnidentifiedImageError) as exc:
            report["rejected"].append({"url": url, "reason": str(exc)})
            log.warning("Rejected %s: %s", url, exc)
    return report

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    args = parser.parse_args()
    if not args.project.replace("-", "").replace("_", "").isalnum():
        parser.error("Invalid project name")
    mapping = collect(args.project)
    report = {"project": args.project, "products": [], "missing_assets": []}
    for asin, urls in mapping.items():
        if not asin.replace("-", "").replace("_", "").isalnum():
            raise SystemExit(f"Unsafe product folder ID: {asin!r}")
        if not urls:
            try:
                urls = discover_amazon_image_urls(asin)
                log.info("Discovered %s Amazon listing image candidates for %s", len(urls), asin)
            except (requests.RequestException, ValueError, OSError) as exc:
                log.warning("Amazon image discovery failed for %s: %s", asin, exc)
                report["products"].append({"asin": asin, "saved": [], "duplicates": [], "rejected": [{"url": "https://www.amazon.com/dp/" + asin, "reason": "listing discovery failed: " + str(exc)}]})
                continue
        if not urls:
            report["missing_assets"].append(asin)
            report["products"].append({"asin": asin, "saved": [], "duplicates": [], "rejected": [{"url": "https://www.amazon.com/dp/" + asin, "reason": "Amazon listing exposed no usable image URLs"}]})
            log.error("No downloadable product images found for %s", asin)
            continue
        product_report = download_asin(asin, urls)
        report["products"].append(product_report)
        assets = PROJECTS / asin / "assets"
        if not existing_hashes(assets)[0]:
            report["missing_assets"].append(asin)
    report_path = PROJECTS / args.project / "image-download-report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    saved = sum(len(x["saved"]) for x in report["products"])
    duplicates = sum(len(x["duplicates"]) for x in report["products"])
    rejected = sum(len(x["rejected"]) for x in report["products"])
    log.info("Image stage finished: %s saved, %s duplicates, %s rejected, %s products missing assets",
             saved, duplicates, rejected, len(report["missing_assets"]))
    if report["missing_assets"]:
        log.error("Downloader cannot hand off an incomplete project. Missing assets for: %s",
                  ", ".join(report["missing_assets"]))
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
