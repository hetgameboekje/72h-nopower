"""Start the dashboard:  python app.py   ->  http://localhost:5036"""
import argparse
import base64
import csv
import faulthandler
import io
import json
import logging
import sys
import threading
import time
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import settings
import views
from firmware import Firmware
from palen import Registry
from dashboard import Dashboard, DashboardError, MeshtasticOutbox

HERE = Path(__file__).parent
FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/app.css": ("app.css", "text/css"), "/module.js": ("module.js", "text/javascript")}
dashboard = None   # set in main()
outbox = None
env_file = None
firmware = None


class Server(ThreadingHTTPServer):
    allow_reuse_address = False   # on Windows True lets a second dashboard share the port unnoticed

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a closed browser tab is no error
            logging.exception("verzoek mislukt")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass                                    # the browser polls every 2 s: keep the console quiet

    def reply(self, status, body=b"", content_type="application/json", filename=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f"attachment; filename={filename}")
        self.end_headers()
        self.wfile.write(body)

    def trusted(self):
        """On localhost, refuse other host names, so a website cannot reach the radio through DNS tricks."""
        host, port = self.server.server_address[:2]
        if host != "127.0.0.1" or self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self.reply(403, {"error": "Gebruik http://localhost"})
        return False

    def module(self, action, form=None):
        """The Module page: read, change, firmware."""
        if not dashboard.meshcore:
            return self.reply(400, {"error": "Alleen in de meshcore-stand"})
        origin = self.headers.get("Origin")
        if self.client_address[0] != "127.0.0.1" or (origin and origin != "http://" + self.headers.get("Host", "")):
            return self.reply(403, {"error": "De module is alleen te beheren op de computer waar hij aan hangt"})
        try:
            self.reply(200, module_action(action, form, self.headers.get("X-Actor") or "operator"))
        except Exception as error:
            self.reply(400, {"error": str(error) or type(error).__name__})

    def do_GET(self):
        try:
            self.get()
        except ConnectionError:
            pass
        except Exception as error:               # answer, so the page can show what went wrong
            logging.exception("GET %s", self.path.split("?")[0])
            self.reply(500, {"error": f"{type(error).__name__}: {error}"})

    def get(self):
        if not self.trusted():
            return
        path = self.path.split("?")[0]
        if path == "/api/module":
            return self.module("read")
        if path == "/api/firmware":
            return self.module("firmware")
        if path in FILES:
            name, content_type = FILES[path]
            return self.reply(200, (HERE / "static" / name).read_bytes(), content_type)
        if path in ("/api/debug", "/api/debug/stats"):
            return self.debug(path)
        if path == "/api/settings":
            return self.reply(200, read_settings())
        if path == "/api/palen":
            return self.reply(200, dashboard.registry.all())
        with dashboard.lock:
            dashboard.prune()
            if path == "/api/version":
                return self.reply(200, {"version": dashboard.version})
            if path == "/api/overview":
                return self.reply(200, views.overview(dashboard))
            if path == "/api/messages":
                return self.reply(200, views.messages(dashboard))
            if path.startswith("/api/nodes/"):
                node_id = unquote(path.rsplit("/", 1)[1])
                if node_id not in dashboard.nodes:
                    node_id = node_id.upper()
                if node_id in dashboard.nodes:
                    return self.reply(200, views.node_detail(dashboard, node_id))
            if path == "/api/audit":
                newest = sorted(dashboard.audit, key=lambda e: e["at"], reverse=True)[:200]
                return self.reply(200, [{**e, "at": views.ms(e["at"])} for e in newest])
            if path == "/api/export/audit.csv":
                return self.reply(200, audit_csv(), "text/csv", "lighthouse-auditlog.csv")
            if path == "/api/lora/outbox":
                return self.reply(200, outbox.drain())
        self.reply(404, {"error": "Niet gevonden"})

    def debug(self, path):
        radio = dashboard.channel
        if not dashboard.meshcore:
            return self.reply(200, {"entries": []})
        if path == "/api/debug":
            after = self.path.partition("after=")[2]
            return self.reply(200, {"entries": radio.trace_since(int(after) if after.isdigit() else 0)})
        try:
            self.reply(200, radio.stats())
        except Exception as error:
            self.reply(400, {"error": str(error) or type(error).__name__})

    def do_POST(self):
        if not self.trusted():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5_000_000:
            return self.reply(413, {"error": "Bestand te groot"})
        body = self.rfile.read(length)
        # Demo login: name and role come from the selector at the top right.
        actor = self.headers.get("X-Actor") or "operator"
        role = self.headers.get("X-Role") or "Operator"
        parts = self.path.strip("/").split("/")
        try:
            if len(parts) == 3 and parts[1] in ("module", "firmware"):
                name = parts[2] if parts[1] == "module" else "firmware-" + parts[2]
                return self.module(name, self.json(body))
            if parts == ["api", "messages"]:
                return self.reply(200, dashboard.send_message(self.json(body), actor, role))
            if len(parts) == 4 and parts[:2] == ["api", "alerts"]:
                dashboard.alert_action(int(parts[2]), parts[3], actor)
                return self.reply(200, {})
            if len(parts) == 4 and parts[:2] == ["api", "nodes"] and parts[3] == "move":
                return self.reply(200, move_paal(unquote(parts[2]), self.json(body), actor))
            if parts == ["api", "coordination"]:
                return self.reply(200, move_coordination(self.json(body), actor))
            if parts == ["api", "palen"]:
                return self.reply(200, save_paal(self.json(body), actor))
            if parts == ["api", "palen", "delete"]:
                return self.reply(200, delete_paal(self.json(body), actor))
            if parts == ["api", "settings"]:
                return self.reply(200, save_settings(self.json(body), actor))
            if parts == ["api", "ingest", "lora"]:
                receive_lora(self.json(body))
                return self.reply(202)
            if parts == ["api", "ingest", "bundle"]:
                return self.reply(200, import_bundle(self.headers.get("Content-Type"), body))
            self.reply(404, {"error": "Niet gevonden"})
        except (DashboardError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.reply(400, {"error": str(error)})

    def json(self, body):
        # Requiring this header stops other websites from posting messages to the dashboard.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise DashboardError("Verwacht application/json")
        return json.loads(body)


def module_action(action, form, actor):
    import module                                   # needs meshcore, like the radio itself
    radio = dashboard.channel
    env = settings.load(env_file)

    def done(message):
        with dashboard.lock:
            dashboard.log(actor, "module", message)
        return {"message": message}

    if action == "firmware":
        return firmware.state()
    if action == "firmware-backup":
        firmware.start_backup(actor)
        return {"message": "gestart"}
    if action == "firmware-flash":
        firmware.start_flash(actor, form)
        return {"message": "gestart"}
    if action == "firmware-restore":
        firmware.start_restore(actor, form.get("file"), form.get("confirm"))
        return {"message": "gestart"}
    if firmware.busy:
        raise DashboardError("De module is bezig met firmware")
    if action == "reconnect":
        radio.connect(env)
        return done("verbonden met de module van het dashboard")
    if action == "read":
        return module.read(radio, env)
    if action == "save":
        changed = module.save(radio, env_file, form)
        return done("gewijzigd: " + ", ".join(changed)) if changed else {"message": "niets gewijzigd"}
    if action == "channel-add":
        return done(f"kanaal {module.add_channel(radio, form)} toegevoegd")
    if action == "channel-remove":
        return done(f"kanaal {module.remove_channel(radio, env, form)} verwijderd")
    if action == "channel-use":
        return done(f"dashboard gebruikt nu kanaal {module.use_channel(radio, env_file, form)}")
    if action == "channel-link":                    # holds the key: shown on request, never logged
        return {"message": module.invite_link(radio, env, form)}
    if action == "contact-remove":
        module.remove_contact(radio, form)
        return done("contact verwijderd")
    if action == "advert":
        radio.ask("send_advert", bool(form.get("flood")))
        return done("advertentie verzonden" + (" naar het netwerk" if form.get("flood") else ""))
    if action == "time":
        radio.ask("set_time", int(time.time()))
        return done("klok gelijkgezet")
    if action == "reboot":
        radio.ask("reboot")
        time.sleep(6)
        radio.connect(settings.load(env_file))
        return done("module herstart")
    raise DashboardError("Onbekende actie")


def save_paal(form, actor):
    """Extra information about one paal, saved under the MAC address of its module."""
    entry = dashboard.registry.save(form)
    with dashboard.lock:
        dashboard.log(actor, "paalinfo", f"{entry['name']} ({entry['mac']}): {entry['location'] or 'geen locatie'}")
        dashboard.version += 1
    return entry


def map_position(form):
    """x and y from a drag on the map (percent of the map) -> (lat, lon)."""
    from geo import unproject
    x, y = form.get("x"), form.get("y")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 100 for v in (x, y)):
        raise DashboardError("Positie op de kaart moet tussen 0 en 100 liggen")
    return unproject(x, y)


def move_coordination(form, actor):
    if form.get("reset"):
        dashboard.move_coordination(None, None, actor)
        return {}
    lat, lon = map_position(form)
    dashboard.move_coordination(lat, lon, actor)
    return {"lat": lat, "lon": lon}


def move_paal(node_id, form, actor):
    """A paal dragged on the map: x and y are percentages of the map. {"reset": true} undoes it."""
    if form.get("reset"):
        dashboard.move_node(node_id, None, None, actor)
        return {}
    lat, lon = map_position(form)
    dashboard.move_node(node_id, lat, lon, actor)
    return {"lat": lat, "lon": lon}


def delete_paal(form, actor):
    dashboard.registry.remove(form.get("mac"))
    with dashboard.lock:
        dashboard.log(actor, "paalinfo verwijderd", str(form.get("mac")))
        dashboard.version += 1
    return {}


def key_hint(password):
    """The last 4 characters of a 32-character key, to recognise it. Nothing of a typed password."""
    return password[-4:] if len(password) == 32 else ""


def read_settings():
    """For the settings page. The password itself is never sent back."""
    values = settings.load(env_file)
    try:
        from serial.tools import list_ports        # comes with pip install meshcore
        ports = [{"port": p.device, "name": p.description} for p in list_ports.comports()]
    except ImportError:
        ports = []
    meshcore = dashboard.config["mode"] == "meshcore"
    return {"port": values["MESHCORE_PORT"], "channel": values["MESHCORE_CHANNEL"],
            "username": values["MESHCORE_USERNAME"], "region": values["MESHCORE_REGION"],
            "hasPassword": bool(values["MESHCORE_PASSWORD"]),
            "keyHint": key_hint(values["MESHCORE_PASSWORD"]),
            "ports": ports, "mode": dashboard.config["mode"],
            "status": dashboard.channel.status if meshcore else None}


def save_settings(form, actor):
    values = settings.save(env_file, form)
    with dashboard.lock:
        dashboard.log(actor, "instellingen gewijzigd",
                      f"poort {values['MESHCORE_PORT']}, groep {values['MESHCORE_CHANNEL']}")
    if dashboard.config["mode"] != "meshcore":
        return {"status": "opgeslagen", "key": None}
    dashboard.channel.connect(values)
    key = None
    password = values["MESHCORE_PASSWORD"]
    if password:
        from meshcore_channel import group_key
        derived = group_key(password, values["MESHCORE_CHANNEL"]).hex()
        key = derived if derived != password.lower() else None   # only show a key made from a password
    return {"status": dashboard.channel.status, "key": key}


def receive_lora(data):
    """One packet from meshtastic_bridge.py."""
    packet = base64.b64decode(data["packet"])
    node = dashboard.numbers.get(packet[1]) if len(packet) > 1 else None
    route = [node["id"] if node else "?"]
    if data.get("relay"):
        route.append(str(data["relay"]))
    route.append("Gateway")
    start, limit = data.get("hopStart"), data.get("hopLimit")
    hops = None if start is None or limit is None else start - limit
    dashboard.receive(packet, "LoRa",
                      {"rssi": data.get("rssi"), "snr": data.get("snr"), "hops": hops, "route": route})


def import_bundle(content_type, body):
    """A file with one base64 packet per line, uploaded as form field "file"."""
    form = BytesParser(policy=policy.HTTP).parsebytes(
        b"Content-Type: " + (content_type or "").encode() + b"\r\n\r\n" + body)
    files = [p for p in form.iter_parts() if p.get_param("name", header="content-disposition") == "file"]
    if not files:
        raise DashboardError('Geen bestand in veld "file"')
    count = {"ok": 0, "duplicate": 0, "rejected": 0}
    for line in files[0].get_payload(decode=True).decode("utf-8-sig", "replace").split():
        try:
            count[dashboard.receive(base64.b64decode(line), "Bundle")] += 1
        except ValueError:
            count["rejected"] += 1
    return {"opgeslagen": count["ok"], "dubbel": count["duplicate"], "geweigerd": count["rejected"]}


def audit_csv():
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["tijd", "actor", "actie", "details"])
    for e in dashboard.audit:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e["at"]))
        # names and texts come from the radio: stop Excel from reading them as formulas
        writer.writerow([when] + ["'" + v if v.startswith(("=", "+", "-", "@")) else v
                                  for v in (e["actor"], e["action"], e["details"])])
    return out.getvalue().encode("utf-8-sig")


def start_log(folder):
    """data/dashboard.log keeps errors and crashes, also after the window is closed."""
    folder.mkdir(exist_ok=True)
    path = folder / "dashboard.log"
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(path, encoding="utf-8"), logging.StreamHandler()])
    faulthandler.enable(open(path, "a", encoding="utf-8"))       # crashes below Python
    threading.excepthook = lambda a: logging.error("fout in %s", a.thread and a.thread.name,
                                                   exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def main():
    global dashboard, outbox, env_file, firmware
    parser = argparse.ArgumentParser(description="Digital Lighthouse dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5036)
    parser.add_argument("--config", default=HERE / "config.json", type=Path)
    args = parser.parse_args()

    config = json.loads(args.config.read_text(encoding="utf-8"))
    journal = (args.config.parent / config["journal"]).with_name(config["mode"] + ".jsonl")
    try:   # claim the port first: fail before touching the journal or the radio
        server = Server((args.host, args.port), Handler)
    except OSError:
        raise SystemExit(f"Poort {args.port} is bezet. Draait het dashboard al? Sluit dat venster eerst.")
    start_log(journal.parent)
    logging.warning("dashboard gestart")
    dashboard = Dashboard(config, str(journal))
    dashboard.registry = Registry(journal.parent / "palen.json")
    outbox = MeshtasticOutbox(dashboard)
    env_file = args.config.parent / ".env"
    if config["mode"] == "meshcore":
        from meshcore_channel import MeshCoreChannel   # only this mode needs pip install
        dashboard.channel = MeshCoreChannel(dashboard)

        def log(*entry):
            with dashboard.lock:
                dashboard.log(*entry)
        firmware = Firmware(args.config.parent / "firmware", dashboard.channel,
                            lambda: settings.load(env_file), log, dashboard.registry)
        try:
            dashboard.channel.connect(settings.load(env_file))
        except DashboardError as error:      # start anyway, so it can be fixed in the browser
            print(f"Radio: {error}")
    else:
        dashboard.channel = outbox

    print(f"Dashboard ({config['mode']}) on http://localhost:{args.port}  -  Ctrl+C to stop", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logging.warning("gestopt met Ctrl+C")
    except BaseException:
        logging.exception("dashboard gestopt door een fout")
        raise


if __name__ == "__main__":
    main()
