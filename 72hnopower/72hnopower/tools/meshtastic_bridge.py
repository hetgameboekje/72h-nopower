"""Meshtastic-brug voor het Digital Lighthouse-dashboard.

Leest de Meshtastic LoRa-module via USB en zet ontvangen pakketten door naar
het dashboard (POST /api/ingest/lora). Haalt berichten voor de palen op uit
GET /api/lora/outbox en verstuurt ze als broadcast over het mesh.

Gebruik:
    pip install meshtastic requests
    python meshtastic_bridge.py --port COM5 --url http://localhost:5036

Zet in appsettings.json  "Lora": { "Mode": "Meshtastic" }  om de simulator uit
te zetten. Het dashboard controleert zelf de handtekening van elk pakket; deze
brug geeft alleen bytes door.
"""
import argparse
import base64
import time

import requests
from pubsub import pub
import meshtastic.serial_interface
from meshtastic import portnums_pb2

PORT = portnums_pb2.PortNum.PRIVATE_APP  # 256: eigen binair protocol v1


def main():
    ap = argparse.ArgumentParser(description="Meshtastic USB -> dashboard")
    ap.add_argument("--port", help="seriële poort, bijv. COM5 of /dev/ttyUSB0 (leeg = automatisch)")
    ap.add_argument("--url", default="http://localhost:5036", help="adres van het dashboard")
    ap.add_argument("--poll", type=float, default=2.0, help="seconden tussen outbox-checks")
    args = ap.parse_args()
    base = args.url.rstrip("/")

    def on_receive(packet, interface):
        decoded = packet.get("decoded", {})
        if decoded.get("portnum") not in ("PRIVATE_APP", PORT):
            return
        body = {
            "packet": base64.b64encode(decoded["payload"]).decode(),
            "rssi": packet.get("rxRssi"),
            "snr": packet.get("rxSnr"),
            "hopStart": packet.get("hopStart"),
            "hopLimit": packet.get("hopLimit"),
            "relay": str(packet["relayNode"]) if packet.get("relayNode") else None,
        }
        try:
            r = requests.post(f"{base}/api/ingest/lora", json=body, timeout=5)
            print(f"in  {len(decoded['payload'])} B -> {r.status_code} {r.text[:80]}")
        except requests.RequestException as e:
            print(f"dashboard niet bereikbaar: {e}")

    pub.subscribe(on_receive, "meshtastic.receive")
    iface = meshtastic.serial_interface.SerialInterface(devPath=args.port)
    print(f"Verbonden met module, stuur door naar {base}. Stoppen met Ctrl+C.")

    try:
        while True:
            try:
                r = requests.get(f"{base}/api/lora/outbox", timeout=5)
                for item in r.json() if r.ok else []:
                    data = base64.b64decode(item["base64"])
                    iface.sendData(data, portNum=PORT, wantAck=False)
                    print(f"uit bericht #{item.get('messageId')} ({len(data)} B) verstuurd")
            except requests.RequestException as e:
                print(f"outbox ophalen mislukt: {e}")
            time.sleep(args.poll)
    except KeyboardInterrupt:
        pass
    finally:
        iface.close()


if __name__ == "__main__":
    main()
