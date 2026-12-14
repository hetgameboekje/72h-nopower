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
from dashboard import Dashboard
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
