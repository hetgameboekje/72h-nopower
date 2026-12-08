"""MeshCore settings, kept in a .env file (never commit it: it holds the group password)."""
import re
from urllib.parse import parse_qs, urlsplit

from dashboard import DashboardError

DEFAULTS = {
    "MESHCORE_PORT": "COM10",
    "MESHCORE_CHANNEL": "#72h-test",
    "MESHCORE_USERNAME": "",     # name the others see in the group
    "MESHCORE_PASSWORD": "",     # only for a private group
    "MESHCORE_REGION": "",       # e.g. #nl-nb, empty = send without a region
}


def parse_link(link):
    """meshcore://channel/add?name=...&secret=...&region_scope=...  ->  form fields"""
    url = urlsplit(link)
    query = {name: values[0].strip() for name, values in parse_qs(url.query).items()}
    if (url.scheme, url.netloc, url.path) != ("meshcore", "channel", "/add"):
        raise DashboardError("Dit is geen link om een groep toe te voegen (meshcore://channel/add?...).")
    channel, secret = query.get("name", ""), query.get("secret", "")
    if not channel or not re.fullmatch(r"[0-9a-fA-F]{32}", secret):
        raise DashboardError("De link mist een groepsnaam of een geldige sleutel.")
    if channel.startswith("#"):
        secret = ""                          # a #group gets its key from the name
    return {"channel": channel, "password": secret, "region": query.get("region_scope", "")}


def load(path):
    values = dict(DEFAULTS)
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, found, value = line.partition("=")
            if found and name.strip() in values:       # a "#" inside a value is part of it
                values[name.strip()] = value.strip()
    return values


def save(path, form):
    """Check the form from the browser and write the .env file."""
    old = load(path)
    link = str(form.get("link") or "").strip()
    if link:
        form = {**form, **parse_link(link)}       # the link wins over the separate fields
    port, channel, username, password, region = (
        " ".join(str(form.get(field) or "").splitlines()).strip()
        for field in ("port", "channel", "username", "password", "region"))
    if not port or not channel:
        raise DashboardError("Vul een COM-poort en een groepsnaam in.")
    if len(channel.encode()) > 31 or len(username.encode()) > 31:
        raise DashboardError("Groepsnaam en gebruikersnaam mogen maximaal 31 bytes zijn.")
    if channel.startswith("#"):
        if password:
            raise DashboardError("Een #-groep heeft geen wachtwoord. Haal de # weg voor een privégroep.")
    elif not password and channel == old["MESHCORE_CHANNEL"]:
        password = old["MESHCORE_PASSWORD"]            # left empty: keep the saved one
    values = {"MESHCORE_PORT": port, "MESHCORE_CHANNEL": channel,
              "MESHCORE_USERNAME": username, "MESHCORE_PASSWORD": password, "MESHCORE_REGION": region}
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return values
