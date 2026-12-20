"""Regression tests for processing every configured product image URL."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from app import image_downloader as downloader


class ImageDownloaderTests(unittest.TestCase):
    def test_urls_from_has_no_twenty_url_cap(self):
        urls = [f"https://images.example/{i}.jpg" for i in range(31)]
        self.assertEqual(downloader.urls_from(urls), urls)

    def test_collect_merges_every_project_and_product_url_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "Sunrise-Alarm-Clocks"
            project.mkdir()
            asin = "TESTIMAGE01"
            product_dir = root / asin
            product_dir.mkdir()
            inline = [f"https://images.example/inline-{i}.jpg" for i in range(12)]
            mapped = [f"https://images.example/map-{i}.jpg" for i in range(12)]
            facts = [f"https://images.example/facts-{i}.jpg" for i in range(12)]
            (project / "list.yaml").write_text(yaml.safe_dump({
                "products": [{"id": asin, "image_urls": inline}],
                "image_urls": {asin: mapped},
            }))
            (product_dir / "facts.yaml").write_text(yaml.safe_dump({"asin": asin, "image_urls": facts}))
            with patch.object(downloader, "PROJECTS", root):
                collected = downloader.collect("Sunrise-Alarm-Clocks")
            self.assertEqual(len(collected[asin]), 36)
            self.assertEqual(set(collected[asin]), set(inline + mapped + facts))

    def test_main_fails_with_actionable_report_when_no_images_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "Fabric-Shavers"
            project.mkdir()
            (project / "list.yaml").write_text(yaml.safe_dump({
                "products": [{"id": "TESTIMAGE03"}]
            }))
            with patch.object(downloader, "PROJECTS", root), \
                 patch("sys.argv", ["image_downloader", "--project", "Fabric-Shavers"]):
                result = downloader.main()
            self.assertEqual(result, 2)
            report = yaml.safe_load((project / "image-download-report.json").read_text())
            self.assertEqual(report["missing_assets"], ["TESTIMAGE03"])
            self.assertEqual(report["products"][0]["configured_urls"], 0)

    def test_main_fails_when_all_configured_images_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root / "Fabric-Shavers"
            project.mkdir()
            product = root / "TESTIMAGE04"
            product.mkdir()
            (project / "list.yaml").write_text(yaml.safe_dump({
                "products": [{"id": "TESTIMAGE04"}]
            }))
            (product / "facts.yaml").write_text(yaml.safe_dump({
                "asin": "TESTIMAGE04",
                "image_urls": ["https://images.example/broken.jpg"],
            }))
            with patch.object(downloader, "PROJECTS", root), \\
                 patch.object(downloader, "fetch_bytes", side_effect=ValueError("not a valid image")), \\
                 patch("sys.argv", ["image_downloader", "--project", "Fabric-Shavers"]):
                result = downloader.main()
            self.assertEqual(result, 2)
            report = yaml.safe_load((project / "image-download-report.json").read_text())
            self.assertEqual(report["missing_assets"], ["TESTIMAGE04"])
            self.assertEqual(report["products"][0]["configured_urls"], 1)
            self.assertEqual(report["products"][0]["existing_valid_images"], 0)
            self.assertEqual(len(report["products"][0]["rejected"]), 1)

    def test_download_asin_attempts_more_than_twenty_urls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = root / "projects"
            projects.mkdir()
            urls = [f"https://images.example/{i}.jpg" for i in range(27)]

            def fake_inspect(data):
                digest = hashlib.sha256(data).digest()
                return digest.hex(), int.from_bytes(digest[:8], "big"), b"jpeg-test", 1200

            with patch.object(downloader, "PROJECTS", projects), \
                 patch.object(downloader, "fetch_bytes", side_effect=lambda url: (url.encode(), url)), \
                 patch.object(downloader, "inspect_image", side_effect=fake_inspect), \
                 patch.object(downloader.time, "sleep"):
                result = downloader.download_asin("TESTIMAGE02", urls)
            self.assertEqual(len(result["saved"]), 27)
            self.assertTrue(all(item["file"].startswith("projects/TESTIMAGE02/assets/") for item in result["saved"]))
            self.assertEqual(result["rejected"], [])
            self.assertEqual(len(list((projects / "TESTIMAGE02" / "assets").glob("product-image-*.jpg"))), 27)


if __name__ == "__main__":
    unittest.main()
