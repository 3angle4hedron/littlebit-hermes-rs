"""The console's chat must talk to the server it started, not to :11435 by default."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class TestChatFollowsApiPort(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = os.environ.pop("LITTLEBIT_API_PORT", None)

    def tearDown(self) -> None:
        os.environ.pop("LITTLEBIT_API_PORT", None)
        if self._saved is not None:
            os.environ["LITTLEBIT_API_PORT"] = self._saved

    def test_base_url_defaults_and_follows_the_environment(self) -> None:
        from hub import web_server

        self.assertEqual(web_server.local_api_base(), "http://127.0.0.1:11435/v1")
        os.environ["LITTLEBIT_API_PORT"] = "11535"
        self.assertEqual(web_server.local_api_base(), "http://127.0.0.1:11535/v1")
        os.environ["LITTLEBIT_API_PORT"] = ""
        self.assertEqual(web_server.local_api_base(), "http://127.0.0.1:11435/v1")

    def test_chat_endpoint_is_not_a_literal(self) -> None:
        source = (ROOT / "hub" / "web_server.py").read_text()
        self.assertNotIn('"http://127.0.0.1:11435/v1/chat/completions"', source)


if __name__ == "__main__":
    unittest.main()
