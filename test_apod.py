import unittest
from datetime import date
from unittest.mock import patch, Mock
import requests
import main


class TestApod(unittest.TestCase):
    @patch("main.time.sleep")
    @patch("main.requests.get")
    @patch("main.requests.post")
    def test_api_unavailable(self, post, get, sleep):
        today = main.datetime.now(main.ZoneInfo("America/New_York")).date()
        html = f"""<div class="hds-media-detail-hero"><h2>Space</h2>
        <table class="media-detail-hero__meta-table"><tr><td>{today:%B %d, %Y}</td></tr></table>
        <div class="media-detail-hero__media"><img src="https://assets.science.nasa.gov/test.jpg"></div></div>"""
        get.side_effect = [requests.Timeout(), requests.HTTPError(), requests.Timeout(), Mock(content=html.encode())]
        self.assertEqual(main.get_apod()["image_url"], "https://assets.science.nasa.gov/test.jpg")
        post.assert_not_called()
        self.assertEqual(sleep.call_count, 2)

    @patch("main.requests.get")
    def test_no_stale_date(self, get):
        get.return_value.content = b'<div class="hds-media-detail-hero"><table class="media-detail-hero__meta-table"><tr><td>June 10, 2025</td></tr></table></div>'
        with self.assertRaises(ValueError):
            main.science_apod(date(2026, 12, 12))

    @patch("main.requests.post")
    @patch("main.requests.get")
    @patch("main.sys.argv", ["main.py", "--dry-run"])
    def test_dry_run(self, get, post):
        get.return_value.json.return_value = dict(date=main.datetime.now(main.ZoneInfo("America/New_York")).date().isoformat(),
                                                  media_type="video", url="https://example.com/video")
        main.main()
        post.assert_not_called()
