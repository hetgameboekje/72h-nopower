"""Extra information per paal, kept per MAC address of its module: data/palen.json.

The MAC address is what stays the same when a module gets a new name, so it is the key.
A paal on the dashboard is linked to its entry by the name the module has in the group.
"""
import json
import os
import re
import threading
import time

from dashboard import DashboardError, safe_name


def clean_mac(text):
    digits = re.sub(r"[^0-9a-f]", "", str(text or "").lower())
    if len(digits) != 12:
        raise DashboardError("MAC-adres: 12 hexadecimale tekens, bijvoorbeeld AA:BB:CC:DD:EE:FF")
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2)).upper()


def text(value, label, limit):
    value = re.sub(r"[\x00-\x1f]+", " ", str(value or "")).strip()
    if len(value) > limit:
        raise DashboardError(f"{label}: maximaal {limit} tekens")
    return value


def coordinate(value, label, limit):
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        raise DashboardError(f"{label}: geen getal")
    if not -limit <= number <= limit:
        raise DashboardError(f"{label} moet tussen -{limit} en {limit} liggen")
    return round(number, 6)


def fields(form):
    """The part of a form that describes the place and the notes, checked."""
    lat, lon = coordinate(form.get("lat"), "Breedtegraad", 90), coordinate(form.get("lon"), "Lengtegraad", 180)
    if (lat is None) != (lon is None):
        raise DashboardError("Vul breedtegraad én lengtegraad in, of geen van beide")
    return {"location": text(form.get("location"), "Locatie", 80), "lat": lat, "lon": lon,
            "notes": text(form.get("notes"), "Notities", 500)}


class Registry:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.entries = {}
        try:
            self.entries = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass                                     # no file yet, or half written after a power cut

    def all(self):
        with self.lock:
            return sorted((dict(e) for e in self.entries.values()), key=lambda e: e["name"].lower())

    def by_name(self, name):
        with self.lock:
            return next((dict(e) for e in self.entries.values() if e["name"] == name), None)

    def next_name(self, prefix="P"):
        with self.lock:
            taken = {e["name"] for e in self.entries.values()}
        return next(f"{prefix}{n:02d}" for n in range(1, 1000) if f"{prefix}{n:02d}" not in taken)

    def save(self, form):
        """Add or change one entry. Returns it. Only the fields in the form change."""
        mac = clean_mac(form.get("mac"))
        with self.lock:
            old = self.entries.get(mac, {})
            entry = {"mac": mac, "name": old.get("name", ""), "location": "", "lat": None, "lon": None,
                     "notes": "", **old}
            if "name" in form:
                name = safe_name(str(form["name"]).strip()) if str(form["name"]).strip() else ""
                other = next((e for e in self.entries.values() if e["name"] == name and e["mac"] != mac), None)
                if name and other:
                    raise DashboardError(f"De naam {name} hoort al bij MAC-adres {other['mac']}")
                entry["name"] = name
            if not entry["name"]:
                raise DashboardError("Geef de paal een naam: zo herkent het dashboard hem in de groep")
            entry.update(fields({**entry, **form}))
            entry["updated"] = int(time.time() * 1000)
            self.entries[mac] = entry
            self._write()
            return dict(entry)

    def remove(self, mac):
        with self.lock:
            if self.entries.pop(clean_mac(mac), None) is None:
                raise DashboardError("Onbekend MAC-adres")
            self._write()

    def _write(self):
        self.path.parent.mkdir(exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.entries, indent=1), encoding="utf-8")
        os.replace(temp, self.path)                  # a power cut leaves the old file, not half a new one
