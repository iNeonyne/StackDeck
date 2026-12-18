import unittest

import stackdeck


class RequestValidationTests(unittest.TestCase):
    def test_missing_content_length_is_empty_body(self):
        self.assertEqual(stackdeck.parse_content_length(None), 0)

    def test_rejects_negative_content_length(self):
        with self.assertRaisesRegex(ValueError, "Invalid Content-Length"):
            stackdeck.parse_content_length("-1")

    def test_rejects_non_numeric_content_length(self):
        with self.assertRaisesRegex(ValueError, "Invalid Content-Length"):
            stackdeck.parse_content_length("chunked")

    def test_rejects_oversized_content_length(self):
        with self.assertRaisesRegex(ValueError, "Request too large"):
            stackdeck.parse_content_length("16385")

    def test_accepts_bounded_content_length(self):
        self.assertEqual(stackdeck.parse_content_length("42"), 42)

    def test_accepts_only_exact_local_origin(self):
        self.assertTrue(stackdeck.local_origin_allowed("http://127.0.0.1:8765", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("http://127.0.0.1:9999", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("https://127.0.0.1:8765", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("http://localhost:8765", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("http://user@127.0.0.1:8765", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("http://127.0.0.1:8765/path", "127.0.0.1", 8765))
        self.assertFalse(stackdeck.local_origin_allowed("not an origin", "127.0.0.1", 8765))

    def test_only_supported_services_are_registered(self):
        self.assertEqual(set(stackdeck.SERVICES), {"sonarr", "prowlarr", "qbittorrent", "jellyfin"})


if __name__ == "__main__":
    unittest.main()
