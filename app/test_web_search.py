import unittest
from unittest.mock import Mock, patch

from app import web_search


class WebSearchTests(unittest.TestCase):
    @patch("app.web_search.requests.get")
    def test_duckduckgo_search_parses_results_without_api_key(self, get):
        get.return_value = Mock(
            status_code=200,
            text='<div class="result"><a class="result__a" href="https://example.com/p">Example product</a><a class="result__snippet">Useful detail</a></div>',
        )
        with patch.dict("os.environ", {}, clear=True):
            hits = web_search.search("example product")
        self.assertEqual(hits[0]["title"], "Example product")
        self.assertEqual(hits[0]["url"], "https://example.com/p")
        self.assertEqual(hits[0]["source"], "duckduckgo")

    @patch("app.web_search.socket.getaddrinfo")
    def test_private_addresses_are_rejected(self, getaddrinfo):
        getaddrinfo.return_value = [(None, None, None, None, ("127.0.0.1", 80))]
        with self.assertRaises(ValueError):
            web_search._check_public("http://localhost/admin")


    def test_product_jsonld_and_image_metadata_are_extracted(self):
        html = """<html><head><title>Listing</title>
        <script type="application/ld+json">
        {"@type":"Product","name":"Sample Lamp","brand":{"@type":"Brand","name":"Sample"},"image":["https://cdn.example/item.jpg"],"description":"A test product"}
        </script></head><body></body></html>"""
        from bs4 import BeautifulSoup
        data = web_search._page_metadata(BeautifulSoup(html, "html.parser"))
        self.assertEqual(data["product_name"], "Sample Lamp")
        self.assertEqual(data["brand"], "Sample")
        self.assertIn("https://cdn.example/item.jpg", data["image_urls"])

    @patch("app.web_search._fetch_static")
    def test_js_render_is_only_attempted_for_sparse_pages(self, fetch_static):
        fetch_static.return_value = {"url": "https://example.com", "status": 200,
                                     "title": "", "text": "short", "rendered": False}
        with patch("app.web_search._fetch_playwright", return_value={"rendered": True}) as browser:
            result = web_search.fetch("https://example.com", render_js=True)
        browser.assert_called_once()
        self.assertTrue(result["rendered"])

    @patch("app.web_search._fetch_static")
    def test_js_render_skipped_for_sufficient_static_content(self, fetch_static):
        fetch_static.return_value = {"url": "https://example.com", "status": 200,
                                     "title": "", "text": "x" * 600, "rendered": False}
        with patch("app.web_search._fetch_playwright") as browser:
            result = web_search.fetch("https://example.com", render_js=True)
        browser.assert_not_called()
        self.assertFalse(result["rendered"])


if __name__ == "__main__":
    unittest.main()
