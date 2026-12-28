import json
import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["VDTERM_KEIN_UPDATE"] = "1"
os.environ["HISTFILE"] = os.path.join(tempfile.mkdtemp(), "verlauf")   # Tests dürfen nie in die echte Verlaufsdatei schreiben
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from vdterm import daten, farben, nutzung  # noqa: E402
from vdterm.emulator import Terminal, standard_shell, taste_zu_bytes  # noqa: E402

app = QApplication.instance() or QApplication([])


def warten(s=1.0, bis=None):
    ende = time.time() + s
    while time.time() < ende:
        app.processEvents()
        time.sleep(0.01)
        if bis and bis():
            break


class Tasten(unittest.TestCase):
    K = Qt.KeyboardModifier

    def test_pfeile_normal_und_anwendung(self):
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_Up, self.K.NoModifier, "", False), b"\x1b[A")
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_Up, self.K.NoModifier, "", True), b"\x1bOA")

    def test_strg_buchstabe_ist_steuerzeichen(self):
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_C, self.K.ControlModifier, "\x03", False), b"\x03")
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_K, self.K.ControlModifier, "\x0b", False), b"\x0b")

    def test_strg_umschalt_gehoert_nicht_der_shell(self):
        self.assertIsNone(taste_zu_bytes(Qt.Key.Key_K, self.K.ControlModifier | self.K.ShiftModifier, "\x0b", False))

    def test_alt_und_umlaut(self):
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_B, self.K.AltModifier, "b", False), b"\x1bb")
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_Udiaeresis, self.K.NoModifier, "ü", False), "ü".encode())

    def test_strg_pfeil_modifikator(self):
        self.assertEqual(taste_zu_bytes(Qt.Key.Key_Right, self.K.ControlModifier, "", False), b"\x1b[1;5C")


class Shell(unittest.TestCase):
    def test_standard_ist_bash_auch_wenn_shell_fish_sagt(self):
        alt = os.environ.get("SHELL")
        os.environ["SHELL"] = "/usr/bin/fish"
        try:
            self.assertTrue(standard_shell().endswith("bash"))
        finally:
            os.environ["SHELL"] = alt or "/bin/bash"

    def test_heredoc_laeuft_wie_in_bash(self):
        t = Terminal(None, tempfile.gettempdir())
        t.resize(700, 240)
        t.show()
        warten(0.6)
        t.schreiben("cat <<'EOF'\nzeile $HOME\nEOF\r")
        warten(3, lambda: any(z.startswith("zeile $HOME") for z in t.screen.display))
        self.assertTrue(any(z.startswith("zeile $HOME") for z in t.screen.display))
        t.beenden()

    def test_befehl_laeuft_und_farbe_kommt_an(self):
        t = Terminal(["/bin/sh", "-c", "printf 'hallo \\033[38;2;255;154;46mfarbe\\033[0m ❯ ü\\n'; sleep 0.2"])
        t.resize(500, 200)
        t.show()
        warten(3, lambda: not t.lebt)
        zeile = t.screen.display[0]
        self.assertIn("hallo farbe ❯ ü", zeile)
        zeichen = t.screen.buffer[0][6]
        self.assertEqual(farben.terminalfarbe(zeichen.fg, False, None).name(), "#ff9a2e")
        self.assertFalse(t.lebt)

    def test_eingabe_geht_an_die_shell(self):
        t = Terminal(["/bin/sh"])
        t.resize(500, 200)
        t.show()
        warten(0.5)
        t.schreiben("echo abc$((1+2))\r")
        warten(3, lambda: any(z.startswith("abc3") for z in t.screen.display))
        self.assertTrue(any(z.startswith("abc3") for z in t.screen.display))
        t.beenden()

    def test_geklammertes_einfuegen(self):
        t = Terminal(["/bin/sh"])
        t.screen.geklammert = True
        gesendet = []
        t.schreiben = gesendet.append
        t.einfuegen("ls\n")
        self.assertEqual(gesendet[0], b"\x1b[200~ls\n\x1b[201~")
        t.beenden()


class Daten(unittest.TestCase):
    def test_ssh_hosts_ohne_platzhalter(self):
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "config"
            c.write_text("Host *\n  ServerAliveInterval 30\nHost pve proxmox\n  HostName 192.168.178.210\nHost web # Kommentar\n  HostName example.org\n")
            h = daten.ssh_hosts(c)
        self.assertEqual([x["name"] for x in h], ["pve", "proxmox", "web"])
        self.assertEqual(h[0]["adresse"], "192.168.178.210")

    def test_ziel_gueltig_lehnt_optionen_und_shell_zeichen_ab(self):
        for gut in ("pve", "peter@192.168.178.210", "host.example.org", "u@[::1]"):
            self.assertTrue(daten.ziel_gueltig(gut), gut)
        for schlecht in ("-oProxyCommand=evil", "a;b", "a b", "$(x)", "a`b`", "", "a\nb", "-v"):
            self.assertFalse(daten.ziel_gueltig(schlecht), schlecht)

    def test_verlauf_neueste_zuerst_ohne_doppelte_mit_zeit(self):
        with tempfile.TemporaryDirectory() as d:
            b = Path(d) / ".bash_history"
            b.write_text("ls\n#1700000000\ngit status\nls\ncd x\n")
            z = Path(d) / ".zsh_history"
            z.write_text(": 1700000100:0;make test\n")
            v = daten.verlauf([b, z])
        self.assertEqual([e["befehl"] for e in v], ["make test", "cd x", "ls", "git status"])
        self.assertEqual(v[0]["zeit"], 1700000100)
        self.assertEqual(v[3]["zeit"], 1700000000)

    def test_host_speichern_und_entfernen(self):
        with tempfile.TemporaryDirectory() as d:
            daten.KONFIG = Path(d)
            daten.HOSTS_DATEI = Path(d) / "hosts.json"
            daten.host_speichern("pbx", "root@192.168.178.220")
            self.assertEqual(daten.eigene_hosts()[0]["ziel"], "root@192.168.178.220")
            with self.assertRaises(ValueError):
                daten.host_speichern("böse", "-oProxyCommand=x")
            daten.host_entfernen("pbx")
            self.assertEqual(daten.eigene_hosts(), [])

    def test_aws_eintrag_liest_nur_profil_und_region(self):
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "config"
            c.write_text("[default]\nregion = us-east-1\n[profile claude-admin]\nregion = eu-central-1\nsso_start_url = https://x\n[profile andere]\n")
            e = daten.aws_eintrag(c, vorhanden=True)
            self.assertEqual(e["name"], "aws")
            self.assertEqual(e["umgebung"]["AWS_PROFILE"], "claude-admin")
            self.assertEqual(e["umgebung"]["AWS_DEFAULT_REGION"], "eu-central-1")
            self.assertNotIn("sso", str(e))
            c.write_text("[default]\n")
            self.assertEqual(daten.aws_eintrag(c, vorhanden=True)["umgebung"]["AWS_PROFILE"], "default")
            self.assertIsNone(daten.aws_eintrag(c, vorhanden=False))
            self.assertIsNone(daten.aws_eintrag(Path(d) / "gibtsnicht", vorhanden=True))

    def test_aws_konsole_eintrag_und_url_pruefung(self):
        with tempfile.TemporaryDirectory() as d:
            c = Path(d) / "config"
            c.write_text("[profile claude-admin]\nregion = eu-central-1\n")
            e = daten.aws_konsole_eintrag(c, vorhanden=True)
            self.assertEqual(e["url"], "https://eu-central-1.console.aws.amazon.com/console/home?region=eu-central-1")
            self.assertTrue(daten.url_gueltig(e["url"]))
            c.write_text("[profile x]\nregion = böse/../x\n")
            self.assertIn("eu-central-1", daten.aws_konsole_eintrag(c, vorhanden=True)["url"])
        for schlecht in ("http://eu-central-1.console.aws.amazon.com/", "https://evil.example.com/", "https://x.console.aws.amazon.com.evil.com/", "file:///etc/passwd", "javascript:alert(1)"):
            self.assertFalse(daten.url_gueltig(schlecht), schlecht)

    def test_vor(self):
        self.assertEqual(daten.vor(1000, 1090), "vor 1 Min")
        self.assertEqual(daten.vor(0), "")


class Messwerte(unittest.TestCase):
    def test_temperaturen_ein_hauptsensor_je_geraet(self):
        from vdterm import messwerte
        with tempfile.TemporaryDirectory() as d:
            for i, (name, sensoren) in enumerate((("k10temp", {"temp1": ("Tctl", 49000)}), ("nvme", {"temp1": ("Composite", 36000), "temp2": ("Sensor 1", 99000)}),
                                                  ("nvme", {"temp1": ("Composite", 40000)}), ("leer", {}))):
                h = Path(d) / f"hwmon{i}"
                h.mkdir()
                (h / "name").write_text(name + "\n")
                for t, (label, wert) in sensoren.items():
                    (h / f"{t}_label").write_text(label + "\n")
                    (h / f"{t}_input").write_text(f"{wert}\n")
            (Path(d) / "hwmon0" / "fan1_input").write_text("1200\n")
            self.assertEqual(messwerte.temperaturen(Path(d)), [("CPU", 49.0), ("NVMe", 36.0), ("NVMe 2", 40.0)])
            self.assertEqual(messwerte.luefter(Path(d)), [1200])

    def test_platten_ein_eintrag_je_geraet_und_groessenformat(self):
        from vdterm import messwerte
        with tempfile.TemporaryDirectory() as d:
            m = Path(d) / "mounts"
            m.write_text(f"/dev/a {d} btrfs rw 0 0\n/dev/a {d}/unter btrfs rw 0 0\ntmpfs /tmp tmpfs rw 0 0\n/dev/b /gibtsnicht ext4 rw 0 0\n")
            p = messwerte.platten(m)
            self.assertEqual([x["ort"] for x in p], [d])
            self.assertGreater(p[0]["gesamt"], 0)
        self.assertEqual(messwerte.groesse(236 * 1024 ** 3), "236 GB")
        self.assertEqual(messwerte.groesse(2 * 1024 ** 4), "2,0 TB")
        self.assertEqual(messwerte.groesse(1.5 * 1024 ** 3), "1,5 GB")

    def test_top_prozesse(self):
        from vdterm import messwerte
        alt = {1: ("a", 100, 10), 2: ("b", 100, 20)}
        neu = {1: ("a", 100 + messwerte.TAKT * 2, 10), 2: ("b", 100, 20), 3: ("neu", 5, 1)}
        top = messwerte.top_prozesse(neu, alt, 4.0)
        self.assertEqual(top[0][0], "a")
        self.assertAlmostEqual(top[0][1], 50.0)
        self.assertEqual(len(messwerte.prozess_ticks()) > 5, True)


class DatentraegerUndOllama(unittest.TestCase):
    def test_platten_io_zaehlt_nur_ganze_datentraeger(self):
        from vdterm import messwerte
        with tempfile.TemporaryDirectory() as d:
            ds = Path(d) / "diskstats"
            ds.write_text("   8 0 sda 1 0 100 0 1 0 50 0 0 0 0\n   8 1 sda1 1 0 99 0 1 0 49 0 0 0 0\n"
                          " 259 0 nvme0n1 1 0 10 0 1 0 5 0 0 0 0\n 259 1 nvme0n1p1 1 0 10 0 1 0 5 0 0 0 0\n   7 0 loop0 1 0 7 0 1 0 7 0 0 0 0\n 251 0 zram0 1 0 8 0 1 0 8 0 0 0 0\n")
            self.assertEqual(messwerte.platten_io(ds), (110 * 512, 55 * 512))

    def test_ollama_abfrage_mit_attrappe(self):
        import http.server
        import json as _json
        import threading
        from vdterm import messwerte

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/ps":
                    body = _json.dumps({"models": [{"name": "llama3:8b", "size": 6_000_000_000, "size_vram": 4_500_000_000, "expires_at": "x"}, "kaputt"]}).encode()
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            r = messwerte.ollama_abfragen(f"http://127.0.0.1:{srv.server_port}")
            self.assertEqual([m["name"] for m in r["modelle"]], ["llama3:8b"])
            self.assertEqual(r["modelle"][0]["vram"], 4_500_000_000)
        finally:
            srv.shutdown()
        self.assertIsNone(messwerte.ollama_abfragen(f"http://127.0.0.1:{srv.server_port}"))   # nichts mehr da → None

    def test_fern_io_wird_zur_rate(self):
        from vdterm import messwerte
        _, z = messwerte.fern_auswerten(["io 1000 2000"], {}, 100.0)
        w, _ = messwerte.fern_auswerten(["io 3000 2500"], z, 102.0)
        self.assertEqual(w["io"], (1000.0, 250.0))


class FernMonitor(unittest.TestCase):
    def test_ferne_messung_wird_wie_lokal_ausgewertet(self):
        from vdterm import messwerte
        block1 = ["model AMD Ryzen 5 PRO 3400G with Radeon Vega Graphics", "kerne 8", "stat cpu  100 0 100 800 0 0 0 0", "MemTotal: 1000 kB", "MemAvailable: 250 kB",
                  "SwapTotal: 100 kB", "SwapFree: 100 kB", "load 0.50 0.4 0.3 1/200 99", "up 90000.5 1.0", "net 1000 2000",
                  "hw k10temp", "t Tctl 49000", "hw acpitz", "t - 30000", "disk /dev/nvme0n1p3 / 1000 400", "disk /dev/nvme0n1p3 /home 1000 400", "top 12.5 2048 python"]
        w, z = messwerte.fern_auswerten(block1, {}, 1000.0)
        self.assertEqual(w["kerne"], 8)
        self.assertAlmostEqual(w["ram"], 0.75)
        self.assertEqual(w["temps"], [("CPU", 49.0), ("Board", 30.0)])
        self.assertEqual([d["ort"] for d in w["platten"]], ["/"])
        self.assertEqual(w["top"], [("python", 12.5, 2048 * 1024)])
        block2 = ["stat cpu  200 0 200 900 0 0 0 0", "net 3000 4000"]
        w2, _ = messwerte.fern_auswerten(block2, z, 1002.0)
        self.assertAlmostEqual(w2["cpu"], 2 / 3)          # 300 Ticks vergangen, davon 100 im Leerlauf
        self.assertEqual(w2["netz"], (1000.0, 1000.0))

    def test_fernquelle_lehnt_ungueltiges_ziel_ab(self):
        from vdterm import messwerte
        with self.assertRaises(ValueError):
            messwerte.FernQuelle("-oProxyCommand=x")

    def test_fernskript_laeuft_in_sh_und_liefert_auswertbare_werte(self):
        import subprocess
        from vdterm import messwerte
        skript = messwerte.FERN_SKRIPT.replace("sleep 1\ndone", "break\ndone")
        out = subprocess.run(["sh", "-s"], input=skript, capture_output=True, text=True, timeout=30).stdout
        bloecke = [b.strip().splitlines() for b in out.split("@@")]
        w, _ = messwerte.fern_auswerten(bloecke[0] + bloecke[1], {}, time.time())
        self.assertGreater(w["ram_gb"][1], 0)
        self.assertGreater(w["kerne"], 0)

    def test_bloecke_speichern_und_laden(self):
        from vdterm import messwerte
        with tempfile.TemporaryDirectory() as d:
            b = messwerte.Bloecke(Path(d) / "term.json")
            self.assertTrue(b.an("temps"))
            b.setzen("temps", False)
            self.assertFalse(messwerte.Bloecke(Path(d) / "term.json").an("temps"))
            self.assertTrue(messwerte.Bloecke(Path(d) / "term.json").an("cpu"))


class Nutzung(unittest.TestCase):
    def zeile(self, wann, ein=10, aus=20, neu=100, lesen=1000, modell="claude-sonnet-5-5", rid="r"):
        from datetime import datetime, timezone
        return json.dumps({"timestamp": datetime.fromtimestamp(wann, timezone.utc).isoformat().replace("+00:00", "Z"), "requestId": rid,
                           "message": {"id": "m" + rid, "model": modell, "usage": {"input_tokens": ein, "output_tokens": aus,
                                                                                  "cache_creation_input_tokens": neu, "cache_read_input_tokens": lesen}}}) + "\n"

    def test_leser_zaehlt_doppelte_nur_einmal_und_liest_inkrementell(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "projects" / "x"
            p.mkdir(parents=True)
            datei = p / "s1.jsonl"
            jetzt = time.time()
            datei.write_text(self.zeile(jetzt - 60, rid="1") + self.zeile(jetzt - 60, rid="1") + self.zeile(jetzt - 30, rid="2"))
            l = nutzung.Leser(Path(d))
            l.aktualisieren()
            self.assertEqual(len(l.eintraege), 2)
            with open(datei, "a") as f:
                f.write(self.zeile(jetzt - 10, rid="3"))
                f.write('{"halbe zeile')
            l.aktualisieren()
            self.assertEqual(len(l.eintraege), 3)

    def test_auswertung_fenster_heute_kontext(self):
        jetzt = time.time()
        e = [(jetzt - 600, 130, 1000, "claude-sonnet-5-5", 1110, "s"), (jetzt - 60, 130, 5000, "claude-sonnet-5-5", 5110, "s")]
        a = nutzung.auswerten(e, jetzt)
        self.assertTrue(a["aktiv"])
        self.assertEqual(a["fenster"], 260)
        self.assertEqual(a["kontext"], 5110)
        self.assertEqual(a["kontext_max"], 200_000)
        self.assertAlmostEqual(a["fenster_pct"], 1.0)           # einziges Fenster = höchster Wert
        self.assertEqual(nutzung.auswerten(e, jetzt, {"fenster": 1000})["fenster_pct"], 0.26)

    def test_sitzung_zaehlt_nur_zusammenhaengende_aktivitaet(self):
        jetzt = time.time()
        e = [(jetzt - 5 * 86400, 1, 0, "m", 1, "s"), (jetzt - 1500, 1, 0, "m", 1, "s"), (jetzt - 100, 1, 0, "m", 1, "s")]
        self.assertEqual(nutzung.auswerten(e, jetzt)["sitzung_min"], 25)

    def test_ohne_eintraege(self):
        self.assertFalse(nutzung.auswerten([])["da"])

    def test_modellwechsel_vor_der_naechsten_antwort(self):
        from datetime import datetime, timezone
        jetzt = time.time()
        def befehl(wann, text):
            return json.dumps({"type": "user", "timestamp": datetime.fromtimestamp(wann, timezone.utc).isoformat(),
                               "message": {"role": "user", "content": text}}) + "\n"
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "projects" / "x"
            p.mkdir(parents=True)
            datei = p / "s1.jsonl"
            datei.write_text(self.zeile(jetzt - 60) + befehl(jetzt - 30, "<local-command-stdout>Set model to `Opus 5.6` and saved as your default for new sessions</local-command-stdout>")
                             + befehl(jetzt - 20, "er schrieb: Set model to Haiku"))
            l = nutzung.Leser(Path(d))
            l.aktualisieren()
            modell = lambda: nutzung.modellname(nutzung.auswerten(list(l.eintraege.values()), jetzt, wechsel=l.wechsel)["modell"])
            self.assertEqual(modell(), "Opus 5.6")
            with open(datei, "a") as f:
                f.write(self.zeile(jetzt - 10, rid="2"))
            l.aktualisieren()
            self.assertEqual(modell(), "Sonnet 5.5")

    def test_modellname(self):
        self.assertEqual(nutzung.modellname("claude-sonnet-5-5"), "Sonnet 5.5")
        self.assertEqual(nutzung.modellname("claude-opus-4-1-20250805"), "Opus 4.1")
        self.assertEqual(nutzung.modellname("claude-fable-5-2"), "Fable 5.2")
        self.assertEqual(nutzung.modellname(""), "–")

    def test_kurz_und_dauer(self):
        self.assertEqual(nutzung.kurz(18_400_000), "18,4 Mio")
        self.assertEqual(nutzung.kurz(148_000), "148 k")
        self.assertEqual(nutzung.dauer(221), "3 Std 41 Min")


class Fenster(unittest.TestCase):
    def test_reiter_teilen_schliessen_und_palette(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        warten(0.5)
        self.assertEqual(w.reiter.count(), 1)
        seite = w.aktuelle_seite()
        self.assertEqual(len(seite.kacheln()), 2)           # Shell + Monitor
        w.teilen_aktive(Qt.Orientation.Vertical)
        self.assertEqual(len(seite.kacheln()), 3)
        w.neuer_reiter()
        self.assertEqual(w.reiter.count(), 2)
        w.reiter.setCurrentIndex(0)
        self.assertIs(w.aktuelle_seite(), seite)
        w.palette.oeffnen(w.aktionen(), hosts=[{"name": "pve", "ziel": "pve", "adresse": "1.2.3.4"}],
                          eintraege=[{"befehl": "git status", "zeit": 0}, {"befehl": "ls", "zeit": 0}])
        w.palette.suche.setText("git")
        self.assertEqual(sum(1 for i in range(w.palette.liste.count()) if w.palette.liste.item(i).data(Qt.ItemDataRole.UserRole + 1) == "verlauf"), 1)
        w.palette.schliessen()
        k = seite.aktive
        w.kachel_schliessen(k, nachfragen=False)
        self.assertEqual(len(seite.kacheln()), 2)
        w.beenden_bestaetigt = True
        w.close()

    def test_exit_schliesst_die_kachel(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        seite = w.aktuelle_seite()
        t = seite.terminals()[0]
        t.schreiben("exit\r")
        warten(4, lambda: len(seite.kacheln()) == 1)
        self.assertEqual(len(seite.kacheln()), 1)           # nur der Monitor bleibt
        w.beenden_bestaetigt = True
        w.close()

    def test_neuer_reiter_oeffnet_im_ordner_des_aktuellen(self):
        from vdterm.fenster import Hauptfenster
        with tempfile.TemporaryDirectory() as d:
            w = Hauptfenster(ordner=d)
            w.show()
            warten(1.0, lambda: w.aktives_terminal().ordner() == os.path.realpath(d))
            w.neuer_reiter()
            warten(1.0, lambda: w.aktives_terminal().ordner() == os.path.realpath(d))
            self.assertEqual(os.path.realpath(w.aktives_terminal().ordner()), os.path.realpath(d))
            w.beenden_bestaetigt = True
            w.close()

    def test_aws_reiter_hat_profil_in_der_umgebung_und_gibt_sie_beim_teilen_weiter(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        w.host_reiter({"name": "aws", "ziel": "", "art": "aws", "umgebung": {"AWS_PROFILE": "testprofil", "AWS_DEFAULT_REGION": "eu-central-1"}, "adresse": "x"})
        s = w.aktuelle_seite()
        t = s.terminals()[0]
        t.schreiben("echo P=$AWS_PROFILE R=$AWS_DEFAULT_REGION\r")
        warten(3, lambda: any(z.startswith("P=testprofil") for z in t.screen.display))
        self.assertTrue(any(z.startswith("P=testprofil R=eu-central-1") for z in t.screen.display))
        w.teilen_aktive(Qt.Orientation.Horizontal)
        t2 = s.aktive.terminal()
        t2.schreiben("echo Q=$AWS_PROFILE\r")
        warten(3, lambda: any(z.startswith("Q=testprofil") for z in t2.screen.display))
        self.assertTrue(any(z.startswith("Q=testprofil") for z in t2.screen.display))
        self.assertEqual(w.windowTitle().split(" — ")[0], "aws  ›  AWS")
        w.beenden_bestaetigt = True
        w.close()

    def test_knoepfe_zeigen_die_hand(self):
        from PyQt6.QtWidgets import QAbstractButton, QTabBar
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        warten(0.4)
        knoepfe = w.findChildren(QAbstractButton)
        self.assertGreater(len(knoepfe), 15)
        ohne = [b.text() or b.toolTip() or b.objectName() for b in knoepfe if b.cursor().shape() != Qt.CursorShape.PointingHandCursor]
        self.assertEqual(ohne, [])
        self.assertTrue(all(t.cursor().shape() == Qt.CursorShape.PointingHandCursor for t in w.findChildren(QTabBar)))
        w.beenden_bestaetigt = True
        w.close()

    def test_strg_k_oeffnet_die_palette_im_leerlauf_und_schreibt_zeiten_in_den_verlauf(self):
        from PyQt6.QtTest import QTest
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        t = w.aktives_terminal()
        t.setFocus()
        warten(1.0)
        QTest.keyClick(t, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        warten(0.3)
        self.assertTrue(w.palette.isVisible())
        w.palette.schliessen()
        t.schreiben("echo zeitprobe\r")
        datei = Path(os.environ["HISTFILE"])
        warten(4, lambda: datei.exists() and "zeitprobe" in datei.read_text())
        e = [x for x in daten.verlauf([datei]) if x["befehl"] == "echo zeitprobe"]
        self.assertTrue(e and e[0]["zeit"] > 1_700_000_000, e)
        w.beenden_bestaetigt = True
        w.close()

    def test_monitor_zeichnet_mit_echten_werten_in_allen_groessen(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.show()
        monitor = w.aktuelle_seite().kacheln()[1].inhalt
        warten(6, lambda: monitor.sys and (monitor.ki or not monitor.quelle.ki_da))
        for breite, hoehe in ((1900, 1040), (1100, 700), (700, 480), (420, 300)):
            w.resize(breite, hoehe)
            warten(0.3)
            self.assertFalse(w.grab().isNull())     # ein Fehler im Zeichnen würde das ganze Programm beenden
        w.beenden_bestaetigt = True
        w.close()

    def test_ungueltiger_host_startet_nichts(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster(ordner=tempfile.gettempdir())
        w.host_reiter({"name": "x", "ziel": "-oProxyCommand=evil"})
        self.assertEqual(w.reiter.count(), 1)
        w.beenden_bestaetigt = True
        w.close()


class Modellwechsel(unittest.TestCase):
    def test_empfehlung_nach_aufgabe(self):
        from vdterm.modellwahl import empfehlen
        self.assertEqual(empfehlen("nenn mir paar Hashtags")[0], "haiku")
        self.assertEqual(empfehlen("Fehler beim Login beheben")[0], "sonnet")
        self.assertEqual(empfehlen("Security Audit vom Backend")[0], "opus")
        self.assertEqual(empfehlen("Security Audit vom Backend", 0.6)[0], "opusplan")
        self.assertEqual(empfehlen("")[0], "sonnet")

    def test_nur_bei_offenem_eingabefeld(self):
        from vdterm.fenster import eingabe_offen
        self.assertTrue(eingabe_offen(["Ausgabe", "──────────", "❯ halber Satz", "──────────"]))
        self.assertFalse(eingabe_offen(["Do you want to proceed?", "❯ 1. Yes", "  2. No"]))
        self.assertFalse(eingabe_offen(["──────────", "❯ 1. Ja", "  2. Nein"]))


class Teilen(unittest.TestCase):
    def test_monitor_behaelt_seine_breite(self):
        from vdterm.fenster import Hauptfenster
        w = Hauptfenster()
        w.resize(1600, 900)
        w.show()
        warten(0.5)
        s = w.aktuelle_seite()
        shell, monitor = s.kacheln()
        vorher = monitor.width()
        s.aktiv_setzen(monitor)                        # auch dann wird das Terminal geteilt
        w.teilen_aktive(Qt.Orientation.Horizontal)
        warten(0.5)
        a, b, m = s.kacheln()
        self.assertIs(m, monitor)
        self.assertAlmostEqual(m.width(), vorher, delta=8)
        self.assertAlmostEqual(a.width(), b.width(), delta=8)
        for t in s.terminals():
            t.beenden()
        w.beenden_bestaetigt = True
        w.close()


if __name__ == "__main__":
    unittest.main()


class Start(unittest.TestCase):
    def test_unbekannte_optionen_brechen_nicht_ab_und_version_geht(self):
        import subprocess
        import sys
        r = subprocess.run([sys.executable, "-m", "vdterm", "--version"], capture_output=True, text=True, cwd=str(Path(__file__).resolve().parent.parent))
        self.assertEqual(r.returncode, 0)
        self.assertRegex(r.stdout.strip(), r"^\d+\.\d+\.\d+$")


class Verlauf(unittest.TestCase):
    def _terminal_mit_text(self, zeilen=200):
        t = Terminal(["/bin/sh", "-c", f"i=0; while [ $i -lt {zeilen} ]; do echo zeile$i; i=$((i+1)); done; sleep 30"])
        t.resize(700, 400)
        t.show()
        letzte = "zeile%d" % (zeilen - 1)
        warten(5, bis=lambda: letzte in " ".join(self._sichtbar(t)))
        warten(0.3)
        return t

    def _sichtbar(self, t):
        return ["".join(c.data for _, c in sorted(t.screen.buffer[y].items())).strip() for y in range(t.screen.lines)]

    def _ende(self, t):
        t.close()
        t.deleteLater()

    def test_leiste_nur_mit_verlauf_und_blaettert_zeilenweise(self):
        leer = Terminal(["/bin/sh", "-c", "echo hallo; sleep 30"])
        leer.resize(700, 400)
        leer.show()
        warten(0.8)
        self.assertFalse(leer.leiste.isVisible())                  # kein Verlauf, keine Leiste
        self._ende(leer)
        t = self._terminal_mit_text()
        try:
            self.assertTrue(t.leiste.isVisible())
            self.assertEqual(t.leiste.value(), t.leiste.maximum() - len(t.screen.history.bottom))
            unten = self._sichtbar(t)
            t.blaettern(3)
            self.assertEqual(self._sichtbar(t)[3:], unten[:-3])    # genau drei Zeilen
            self.assertEqual(len(t.screen.history.bottom), 3)
            t.blaettern(-3)
            self.assertEqual(self._sichtbar(t), unten)
        finally:
            self._ende(t)

    def test_leiste_ziehen_ganz_nach_oben_und_zum_ende(self):
        t = self._terminal_mit_text()
        try:
            t.leiste.setValue(0)
            self.assertIn("zeile0", self._sichtbar(t))
            t.zum_ende()
            self.assertEqual(t.leiste.value(), t.leiste.maximum())
            self.assertIn("zeile199", " ".join(self._sichtbar(t)))
        finally:
            self._ende(t)

    def test_mausrad_drei_zeilen_je_rastung(self):
        from PyQt6.QtCore import QPoint, QPointF
        from PyQt6.QtGui import QWheelEvent
        t = self._terminal_mit_text()
        try:
            unten = self._sichtbar(t)
            e = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            t.wheelEvent(e)
            self.assertEqual(self._sichtbar(t)[3:], unten[:-3])
        finally:
            self._ende(t)


class Groesse(unittest.TestCase):
    def schirm(self, text: str, zeilen=10):
        import pyte

        from vdterm.emulator import Bildschirm
        s = Bildschirm(40, zeilen)
        pyte.Stream(s).feed(text)
        return s

    @staticmethod
    def bild(s):
        return [z.rstrip() for z in s.display]

    def test_kurz_kleiner_laesst_den_zweizeiligen_prompt_stehen(self):
        s = self.schirm("\r\n╭─ prompt\r\n╰─❯ ")
        for _ in range(3):
            s.resize(3, 40)
            s.resize(10, 40)
        self.assertEqual(self.bild(s)[:3], ["", "╭─ prompt", "╰─❯"])
        self.assertEqual(s.cursor.y, 2)

    def test_volle_seite_wandert_in_den_verlauf_und_zurueck(self):
        s = self.schirm("\r\n".join(f"z{i}" for i in range(10)))
        s.resize(4, 40)
        self.assertEqual(self.bild(s), ["z6", "z7", "z8", "z9"])
        self.assertEqual(s.cursor.y, 3)
        s.resize(10, 40)
        self.assertEqual(self.bild(s), [f"z{i}" for i in range(10)])
        self.assertEqual(s.cursor.y, 9)

    def test_unter_dem_alternativbildschirm_bleibt_der_hauptschirm_heil(self):
        s = self.schirm("eins\r\nzwei\x1b[?1049h")
        s.resize(3, 40)
        s.resize(10, 40)
        import pyte
        pyte.Stream(s).feed("\x1b[?1049l")
        self.assertEqual(self.bild(s)[:2], ["eins", "zwei"])
        self.assertEqual(s.cursor.y, 1)


class ErweiterteTasten(unittest.TestCase):
    def test_frage_wird_beantwortet_und_einschalten_gemerkt(self):
        from vdterm.emulator import TastenProtokoll
        p = TastenProtokoll()
        sicht, antwort = p.filtern(b"a\x1b[?u\x1b[cb")
        self.assertEqual((sicht, antwort), (b"ab", b"\x1b[?0u\x1b[?62;22c"))
        self.assertEqual(p.filtern(b"\x1b[>5u\x1b[>4;2mc"), (b"c", b""))
        self.assertTrue(p.an)
        p.filtern(b"\x1b[<u")
        self.assertFalse(p.an)

    def test_ueber_zwei_lesevorgaenge_verteilt(self):
        from vdterm.emulator import TastenProtokoll
        p = TastenProtokoll()
        self.assertEqual(p.filtern(b"x\x1b[>")[0], b"x")
        self.assertEqual(p.filtern(b"5uy")[0], b"y")
        self.assertTrue(p.an)
        self.assertEqual(p.filtern(b"\x1b[38;2;1;2;3mz")[0], b"\x1b[38;2;1;2;3mz")

    def test_strg_und_umschalt_enter(self):
        from PyQt6.QtCore import Qt

        from vdterm.emulator import enter_mit_zusatz
        m = Qt.KeyboardModifier
        self.assertEqual(enter_mit_zusatz(Qt.Key.Key_Return, m.ControlModifier), b"\x1b[13;5u")
        self.assertEqual(enter_mit_zusatz(Qt.Key.Key_Return, m.ShiftModifier), b"\x1b[13;2u")
        self.assertIsNone(enter_mit_zusatz(Qt.Key.Key_Return, m.NoModifier))


class Alternativbildschirm(unittest.TestCase):
    def _sichtbar(self, t):
        return " | ".join("".join(c.data for _, c in sorted(t.screen.buffer[y].items())).strip() for y in range(t.screen.lines))

    def _rad(self, t, delta):
        from PyQt6.QtCore import QPoint, QPointF
        from PyQt6.QtGui import QWheelEvent
        t.wheelEvent(QWheelEvent(QPointF(60, 40), QPointF(60, 40), QPoint(0, 0), QPoint(0, delta), Qt.MouseButton.NoButton,
                                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))

    def test_alternativbildschirm_stellt_den_alten_inhalt_wieder_her(self):
        t = Terminal(["/bin/sh", "-c", r"printf 'haupttext\n'; sleep 0.6; printf '\033[?1049hALTTEXT'; sleep 0.8; printf '\033[?1049l'; sleep 30"])
        t.resize(500, 300)
        t.show()
        warten(3, bis=lambda: "ALTTEXT" in self._sichtbar(t))
        self.assertTrue(t.screen.alt)
        self.assertNotIn("haupttext", self._sichtbar(t))
        warten(3, bis=lambda: not t.screen.alt)
        self.assertIn("haupttext", self._sichtbar(t))
        self.assertNotIn("ALTTEXT", self._sichtbar(t))
        t.close()
        t.deleteLater()

    def test_mausrad_geht_als_maus_meldung_an_das_programm(self):
        skript = ("import os,sys,termios,tty;"
                  "sys.stdout.write('\\x1b[?1049h\\x1b[?1000h\\x1b[?1006h');sys.stdout.flush();"
                  "tty.setraw(0);d=os.read(0,32);sys.stdout.write('GOT'+repr(d));sys.stdout.flush();"
                  "import time;time.sleep(30)")
        t = Terminal(["python3", "-c", skript])
        t.resize(700, 300)
        t.show()
        warten(3, bis=lambda: t.screen.maus and t.screen.maus_sgr)
        self.assertEqual(t.screen.maus, {1000})
        self.assertTrue(t.screen.maus_sgr)
        self._rad(t, 120)
        warten(3, bis=lambda: "GOT" in self._sichtbar(t))
        self.assertIn("[<64;", self._sichtbar(t).replace("\\x1b", ""))
        self.assertFalse(t.leiste.isVisible())
        t.close()
        t.deleteLater()

    def test_alternativbildschirm_ohne_maus_macht_aus_dem_rad_pfeiltasten(self):
        skript = ("import os,sys,tty;"
                  "sys.stdout.write('\\x1b[?1049h');sys.stdout.flush();"
                  "tty.setraw(0);d=os.read(0,32);sys.stdout.write('GOT'+repr(d));sys.stdout.flush();"
                  "import time;time.sleep(30)")
        t = Terminal(["python3", "-c", skript])
        t.resize(700, 300)
        t.show()
        warten(3, bis=lambda: t.screen.alt)
        self._rad(t, -120)
        warten(3, bis=lambda: "GOT" in self._sichtbar(t))
        self.assertIn("[B[B[B", self._sichtbar(t).replace("\\x1b", ""))
        t.close()
        t.deleteLater()
