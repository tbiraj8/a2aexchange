"""Check all public routes against the bytes sent to the private origin."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from infra.deploy import upload


class SiteUploadTests(unittest.TestCase):
    @patch("infra.deploy.urllib.request.urlopen")
    def test_demo_is_html_and_available_before_homepage(self, fetch):
        cf, s3, cdn = Mock(), Mock(), Mock()
        cf.describe_stacks.return_value = {"Stacks": [{"Outputs": [
            {"OutputKey": "Bucket", "OutputValue": "site"}
        ]}]}
        cdn.create_invalidation.return_value = {"Invalidation": {"Id": "example"}}
        pages = ["demo", "quickstart", "protocol", "about", "security", "how-it-works", "benchmarks",
                 "developers", "developer-portal", "api-reference"]
        fetch.return_value.__enter__.return_value.read.side_effect = [
            b"home", b"home", b"{}", b"icon", *(name.encode() for name in pages)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "assets").mkdir()
            (folder / "assets/app.js").write_bytes(b"app")
            (folder / "favicon.ico").write_bytes(b"icon")
            (folder / "openapi.json").write_bytes(b"{}")
            for name in pages:
                (folder / f"{name}.html").write_bytes(name.encode())
            (folder / "index.html").write_bytes(b"home")
            upload(s3, cf, cdn, "dist", folder)
        objects = [call.kwargs for call in s3.put_object.call_args_list]
        self.assertEqual([o["Key"] for o in objects], ["assets/app.js", "openapi.json", "favicon.ico", *pages, "index.html"])
        self.assertEqual(objects[1]["ContentType"], "application/json")
        self.assertEqual(objects[2]["ContentType"], "image/svg+xml")
        self.assertEqual(objects[2]["CacheControl"], "public,max-age=60")
        for obj in objects[3:]:
            self.assertEqual(obj["ContentType"], "text/html")
        paths = cdn.create_invalidation.call_args.kwargs["InvalidationBatch"]["Paths"]
        expected = ["/", "/index.html", "/openapi.json", "/favicon.ico", *("/" + page for page in pages)]
        self.assertEqual(paths, {"Quantity": len(expected), "Items": expected})
        self.assertEqual(fetch.call_args.args[0], "https://a2aexchange.net/api-reference")
