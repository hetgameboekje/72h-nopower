"""Drie unit tests: LoRa-pakket (handtekening), groepssleutel en API.

Draaien vanuit dashboard-python:  python -m unittest -v
"""
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import app
import packets
import views
from dashboard import Dashboard, DashboardError
from palen import Registry
from meshcore_channel import group_key


def make_dashboard(folder):
    config = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
    config["mode"] = "meshtastic"      # geen radio nodig
    config["nodes"] = [{"id": "P01", "number": 1, "name": "Testpaal", "area": "Test", "x": 0, "y": 0}]
    return Dashboard(config, str(Path(folder) / "journal.jsonl"))


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.dashboard = make_dashboard(self.folder.name)

    def tearDown(self):
        self.dashboard.journal.close()
        self.folder.cleanup()

    def test_lora_pakket_met_handtekening(self):
        d = self.dashboard
        packet = packets.encode_inbound(d.key, d.nodes["P01"], 1, 1_700_000_000,
                                        packets.HEARTBEAT, 80, 3900, 5, 0)
        changed = bytearray(packet)
        changed[-9] ^= 0x01            # een bit in de inhoud aanpassen

        self.assertEqual(d.receive(bytes(changed), "LoRa"), "rejected")
        self.assertEqual(d.receive(packet, "LoRa"), "ok")
        self.assertEqual(d.receive(packet, "LoRa"), "duplicate")
        self.assertEqual(d.status["P01"]["battery"], 80)

    def test_coordinaten_en_paalinfo(self):
        d = self.dashboard
        d.registry = Registry(Path(self.folder.name) / "palen.json")
        d.hear("P05", "HEARTBEAT accu=70 drukte=1000")
        before = next(n for n in views.overview(d)["nodes"] if n["id"] == "P05")
        self.assertEqual(before["posSource"], "geschat")
        self.assertEqual(d.status["P05"]["samples"][-1]["crowd"], 1000)      # drukte alone is a data point

        d.registry.save({"mac": "aa-bb-cc-dd-ee-ff", "name": "P05", "location": "Woensel, Eindhoven",
                         "lat": "51.50", "lon": "5.50"})
        planned = next(n for n in views.overview(d)["nodes"] if n["id"] == "P05")
        self.assertEqual((planned["posSource"], planned["info"]["mac"]), ("gepland", "AA:BB:CC:DD:EE:FF"))

        d.hear("P05", "HEARTBEAT lat=51.4816 lon=5.4697")                    # the paal's own position wins
        real = next(n for n in views.overview(d)["nodes"] if n["id"] == "P05")
        self.assertEqual((real["posSource"], real["lat"]), ("heartbeat", 51.4816))
        self.assertEqual((real["x"], real["y"]), views.project(51.4816, 5.4697))
        d.hear("P05", "Heartbeat lat=51,4680806 lon=5,4729312")             # Dutch keyboard: decimal comma
        self.assertEqual((d.status["P05"]["lat"], d.status["P05"]["lon"]), (51.4680806, 5.4729312))
        moved = next(n for n in views.overview(d)["nodes"] if n["id"] == "P05")
        self.assertTrue(3500 < moved["plannedOffsetM"] < 4500)              # planned 51.50 / 5.50: about 4 km away
        self.assertAlmostEqual(views.haversine_m(51.4416, 5.4697, 51.509, 5.392), 9239, delta=50)
        d.hear("P05", "HEARTBEAT lat=51.4816 lon=5.4697")
        d.hear("P05", "HEARTBEAT lat=99 lon=5")                              # impossible: ignored
        self.assertEqual(d.status["P05"]["lat"], 51.4816)

        with self.assertRaises(DashboardError):                              # a name belongs to one MAC only
            d.registry.save({"mac": "11:22:33:44:55:66", "name": "P05"})
        self.assertEqual(Registry(Path(self.folder.name) / "palen.json").by_name("P05")["location"], "Woensel, Eindhoven")

    def test_paal_handmatig_verplaatsen(self):
        d = self.dashboard
        pos = lambda: next(n for n in views.overview(d)["nodes"] if n["id"] == "P05")
        d.hear("P05", "HEARTBEAT lat=51.4816 lon=5.4697")
        d.move_node("P05", 51.45, 5.50, "Coördinator")
        self.assertEqual((pos()["posSource"], pos()["lat"], pos()["lon"]), ("handmatig", 51.45, 5.50))

        d.journal.close()                                                  # a restart replays the journal
        again = make_dashboard(self.folder.name)
        self.assertEqual(again.status["P05"]["manual"], (51.45, 5.50))
        again.journal.close()
        self.dashboard = d.__class__(d.config, d.journal_path)

        d = self.dashboard
        d.hear("P05", "HEARTBEAT accu=70")                                 # no position: the correction stays
        self.assertEqual(pos()["posSource"], "handmatig")
        d.hear("P05", "HEARTBEAT lat=51.46 lon=5.47")                      # the paal speaks again: it wins
        self.assertEqual((pos()["posSource"], pos()["lat"]), ("heartbeat", 51.46))
        d.move_node("P05", 51.45, 5.50, "Coördinator")
        d.move_node("P05", None, None, "Coördinator")                      # reset
        self.assertEqual(pos()["posSource"], "heartbeat")
        with self.assertRaises(DashboardError):
            d.move_node("bestaat-niet", 51.4, 5.4, "Coördinator")

    def test_coordinatiepunt_verplaatsen(self):
        d = self.dashboard
        cp = lambda: views.overview(d)["coordinationPoint"]
        self.assertFalse(cp()["custom"])
        d.move_coordination(51.47, 5.48, "Coördinator")
        self.assertEqual(((cp()["x"], cp()["y"]), cp()["custom"]), (views.project(51.47, 5.48), True))
        d.journal.close()                                                  # survives a restart
        again = make_dashboard(self.folder.name)
        self.assertEqual(again.coordination, (51.47, 5.48))
        again.journal.close()
        self.dashboard = d.__class__(d.config, d.journal_path)
        self.dashboard.move_coordination(None, None, "Coördinator")
        self.assertFalse(views.overview(self.dashboard)["coordinationPoint"]["custom"])

    def test_kaartprojectie(self):
        from geo import project, unproject
        for lat, lon in ((51.4416, 5.4697), (51.4680806, 5.4729312)):
            back = unproject(*project(lat, lon))
            self.assertAlmostEqual(back[0], lat, delta=0.001)              # project rounds to 0.1% of the map
            self.assertAlmostEqual(back[1], lon, delta=0.001)

    def test_groepssleutel(self):
        key = group_key("geheim-wachtwoord", "72h")

        self.assertEqual(len(key), 16)
        self.assertEqual(key, group_key("geheim-wachtwoord", "72h"))
        self.assertNotEqual(key, group_key("geheim-wachtwoord", "ander-kanaal"))
        self.assertEqual(group_key("00112233445566778899aabbccddeeff", "72h"),
                         bytes.fromhex("00112233445566778899aabbccddeeff"))

    def test_api(self):
        app.dashboard = self.dashboard
        server = app.Server(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urlopen(url + "/api/version", timeout=5) as reply:
                self.assertEqual(reply.status, 200)
                self.assertIn("version", json.load(reply))

            request = Request(url + "/api/messages", data=b"{}", headers={"Content-Type": "text/plain"})
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
