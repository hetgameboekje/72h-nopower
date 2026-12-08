"""Back up the module exactly as it is now, and flash that back. Uses esptool (ESP32 only).

A backup is the whole flash: firmware AND settings, channel keys and the private key.
Keep it private (the firmware/ folder is ignored by git) and only put it back on the same module.
"""
import hashlib
import json
import re
import subprocess
import sys
import threading
import time

from dashboard import DashboardError


class Firmware:
    def __init__(self, folder, radio, load_settings, log):
        self.folder = folder
        self.radio = radio
        self.load_settings = load_settings
        self.log = log
        self.busy = False
        self.status = "klaar"
        self.lock = threading.Lock()

    def backups(self):
        found = []
        for info in sorted(self.folder.glob("*.json"), reverse=True):
            meta = json.loads(info.read_text(encoding="utf-8"))
            if (self.folder / meta["file"]).exists():
                found.append(meta)
        return found

    def state(self):
        return {"busy": self.busy, "status": self.status, "backups": self.backups()}

    def start_backup(self, actor):
        device = self.radio.ask("send_device_query")       # who is on the port, before we let go of it
        self._start(self._backup, actor, device)

    def start_restore(self, actor, name, confirm):
        if confirm != "FLASH":
            raise DashboardError("Typ FLASH om te bevestigen")
        meta = next((b for b in self.backups() if b["file"] == name), None)   # only our own files
        if not meta:
            raise DashboardError("Onbekende back-up")
        data = (self.folder / meta["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != meta["sha256"]:
            raise DashboardError("Dit back-upbestand is beschadigd")
        self._start(self._restore, actor, meta)

    def _start(self, job, actor, argument):
        with self.lock:
            if self.busy:
                raise DashboardError("Er loopt al een firmwaretaak")
            self.busy = True
        threading.Thread(target=self._run, args=(job, actor, argument), daemon=False).start()

    def _run(self, job, actor, argument):
        port = self.load_settings()["MESHCORE_PORT"]
        try:
            self.radio.release("bezig met firmware")
            result = job(port, argument)
            self.log(actor, "firmware", result)
        except Exception as error:
            result = f"mislukt: {error}"
            self.log(actor, "firmware", result)
        self.status = result + " · opnieuw verbinden…"
        self.radio.busy = False
        for _ in range(4):                                  # the module needs a moment to restart
            time.sleep(3)
            try:
                self.radio.connect(self.load_settings())
                self.status = result
                break
            except DashboardError as error:
                self.status = f"{result} · opnieuw verbinden lukt niet: {error}"
        self.busy = False

    def _esptool(self, port, *args):
        """Run esptool and keep its last line as the progress shown in the browser."""
        command = [sys.executable, "-u", "-m", "esptool", "--port", port, "--baud", "921600", *args]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, encoding="utf-8", errors="replace")
        output, line = [], ""
        while char := process.stdout.read(1):
            if char not in "\r\n":
                line += char
            elif line.strip():
                output.append(line.strip())
                self.status = output[-1][-100:]
                line = ""
        if process.wait() != 0:
            raise RuntimeError(output[-1] if output else "esptool niet gevonden (pip install esptool)")
        return "\n".join(output)

    def _mac(self, port):
        found = re.search(r"MAC:\s*([0-9a-f:]{17})", self._esptool(port, "read-mac"))
        if not found:
            raise RuntimeError("kon de chip niet herkennen")
        return found[1]

    def _backup(self, port, device):
        self.folder.mkdir(exist_ok=True)
        mac = self._mac(port)
        stem = re.sub(r"[^A-Za-z0-9.-]+", "-", f"{time.strftime('%Y%m%d-%H%M%S')}_{device.get('model')}_{device.get('ver')}")
        path = self.folder / (stem + ".bin")
        self._esptool(port, "read-flash", "0", "ALL", str(path))
        data = path.read_bytes()
        meta = {"file": path.name, "mac": mac, "model": device.get("model"), "version": device.get("ver"),
                "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "made": int(time.time() * 1000)}
        path.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
        return f"back-up gemaakt: {path.name}"

    def _restore(self, port, meta):
        if self._mac(port) != meta["mac"]:
            raise RuntimeError("deze back-up is van een andere module (privésleutel zou gekopieerd worden)")
        self._esptool(port, "write-flash", "0", str(self.folder / meta["file"]))
        return f"teruggezet: {meta['file']}"
