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
        fetch.return_value.__enter__.return_value.read.side_effect = [b"home", b"home", b"demo", b"quickstart", b"protocol"]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "assets").mkdir()
            (folder / "assets/app.js").write_bytes(b"app")
            for name in ("demo", "quickstart", "protocol"):
                (folder / f"{name}.html").write_bytes(name.encode())
            (folder / "index.html").write_bytes(b"home")
            upload(s3, cf, cdn, "dist", folder)
        objects = [call.kwargs for call in s3.put_object.call_args_list]
        self.assertEqual([o["Key"] for o in objects], ["assets/app.js", "demo", "quickstart", "protocol", "index.html"])
        self.assertEqual(objects[1]["ContentType"], "text/html")
        self.assertEqual(objects[1]["Body"], b"demo")
        paths = cdn.create_invalidation.call_args.kwargs["InvalidationBatch"]["Paths"]
        self.assertEqual(paths, {"Quantity": 5, "Items": ["/", "/index.html", "/demo", "/quickstart", "/protocol"]})
        self.assertEqual(fetch.call_args.args[0], "https://a2aexchange.net/protocol")
