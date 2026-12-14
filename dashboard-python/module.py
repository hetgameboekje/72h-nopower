"""Read and change everything on the MeshCore module: settings, channels, contacts.

Not included on purpose: exporting/importing the private key and factory reset.
"""
import re
import time
from urllib.parse import urlencode

import settings
from dashboard import DashboardError
from meshcore_channel import group_key

BANDWIDTHS = (7.8, 10.4, 15.6, 20.8, 31.25, 41.7, 62.5, 125.0, 250.0, 500.0)
# settings that the module only accepts together
OTHER = ("manual_add_contacts", "multi_acks", "adv_loc_policy",
         "telemetry_mode_base", "telemetry_mode_loc", "telemetry_mode_env")


def number(form, field, low, high, kind=int):
    try:
        value = kind(form[field])
    except (KeyError, TypeError, ValueError):
        raise DashboardError(f"{field}: geen geldig getal")
    if not low <= value <= high:
        raise DashboardError(f"{field} moet tussen {low} en {high} liggen")
    return value


def channel_list(radio):
    """All used slots as (slot, name, key)."""
    count = radio.ask("send_device_query").get("max_channels", 8)
    used = []
    for slot in range(count):
        info = radio.ask("get_channel", slot)
        if info.get("channel_name"):
            used.append((slot, info["channel_name"], info.get("channel_secret", b"")))
    return used, count


def current(radio):
    """The settings as they are on the module now, with the names the page uses."""
    me = radio.ask("send_appstart")
    device = radio.ask("send_device_query")
    tuning = radio.ask("get_tuning")
    values = {k: me.get(k) for k in ("name", "radio_freq", "radio_bw", "radio_sf", "radio_cr",
                                     "tx_power", "adv_lat", "adv_lon", *OTHER)}
    values["manual_add_contacts"] = int(values["manual_add_contacts"])
    values.update(path_hash_mode=device.get("path_hash_mode", 0),
                  rx_delay=tuning.get("rx_delay"), airtime_factor=tuning.get("airtime_factor"),
                  default_region=radio.ask("get_default_flood_scope").get("scope_name", ""))
    return values, me, device


def read(radio, env):
    """Everything for the Module page. Keys are never included."""
    values, me, device = current(radio)
    battery = radio.ask("get_bat")
    channels, slots = channel_list(radio)
    contacts = radio.ask("get_contacts")
    return {
        "info": {
            "Model": device.get("model"), "Firmware": f"{device.get('ver')} ({device.get('fw_build')})",
            "Publieke sleutel": me.get("public_key", "")[:12] + "…",
            "Accu": f"{battery.get('level', 0) / 1000:.2f} V",
            "Opslag": f"{battery.get('used_kb')} / {battery.get('total_kb')} kB",
            "Klok van de module": time.strftime("%d-%m-%Y %H:%M:%S", time.localtime(radio.ask("get_time").get("time", 0))),
            **{label: radio.ask(command).get(field) for label, command, field in (
                ("Uptime (s)", "get_stats_core", "uptime_secs"), ("Ruisniveau (dBm)", "get_stats_radio", "noise_floor"),
                ("Pakketten ontvangen", "get_stats_packets", "recv"), ("Pakketten verzonden", "get_stats_packets", "sent"))},
        },
        "settings": values,
        "maxTxPower": me.get("max_tx_power"),
        "customVars": radio.ask("get_custom_vars"),
        "channels": [{"slot": slot, "name": name, "active": name == env["MESHCORE_CHANNEL"],
                      "open": name.startswith("#") or name == "Public"} for slot, name, _ in channels],
        "slots": slots,
        "contacts": [{"key": key, "name": c.get("adv_name"), "type": c.get("type"),
                      "lastAdvert": (c.get("last_advert") or 0) * 1000} for key, c in contacts.items()],
    }


def save(radio, env_file, form):
    """Write only the settings that differ. Returns the names of what changed."""
    old, me, _ = current(radio)
    new = dict(old)
    new["name"] = str(form.get("name", old["name"])).strip()
    if not new["name"] or len(new["name"].encode()) > 31:
        raise DashboardError("Naam: 1 tot 31 bytes")
    new["radio_freq"] = number(form, "radio_freq", 863.0, 870.0, float)       # the European 868 MHz band
    new["radio_bw"] = number(form, "radio_bw", 7.8, 500.0, float)
    if new["radio_bw"] not in BANDWIDTHS:
        raise DashboardError("Bandbreedte moet een van deze zijn: " + ", ".join(map(str, BANDWIDTHS)))
    new["radio_sf"] = number(form, "radio_sf", 5, 12)
    new["radio_cr"] = number(form, "radio_cr", 5, 8)
    new["tx_power"] = number(form, "tx_power", -9, me.get("max_tx_power", 22))
    new["adv_lat"] = number(form, "adv_lat", -90.0, 90.0, float)
    new["adv_lon"] = number(form, "adv_lon", -180.0, 180.0, float)
    for field, high in zip(OTHER, (1, 3, 2, 3, 3, 3)):
        new[field] = number(form, field, 0, high)
    new["path_hash_mode"] = number(form, "path_hash_mode", 0, 2)
    new["rx_delay"] = number(form, "rx_delay", 0, 20000)
    new["airtime_factor"] = number(form, "airtime_factor", 0, 9000)
    new["default_region"] = str(form.get("default_region", "")).strip()

    changed = [k for k in new if new[k] != old[k]]

    def any_of(*fields):
        return any(f in changed for f in fields)

    if any_of("radio_freq", "radio_bw", "radio_sf", "radio_cr"):
        radio.ask("set_radio", new["radio_freq"], new["radio_bw"], new["radio_sf"], new["radio_cr"])
    if any_of("tx_power"):
        radio.ask("set_tx_power", new["tx_power"])
    if any_of("adv_lat", "adv_lon"):
        radio.ask("set_coords", new["adv_lat"], new["adv_lon"])
    if any_of(*OTHER):
        radio.ask("set_other_params_from_infos", {k: new[k] for k in OTHER})
    if any_of("path_hash_mode"):
        radio.ask("set_path_hash_mode", new["path_hash_mode"])
    if any_of("rx_delay", "airtime_factor"):
        radio.ask("set_tuning", new["rx_delay"], new["airtime_factor"])
    if any_of("default_region"):
        radio.ask("set_default_flood_scope", new["default_region"])
    if any_of("name"):
        radio.ask("set_name", new["name"])
        # also in .env, otherwise the next start puts the old name back
        env = settings.load(env_file)
        settings.save(env_file, {**env_form(env), "username": new["name"]})
    return changed


def radio_fields(form):
    """The optional radio settings of a new module. Empty = leave what the firmware has."""
    wanted = {}
    for field, low, high, kind in (("radio_freq", 863.0, 870.0, float), ("radio_bw", 7.8, 500.0, float),
                                   ("radio_sf", 5, 12, int), ("radio_cr", 5, 8, int), ("tx_power", -9, 22, int)):
        if str(form.get(field) if form.get(field) is not None else "").strip():
            wanted[field] = number({field: str(form[field]).replace(",", ".")}, field, low, high, kind)
    if "radio_bw" in wanted and wanted["radio_bw"] not in BANDWIDTHS:
        raise DashboardError("Bandbreedte moet een van deze zijn: " + ", ".join(map(str, BANDWIDTHS)))
    return wanted


def apply_profile(radio, profile):
    """Put the chosen radio settings, region and clock on the connected module. Name and group are set
    by connecting (see MeshCoreChannel.connect). Returns what was done."""
    done = []
    old, _, _ = current(radio)
    wanted = profile.get("radio") or {}
    if any(k in wanted for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")):
        both = {k: wanted.get(k, old[k]) for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")}
        radio.ask("set_radio", both["radio_freq"], both["radio_bw"], both["radio_sf"], both["radio_cr"])
        done.append("radio")
    if "tx_power" in wanted:
        radio.ask("set_tx_power", wanted["tx_power"])
        done.append("zendvermogen")
    if profile["region"] != old["default_region"]:
        radio.ask("set_default_flood_scope", profile["region"])
        done.append("regio")
    radio.ask("set_time", int(time.time()))
    return done


def env_form(env):
    return {"port": env["MESHCORE_PORT"], "channel": env["MESHCORE_CHANNEL"], "username": env["MESHCORE_USERNAME"],
            "password": env["MESHCORE_PASSWORD"], "region": env["MESHCORE_REGION"]}


def add_channel(radio, form):
    """From an invite link, or a name with a key/password. A #name needs neither."""
    if str(form.get("link") or "").strip():
        form = settings.parse_link(form["link"].strip())
    name = str(form.get("channel") or form.get("name") or "").strip()
    password = str(form.get("password") or "").strip()
    if not name or len(name.encode()) > 31:
        raise DashboardError("Kanaalnaam: 1 tot 31 bytes")
    if not name.startswith("#") and not password:
        raise DashboardError("Een privékanaal heeft een sleutel of wachtwoord nodig")
    channels, slots = channel_list(radio)
    slot = next((s for s, n, _ in channels if n == name), None)
    if slot is None:
        taken = {s for s, _, _ in channels}
        slot = next((s for s in range(slots) if s not in taken), None)
    if slot is None:
        raise DashboardError("Alle kanaalplekken zijn vol")
    key = None if name.startswith("#") else group_key(password, name)
    radio.ask("set_channel", slot, name, key)
    return name


def find_channel(radio, form):
    slot = number(form, "slot", 0, 255)
    info = radio.ask("get_channel", slot)
    if not info.get("channel_name"):
        raise DashboardError("Dat kanaal bestaat niet meer")
    return slot, info["channel_name"], info.get("channel_secret", b"")


def remove_channel(radio, env, form):
    slot, name, _ = find_channel(radio, form)
    if name == env["MESHCORE_CHANNEL"]:
        raise DashboardError("Dit kanaal gebruikt het dashboard. Kies eerst een ander kanaal.")
    radio.ask("set_channel", slot, "", bytes(16))
    return name


def invite_link(radio, env, form):
    _, name, key = find_channel(radio, form)
    query = {"name": name, "secret": key.hex()}
    if name == env["MESHCORE_CHANNEL"] and env["MESHCORE_REGION"]:
        query["region_scope"] = env["MESHCORE_REGION"]
    return "meshcore://channel/add?" + urlencode(query)


def use_channel(radio, env_file, form):
    """Make this the channel the dashboard sends to and listens on."""
    _, name, key = find_channel(radio, form)
    password = "" if name.startswith("#") else key.hex()
    values = settings.save(env_file, {**env_form(settings.load(env_file)), "channel": name, "password": password})
    radio.connect(values)
    return name


def remove_contact(radio, form):
    key = str(form.get("key") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", key):
        raise DashboardError("Onbekend contact")
    radio.ask("remove_contact", key)
