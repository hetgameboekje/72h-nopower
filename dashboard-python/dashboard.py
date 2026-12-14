"""All data and every action that changes it.

Everything lives in memory. Each change is also appended to a journal file,
which is replayed at startup so nothing is lost after a power cut.
"""
import base64
import json
import math
import os
import re
import threading
import time
import zlib

import packets

# kind number -> (name, title, short name)
ALERT_KINDS = {
    1: ("MedischeHulp", "Medische hulp", "medisch"),
    2: ("Drinkwater", "Drinkwater nodig", "drinkwater"),
    3: ("Vervoer", "Vervoer naar noodsteunpunt", "vervoer"),
    4: ("Voedsel", "Voedsel nodig", "voedsel"),
    9: ("Overig", "Hulpvraag", "overig"),
}


def safe_name(name):
    """A module chooses its own name; drop characters that could break the page or a link."""
    return re.sub(r'[<>"\'&#?/\\%\x00-\x1f]', "_", name).strip()[:40] or "onbekend"


class DashboardError(Exception):
    """A user mistake; the text is shown in the browser."""


class Dashboard:
    def __init__(self, config, journal_path):
        self.config = config
        self.key = config["demo_master_key"]
        self.nodes = {n["id"]: n for n in config["nodes"]}
        self.numbers = {n["number"]: n for n in config["nodes"]}
        self.templates = {t["id"]: t for t in config["templates"]}
        self.status = {node_id: self._empty_status() for node_id in self.nodes}
        self.alerts, self.messages, self.audit = [], [], []
        self.received = []                # MeshCore: every message heard
        self.outage_started_at = None
        self.last_packet_at = None
        self.version = 0                  # goes up on every change; the browser polls it
        self.channel = None               # simulator or Meshtastic outbox
        self.registry = None              # extra info per paal, by MAC address (palen.py)
        self.coordination = None          # (lat, lon) of the coordination point when moved by hand
        self.lock = threading.RLock()     # web requests and the simulator run in parallel
        self.journal_path = journal_path
        self.journal = None               # stays None while replaying
        self._replay()

    @staticmethod
    def _empty_status():
        return {"battery": None, "millivolt": None, "crowd": 0, "last_shown": 0,
                "last_seen": None, "source": None, "link": None, "lat": None, "lon": None, "manual": None,
                "sequences": set(), "samples": []}

    # ---------- journal ----------

    def _replay(self):
        text = ""
        if os.path.exists(self.journal_path):
            with open(self.journal_path, encoding="utf-8", errors="replace") as file:
                text = file.read()
        for line in text.splitlines():
            try:
                kind, data = json.loads(line)
            except ValueError:
                continue                  # half-written last line after a power cut
            if kind == "packet":
                self.receive(base64.b64decode(data["packet"]), data["source"], data["link"])
            elif kind == "message":
                self.messages.append({**data, "acks": {}})
            elif kind == "alert":
                self._apply_action(*data)
            elif kind == "heard":
                self._apply_heard(*data)
            elif kind == "moved":
                self._apply_move(*data)
            elif kind == "coordination":
                self.coordination = None if data[0] is None else tuple(data)
            elif kind == "failed" and self.message(data):
                self.message(data)["failed"] = True
            elif kind == "audit":
                self.audit.append(data)

        os.makedirs(os.path.dirname(self.journal_path) or ".", exist_ok=True)
        self.journal = open(self.journal_path, "a", encoding="utf-8")
        if text and not text.endswith("\n"):
            self.journal.write("\n")

    def _save(self, kind, data):
        if self.journal:
            self.journal.write(json.dumps([kind, data]) + "\n")
            self.journal.flush()
            os.fsync(self.journal.fileno())

    def log(self, actor, action, details):
        if self.journal:                  # not while replaying: those lines are already saved
            entry = {"at": time.time(), "actor": actor, "action": action, "details": details}
            self.audit.append(entry)
            self._save("audit", entry)

    # ---------- MeshCore: receiving ----------

    @property
    def meshcore(self):
        return self.config["mode"] == "meshcore"

    def hear(self, name, text, snr=None, hops=None):
        """A message from the group. The sender is (re)registered as a node under its own name."""
        with self.lock:
            record = [time.time(), name, text, snr, hops]
            self.last_packet_at = record[0]
            self._save("heard", record)
            self._apply_heard(*record)
            self.log(name, "ontvangen", text)
            self.version += 1

    def _apply_heard(self, at, name, text, snr, hops):
        node_id = safe_name(name)
        keep = self.config["register_hours"] * 3600
        old = self.status.get(node_id)
        if node_id not in self.nodes or at - old["last_seen"] > keep:
            spot = zlib.crc32(node_id.encode())          # the real position is unknown
            angle, radius = math.radians(spot % 360), 14 + (spot >> 9) % 20
            self.nodes[node_id] = {"id": node_id, "number": 0, "name": "", "area": "MeshCore",
                                   "x": round(46 + radius * math.cos(angle)),
                                   "y": round(49 + radius * math.sin(angle))}
            self.status[node_id] = self._empty_status()
        status = self.status[node_id]
        link = {"rssi": None, "snr": snr, "hops": hops, "route": [node_id, "Gateway"]}
        status.update(last_seen=at, source="MeshCore", link=link)
        self.received.append({"at": at, "nodeId": node_id, "text": text})
        del self.received[:-500]

        if text.upper().startswith("HEARTBEAT"):         # "HEARTBEAT accu=80 drukte=5 lat=51.4816 lon=5.4697"
            battery, crowd = (re.search(field + r"=(\d{1,5})", text.lower()) for field in ("accu", "drukte"))
            # a Dutch phone keyboard types 51,4680806: accept a comma as the decimal sign
            lat, lon = (re.search(rf"\b{field}=(-?\d{{1,3}}(?:[.,]\d+)?)", text.lower())
                        for field in ("lat", "(?:lon|lng)"))
            if lat and lon:
                lat, lon = float(lat[1].replace(",", ".")), float(lon[1].replace(",", "."))
                if abs(lat) <= 90 and abs(lon) <= 180:
                    status["lat"], status["lon"] = lat, lon
                    status["manual"] = None                  # the paal speaks for itself again
            if crowd:
                status["crowd"] = int(crowd[1])
            if battery:
                status["battery"] = min(100, int(battery[1]))
            if battery or crowd:                         # either figure alone is still a data point
                status["samples"].append({"at": at, "battery": status["battery"],
                                          "millivolt": None, "crowd": status["crowd"]})
                del status["samples"][:-500]
        else:                                            # anything else needs someone's attention
            self.alerts.append({
                "id": len(self.alerts) + 1, "nodeId": node_id, "kind": 9, "receivedAt": at,
                "source": "MeshCore", "link": link, "count": 1, "status": "Nieuw",
                "pickedUpBy": None, "text": text, "log": [(at, "Bericht ontvangen")],
            })

    def prune(self):
        """Drop modules that were not heard for register_hours (at least 72)."""
        if self.meshcore:
            oldest = time.time() - self.config["register_hours"] * 3600
            for node_id in [i for i, s in self.status.items() if s["last_seen"] < oldest]:
                del self.nodes[node_id], self.status[node_id]

    def mark_failed(self, message_id):
        self.message(message_id)["failed"] = True
        self._save("failed", message_id)

    # ---------- incoming packets ----------

    def receive(self, packet, source, link=None):
        """Check, de-duplicate, store and apply one packet.

        Returns "ok", "duplicate" or "rejected". Raises ValueError for a broken packet.
        """
        p = packets.parse_inbound(packet)
        with self.lock:
            if self.journal:
                self.last_packet_at = time.time()
            node = self.numbers.get(p["number"])
            layout = packets.PAYLOADS.get(p["type"])
            if node is None:
                return self._reject(p, source, "onbekende paal-ID")
            if layout is None:
                return self._reject(p, source, "onbekend berichttype")
            if packets.sign(self.key, node["id"], p["signed"]) != p["signature"]:
                return self._reject(p, source, "ongeldige handtekening")

            status = self.status[node["id"]]
            if p["sequence"] in status["sequences"]:
                return "duplicate"
            if len(p["payload"]) != layout.size:
                return self._reject(p, source, "verkeerde payloadlengte")

            self._save("packet", {"packet": base64.b64encode(packet).decode(),
                                  "source": source, "link": link})
            status["sequences"].add(p["sequence"])
            sent_at = p["sent_at"]
            self.outage_started_at = min(self.outage_started_at or sent_at, sent_at)
            newest = status["last_seen"] is None or sent_at >= status["last_seen"]
            if newest:
                status.update(last_seen=sent_at, source=source, link=link or status["link"])

            values = layout.unpack(p["payload"])
            if p["type"] == packets.HEARTBEAT:
                self._heartbeat(status, sent_at, newest, *values)
            elif p["type"] == packets.ALERT:
                self._alert(node["id"], sent_at, source, link, *values)
            else:
                self._ack(node["id"], status, sent_at, *values)
            self.version += 1
            return "ok"

    def _reject(self, p, source, reason):
        node = self.numbers.get(p["number"])
        name = node["id"] if node else f"#{p['number']}"
        self.log("systeem", "beveiliging",
                 f"Pakket geweigerd ({reason}) · paal {name} · volgnr {p['sequence']} · bron {source}")
        return "rejected"

    def _heartbeat(self, status, sent_at, newest, battery, millivolt, crowd, last_shown):
        status["samples"].append({"at": sent_at, "battery": battery, "millivolt": millivolt, "crowd": crowd})
        status["samples"].sort(key=lambda s: s["at"])
        del status["samples"][:-500]
        if newest:
            status.update(battery=battery, millivolt=millivolt, crowd=crowd,
                          last_shown=max(status["last_shown"], last_shown))

    def _alert(self, node_id, sent_at, source, link, kind, count):
        kind = kind if kind in ALERT_KINDS else 9
        for alert in self.alerts:
            if alert["nodeId"] == node_id and alert["kind"] == kind and alert["status"] != "Afgehandeld":
                if count > alert["count"]:        # same request pressed again
                    alert["count"] = count
                    alert["log"].append((sent_at, f"Teller verhoogd naar {count}"))
                return
        via = " via " + " → ".join(link["route"]) if link and link.get("route") else ""
        self.alerts.append({
            "id": len(self.alerts) + 1, "nodeId": node_id, "kind": kind, "receivedAt": sent_at,
            "source": source, "link": link, "count": count, "status": "Nieuw",
            "pickedUpBy": None, "log": [(sent_at, "Melding ontvangen" + via)],
        })

    def _ack(self, node_id, status, sent_at, message_id, shown):
        message = self.message(message_id)
        if message:
            message["acks"].setdefault(node_id, sent_at)
        if shown:
            status["last_shown"] = max(status["last_shown"], message_id)

    def message(self, message_id):
        return next((m for m in self.messages if m["id"] == message_id), None)

    # ---------- actions from the browser ----------

    def send_message(self, command, actor, role):
        template = self.templates.get(command.get("templateId"))
        if not template:
            raise DashboardError("Onbekend sjabloon")
        text = None
        if template["freeText"]:
            if role != "Coordinator":
                raise DashboardError("Een vrij bericht mag alleen de rol coördinator versturen.")
            text = (command.get("freeText") or "").strip()
            if not text:
                raise DashboardError("Vrij bericht is leeg.")
            if len(text.encode()) > 180:
                raise DashboardError("Vrij bericht is langer dan 180 bytes.")

        mode = command.get("mode")
        areas, wanted = command.get("areas") or [], command.get("nodeIds") or []
        self.prune()
        broadcast = self.meshcore and mode == "alle"     # reaches everyone, also unknown modules
        if mode == "alle":
            targets, label = list(self.nodes), "Hele groep" if self.meshcore else "Alle palen"
        elif mode == "gebied":
            targets = [i for i, n in self.nodes.items() if n["area"] in areas]
            label = ", ".join(areas)
        elif mode == "paal":
            targets = [i for i in self.nodes if i in wanted]
            label = ", ".join(wanted)
        else:
            raise DashboardError("Onbekende ontvangerskeuze")
        if not targets and not broadcast:
            raise DashboardError("Kies minstens één paal of gebied.")

        with self.lock:
            message = {"id": len(self.messages) + 1, "templateId": template["id"], "freeText": text,
                       "targets": targets, "targetLabel": label, "sentAt": time.time(), "sentBy": actor}
            self._save("message", message)
            message["acks"] = {}
            self.messages.append(message)
            self.log(actor, "bericht verstuurd",
                     f"#{message['id']:04} {template['label']} → {label} ({len(targets)} palen) via {self.channel.name}")
            self.channel.send(message)
            self.version += 1
        return {"id": message["id"], "targets": len(targets)}

    def move_node(self, node_id, lat, lon, actor):
        """Put a paal somewhere else on the map by hand (lat/lon None = back to what it reports).
        Stays until the paal sends a heartbeat with lat/lon."""
        with self.lock:
            if node_id not in self.nodes:
                raise DashboardError("Onbekende paal")
            self._save("moved", [node_id, lat, lon])
            self._apply_move(node_id, lat, lon)
            self.log(actor, "paal verplaatst", f"{node_id}: " + (f"{lat:.5f}, {lon:.5f}" if lat is not None else "terug naar gemeten plek"))
            self.version += 1

    def move_coordination(self, lat, lon, actor):
        """Put the coordination point somewhere else on the map (None = back to Eindhoven centre)."""
        with self.lock:
            self._save("coordination", [lat, lon])
            self.coordination = None if lat is None else (lat, lon)
            self.log(actor, "coördinatiepunt verplaatst", f"{lat:.5f}, {lon:.5f}" if lat is not None else "terug naar standaardplek")
            self.version += 1

    def _apply_move(self, node_id, lat, lon):
        if node_id in self.status:
            self.status[node_id]["manual"] = None if lat is None else (lat, lon)

    def alert_action(self, alert_id, action, actor):
        with self.lock:
            record = [alert_id, action, actor, time.time()]
            alert = self._apply_action(*record)
            self._save("alert", record)
            self.log(actor, "melding " + action,
                     f"Melding {alert_id} ({ALERT_KINDS[alert['kind']][0]}) bij {alert['nodeId']}")
            self.version += 1

    def _apply_action(self, alert_id, action, actor, at):
        alert = next((a for a in self.alerts if a["id"] == alert_id), None)
        if not alert:
            raise DashboardError("Melding niet gevonden")
        if action == "oppakken":
            if alert["status"] == "Afgehandeld":
                raise DashboardError("Melding is al afgehandeld")
            alert.update(status="Opgepakt", pickedUpBy=actor)
            line = f"Opgepakt door {actor}"
        elif action == "afhandelen":
            alert["status"] = "Afgehandeld"
            line = f"Afgehandeld door {actor}"
        elif action == "doorzetten":
            line = f"Doorgezet naar hulpdienst door {actor}"
        else:
            raise DashboardError("Onbekende actie")
        alert["log"].append((at, line))
        return alert


class MeshtasticOutbox:
    """Outgoing packets wait here until meshtastic_bridge.py picks them up."""
    name = "Meshtastic (USB-bridge)"

    def __init__(self, dashboard):
        self.dashboard = dashboard
        self.queue = []

    def send(self, message):
        d = self.dashboard
        everyone = len(message["targets"]) == len(d.nodes)
        numbers = [] if everyone else [d.nodes[i]["number"] for i in message["targets"]]
        packet = packets.encode_outbound(d.key, message, numbers)
        self.queue.append({"messageId": message["id"], "base64": base64.b64encode(packet).decode()})

    def drain(self):
        with self.dashboard.lock:
            items, self.queue = self.queue, []
        return items
