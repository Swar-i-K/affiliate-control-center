"""Tests for extracting and saving media exposed by Amazon product-page source."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import yaml

from app import amazon_media


class AmazonMediaTests(unittest.TestCase):
    def test_collects_only_amazon_product_urls_from_list_and_product_facts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "Fabric-Shavers"
            project.mkdir()
            (project / "list.yaml").write_text(yaml.safe_dump({
                "products": [
                    {"id": "B000000001", "product_url": "https://www.amazon.com/dp/B000000001"},
                    {"id": "B000000002"},
                    {"id": "B000000003", "product_url": "https://example.com/dp/B000000003"},
                ]
            }))
            product = root / "B000000002"
            product.mkdir()
            (product / "facts.yaml").write_text(yaml.safe_dump({
                "asin": "B000000002", "product_url": "https://www.amazon.com/gp/product/B000000002"
            }))
            result = amazon_media.collect_amazon_product_urls("Fabric-Shavers", root)
            self.assertEqual(result, {
                "B000000001": ["https://www.amazon.com/dp/B000000001"],
                "B000000002": ["https://www.amazon.com/gp/product/B000000002"],
            })

    def test_extracts_image_and_mp4_from_amazon_page_source(self):
        html = """
        <html><head>
          <meta property="og:image" content="https://m.media-amazon.com/images/I/photo.jpg">
          <meta property="og:video" content="https://m.media-amazon.com/images/S/demo.mp4">
        </head><body>
          <img data-old-hires="https://m.media-amazon.com/images/I/hero.jpg">
          <video data-video-url="https://m.media-amazon.com/images/S/data-clip.mp4"><source type="video/mp4" src="https://m.media-amazon.com/images/S/clip.mp4"></video>
          <script type="application/ld+json">
            {"@type":"VideoObject","contentUrl":"https://m.media-amazon.com/images/S/jsonld-clip.mp4"}
          </script>
          <img src="https://evil.example/not-allowed.jpg">
        </body></html>
        """
        with patch.object(amazon_media, "_fetch_amazon_source", return_value=html):
            images, videos = amazon_media.extract_amazon_media(
                "https://www.amazon.com/dp/B000000001", "B000000001"
            )
        self.assertEqual(set(images), {
            "https://m.media-amazon.com/images/I/photo.jpg",
            "https://m.media-amazon.com/images/I/hero.jpg",
        })
        self.assertEqual(set(videos), {
            "https://m.media-amazon.com/images/S/demo.mp4",
            "https://m.media-amazon.com/images/S/clip.mp4",
            "https://m.media-amazon.com/images/S/data-clip.mp4",
            "https://m.media-amazon.com/images/S/jsonld-clip.mp4",
        })

    def test_rejects_non_amazon_page_url(self):
        with self.assertRaises(ValueError):
            amazon_media._fetch_amazon_source("https://example.com/dp/B000000001")

    def test_downloads_mp4_into_asin_assets_and_deduplicates(self):
        payload = b"\x00\x00\x00\x18ftypisom" + b"video-data"
        response = Mock()
        response.headers = {"Content-Type": "video/mp4", "Content-Length": str(len(payload))}
        response.iter_content.return_value = [payload]
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "projects"
            with patch.object(amazon_media.requests, "get", return_value=response):
                result = amazon_media.download_product_videos(
                    "B000000001",
                    ["https://m.media-amazon.com/images/S/clip.mp4"],
                    root,
                )
            self.assertEqual(len(result["saved"]), 1)
            saved = root / "B000000001" / "assets" / "product-video-01.mp4"
            self.assertEqual(saved.read_bytes(), payload)
            self.assertEqual(result["saved"][0]["sha256"], hashlib.sha256(payload).hexdigest())


if __name__ == "__main__":
    unittest.main()
