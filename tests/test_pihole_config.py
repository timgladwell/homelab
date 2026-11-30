"""base/pihole-sync/config.py — loading the config files and filling in keys."""

import pathlib
import tempfile
import unittest

import config


class Load(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def load(self, url="http://a", environ=None, clients="clients: []"):
        (self.dir / "config.yaml").write_text(
            f"block_lists:\n  - url: {url}\n    groups: [Default]\nallow_lists:\n  - url: {url}\n"
        )
        if clients is not None:
            (self.dir / "clients.yaml").write_text(clients)
        return config.load(self.dir / "config.yaml", self.dir / "clients.yaml", environ or {})

    def test_fills_in_a_key_in_both_kinds_of_list(self):
        cfg = self.load("https://x/exports/{LIST_KEY}/hostfile.txt", {"LIST_KEY": "abc"})
        self.assertEqual(cfg["block_lists"][0]["url"], "https://x/exports/abc/hostfile.txt")
        self.assertEqual(cfg["allow_lists"][0]["url"], "https://x/exports/abc/hostfile.txt")
        self.assertEqual(cfg["block_lists"][0]["groups"], ["Default"])

    def test_a_url_without_a_placeholder_is_unchanged(self):
        self.assertEqual(self.load("http://a/b%20c")["block_lists"][0]["url"], "http://a/b%20c")

    def test_an_unset_or_empty_key_is_fatal(self):
        for environ in ({}, {"LIST_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "LIST_KEY"):
                self.load("https://x/{LIST_KEY}", environ)

    def test_clients_come_from_the_sites_file(self):
        cfg = self.load(clients="clients:\n  - address: 10.0.0.1\n")
        self.assertEqual(cfg["clients"], [{"address": "10.0.0.1"}])

    def test_an_empty_clients_file_means_no_clients(self):
        self.assertEqual(self.load(clients="")["clients"], [])

    def test_a_missing_clients_file_is_fatal(self):
        with self.assertRaises(FileNotFoundError):
            self.load(clients=None)


if __name__ == "__main__":
    unittest.main()
