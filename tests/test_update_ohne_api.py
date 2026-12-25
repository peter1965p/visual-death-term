"""Versionsabfrage ohne GitHub-API: Weiterleitung, Versionsliste, API nur im Notfall."""
import json
import unittest

from vdterm import update


class UpdateOhneApi(unittest.TestCase):
    def liste(self, tag):
        return json.dumps({update.REPO: {"tag_name": tag, "body": "Notizen", "assets": []}}).encode()

    def api(self, tag):
        return json.dumps({"tag_name": tag, "body": "", "assets": []}).encode()

    def test_aktuell_ohne_jeden_abruf(self):
        def holen(url):
            raise AssertionError(f"unerwarteter Abruf: {url}")
        self.assertIsNone(update.pruefen(holen, "9.0.0", tag_holen=lambda: "v9.0.0"))

    def test_neue_version_kommt_aus_der_versionsliste_ohne_api(self):
        aufrufe = []

        def holen(url):
            aufrufe.append(url)
            return self.liste("v9.1.0")
        self.assertEqual(update.pruefen(holen, "9.0.0", tag_holen=lambda: "v9.1.0")["version"], "v9.1.0")
        self.assertEqual(aufrufe, [update.MANIFEST])

    def test_veraltete_versionsliste_faellt_auf_die_api_zurueck(self):
        def holen(url):
            return self.liste("v9.0.5") if url == update.MANIFEST else self.api("v9.1.0")
        self.assertEqual(update.pruefen(holen, "9.0.0", tag_holen=lambda: "v9.1.0")["version"], "v9.1.0")

    def test_ohne_weiterleitung_und_ohne_liste_hilft_die_api(self):
        def holen(url):
            if url == update.MANIFEST:
                raise OSError("aus")
            return self.api("v9.2.0")
        self.assertEqual(update.pruefen(holen, "9.0.0", tag_holen=lambda: "")["version"], "v9.2.0")

    def test_weiterleitung_liefert_den_tag(self):
        import urllib.error

        class Opener:
            def open(self, anfrage, timeout=0):
                assert anfrage.full_url == f"https://github.com/{update.REPO}/releases/latest" and "api." not in anfrage.full_url
                raise urllib.error.HTTPError(anfrage.full_url, 302, "Found", {"Location": f"https://github.com/{update.REPO}/releases/tag/v1.2.3"}, None)
        vorher = update.urllib.request.build_opener
        update.urllib.request.build_opener = lambda *a: Opener()
        try:
            self.assertEqual(update.tag_per_weiterleitung(), "v1.2.3")
        finally:
            update.urllib.request.build_opener = vorher


class Paketverwaltet(unittest.TestCase):
    def test_unter_usr_aktualisiert_pacman(self):
        from pathlib import Path
        from unittest import mock
        with mock.patch.object(update, "ORT", Path("/usr/lib/visual-death-term")):
            self.assertTrue(update.paketverwaltet())
        with mock.patch.object(update, "ORT", Path("/home/peter/Programme/visual-death-term")):
            self.assertFalse(update.paketverwaltet())


if __name__ == "__main__":
    unittest.main()
