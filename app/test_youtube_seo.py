import unittest
from unittest.mock import patch
from app.youtube_seo import video_id_from_url, build_candidates, make_package

class YouTubeSEOTests(unittest.TestCase):
    def test_video_url_formats(self):
        vid="abcdefghijk"
        self.assertEqual(video_id_from_url("https://www.youtube.com/watch?v="+vid),vid)
        self.assertEqual(video_id_from_url("https://youtu.be/"+vid),vid)
        self.assertEqual(video_id_from_url("https://youtube.com/shorts/"+vid),vid)
    def test_rejects_non_youtube_url(self):
        with self.assertRaises(ValueError): video_id_from_url("https://example.com/video")
    def test_buying_intent_candidates(self):
        terms=build_candidates("Candle Warmer Lamp Review","How to choose a candle warmer","Candle Warmer Lamp")
        self.assertTrue(any("buy" in x or "best" in x for x in terms))
    @patch("app.youtube_seo.research_queries", return_value=[])
    def test_tag_limit(self, _research):
        package=make_package({"title":"Product Review","product_name":"Test Product"},"","")
        self.assertLessEqual(package["tag_characters"],500)
        self.assertTrue(package["primary_keyword"])

if __name__=="__main__": unittest.main()
