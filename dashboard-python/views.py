"""Turns the data into the JSON the screens need. Nothing here changes data."""
import time

from dashboard import ALERT_KINDS
from geo import haversine_m, project

SOURCES = {"LoRa": "via LoRa", "Bundle": "via GET-bundel", "MeshCore": "via MeshCore"}
MODES = {"meshcore": "MeshCore", "meshtastic": "Meshtastic"}
ORDER = {"Nieuw": 0, "Opgepakt": 1, "Afgehandeld": 2}


def ms(seconds):
    """The browser wants milliseconds."""
    return None if seconds is None else int(seconds * 1000)


def hm(seconds):
    return time.strftime("%H:%M", time.localtime(seconds))


def node_of(d, alert):
    """The sender of an old alert may no longer be registered."""
    return d.nodes.get(alert["nodeId"]) or {"id": alert["nodeId"], "name": ""}


def title_of(alert):
    return "Bericht van paal" if "text" in alert else ALERT_KINDS[alert["kind"]][1]


def radio_state(d, message):
    """MeshCore gives no confirmations, only whether our own radio took the message."""
    if not d.meshcore:
        return None
    return "mislukt" if message.get("failed") else "uitgezonden"


def by_urgency(alerts):
    return sorted(alerts, key=lambda a: (ORDER[a["status"]], -a["receivedAt"]))


def timed_out(d, message):
    return time.time() - message["sentAt"] > d.config["ack_timeout_seconds"]


def missing(message):
    return [t for t in message["targets"] if t not in message["acks"]]


def hours_left(samples):
    """Rough linear estimate from the last 12 heartbeats."""
    samples = [s for s in samples if s["battery"] is not None]
    if len(samples) < 2:
        return None
    first, last = samples[-12:][0], samples[-1]
    hours = (last["at"] - first["at"]) / 3600
    drop = first["battery"] - last["battery"]
    if hours <= 0 or drop <= 0:
        return None
    return round(last["battery"] / (drop / hours))


def data_age(d, last_seen):
    """Traffic light. The 15/30/60 minutes assume a heartbeat every 10 minutes, so scale."""
    if last_seen is None:
        return "zwart"
    minutes = (time.time() - last_seen) / 60 / (d.config["heartbeat_seconds"] / 600)
    return "groen" if minutes < 15 else "oranje" if minutes < 30 else "rood" if minutes < 60 else "zwart"


PLACES = [("Best", 51.509, 5.392), ("Son", 51.511, 5.489), ("Eindhoven", 51.4416, 5.4697), ("Woensel", 51.470, 5.480),
          ("Nuenen", 51.470, 5.550), ("Veldhoven", 51.419, 5.405), ("Geldrop", 51.420, 5.560), ("Mierlo", 51.440, 5.620),
          ("Helmond", 51.479, 5.661), ("Deurne", 51.464, 5.793), ("Waalre", 51.390, 5.460), ("Valkenswaard", 51.349, 5.460)]
COORDINATION_POINT = (51.4416, 5.4697)          # Eindhoven centre; the map marks it as the coordination point


def node_view(d, node):
    c, s = d.config, d.status[node["id"]]
    silent_after = c["heartbeat_seconds"] * c["missed_heartbeats_for_no_contact"]
    if s["last_seen"] is None:
        health, text = "unknown", "nog geen data"
    elif time.time() - s["last_seen"] > silent_after:
        health, text = "off", "geen contact"
    elif s["battery"] is not None and s["battery"] < c["low_battery_percent"]:
        health, text = "warn", "accu laag"
    else:
        health, text = "ok", "online"

    crowd = 0 if health == "off" else s["crowd"]
    if health in ("off", "unknown") or (d.meshcore and not crowd):
        level = "-"
    else:
        level = "hoog" if crowd >= c["high_crowd"] else "midden" if crowd >= c["high_crowd"] // 2 else "laag"

    # position: what the paal sent itself, else where it is planned, else the made-up spot
    info = d.registry.by_name(node["id"]) if d.registry else None
    lat, lon, where = s.get("lat"), s.get("lon"), "heartbeat"
    if s.get("manual"):                          # moved by hand on the map, until the next heartbeat with lat/lon
        lat, lon = s["manual"]
        where = "handmatig"
    elif lat is None and info and info["lat"] is not None:
        lat, lon, where = info["lat"], info["lon"], "gepland"
    spot = dict(zip("xy", project(lat, lon))) if lat is not None else {}
    off = None                                   # how far the paal is from where it was planned
    if where in ("heartbeat", "handmatig") and info and info["lat"] is not None:
        off = round(haversine_m(lat, lon, info["lat"], info["lon"]))

    return {**node, **spot, "lat": lat, "lon": lon, "posSource": where if lat is not None else "geschat",
            "info": info, "plannedOffsetM": off, "health": health, "healthText": text, "battery": s["battery"], "crowd": crowd,
            "crowdLevel": level, "lastSeen": ms(s["last_seen"]), "age": data_age(d, s["last_seen"]),
            "source": s["source"],
            "openAlerts": sum(a["nodeId"] == node["id"] and a["status"] != "Afgehandeld" for a in d.alerts)}


# ---------- screen: Overzicht ----------

def overview(d):
    nodes = [node_view(d, n) for n in d.nodes.values()]
    off = [n for n in nodes if n["health"] == "off"]
    low = sorted((n for n in nodes if n["health"] == "warn"), key=lambda n: n["battery"])
    open_alerts = [a for a in d.alerts if a["status"] != "Afgehandeld"]
    last = d.messages[-1] if d.messages else None

    kinds = {}
    for a in open_alerts:
        kinds[a["kind"]] = kinds.get(a["kind"], 0) + 1

    kpis = {
        "online": sum(n["health"] in ("ok", "warn") for n in nodes),
        "total": len(nodes),
        "onlineSub": "alle palen geven een signaal",
        "lowBattery": len(low),
        "lowBatterySub": "geen accu onder de drempel",
        "openAlerts": len(open_alerts),
        "openAlertsSub": " · ".join(f"{n} {ALERT_KINDS[k][2]}" for k, n in kinds.items()) or "geen open meldingen",
        "lastMessage": "–",
        "lastMessageSub": "nog geen bericht verstuurd",
    }
    if off:
        since = hm(min(n["lastSeen"] for n in off) / 1000)
        kpis["onlineSub"] = f"{len(off)} {'paal' if len(off) == 1 else 'palen'} zonder contact sinds {since}"
    if low:
        kpis["lowBatterySub"] = f"Laagste: {' '.join(filter(None, (low[0]['id'], low[0]['name'])))}, {low[0]['battery']}%"
    if last:
        label = d.templates[last["templateId"]]["label"]
        kpis["lastMessage"] = f"{len(last['acks'])} / {len(last['targets'])}"
        kpis["lastMessageSub"] = f"“{label}” · {hm(last['sentAt'])} · #{last['id']:04}"
        kpis["lastMessage"] = radio_state(d, last) or kpis["lastMessage"]
    if d.meshcore and open_alerts:
        kpis["openAlertsSub"] = "ontvangen berichten"

    places = [{"name": n, "x": x, "y": y} for n, (x, y) in ((n, project(la, lo)) for n, la, lo in PLACES)]
    return {"kpis": kpis, "nodes": nodes, "places": places,
            "coordinationPoint": dict(zip("xy", project(*(d.coordination or COORDINATION_POINT))), custom=d.coordination is not None), "attention": attention(d, nodes, open_alerts, low, off),
            "outageStartedAt": ms(d.outage_started_at), "lastPacketAt": ms(d.last_packet_at),
            "mode": MODES[d.config["mode"]], "radio": getattr(d.channel, "status", None),
            "radioOk": getattr(d.channel, "index", None) is not None}


def attention(d, nodes, open_alerts, low, off):
    items = []

    def add(kind, title, where, meta, link):
        items.append({"kind": kind, "title": title, "where": where, "meta": meta, "link": link})

    for a in by_urgency(open_alerts):
        n = node_of(d, a)
        meta = f"{hm(a['receivedAt'])} · {a['status'].lower()}"
        if a["pickedUpBy"]:
            meta += f" door {a['pickedUpBy']}"
        if a["count"] > 1:
            meta += f" · {a['count']}×"
        add("crit" if a["status"] == "Nieuw" else "warn", title_of(a),
            f"{n['id']} {n['name']} · {SOURCES[a['source']]}", meta, f"#/berichten/{a['id']}")
    for n in low:
        left = hours_left(d.status[n["id"]]["samples"])
        add("warn", f"Accu {n['battery']}%", f"{n['id']} {n['name']}",
            "accuwissel plannen" if left is None else f"ca. {left} uur resterend", f"#/paal/{n['id']}")
    for n in off:
        add("off", "Geen contact", f"{n['id']} {n['name']}",
            f"laatste heartbeat {hm(n['lastSeen'] / 1000)}", f"#/paal/{n['id']}")
    for m in [m for m in d.messages if not d.meshcore and timed_out(d, m) and missing(m)][-3:]:
        add("off", f"Bericht #{m['id']:04} niet bevestigd", ", ".join(missing(m)[:6]),
            f"{len(m['acks'])}/{len(m['targets'])} bevestigd · verstuurd {hm(m['sentAt'])}", "#/berichten")
    busy = [n["id"] for n in nodes if n["crowdLevel"] == "hoog"]
    if busy:
        add("info", "Drukte hoog", ", ".join(busy), "teller verbindingen, geen MAC-adressen", "#/overzicht")
    return items


# ---------- screen: Berichten ----------

def alert_view(d, a):
    link = a["link"] or {}
    return {"id": a["id"], "title": title_of(a), "nodeId": a["nodeId"],
            "text": a.get("text"), "hops": link.get("hops"), "nodeName": node_of(d, a)["name"], "receivedAt": ms(a["receivedAt"]),
            "status": a["status"], "source": SOURCES[a["source"]], "count": a["count"],
            "pickedUpBy": a["pickedUpBy"], "route": link.get("route") or [a["nodeId"], "Gateway"],
            "rssi": link.get("rssi"), "snr": link.get("snr"),
            "log": [{"at": ms(at), "text": text} for at, text in a["log"]]}


def messages(d):
    areas = {}
    for n in d.nodes.values():
        areas[n["area"]] = areas.get(n["area"], 0) + 1
    sent = [{"id": m["id"], "title": d.templates[m["templateId"]]["label"], "sentAt": ms(m["sentAt"]),
             "sentBy": m["sentBy"], "targetLabel": m["targetLabel"], "acked": len(m["acks"]),
             "total": len(m["targets"]), "missing": missing(m), "timedOut": timed_out(d, m),
             "radio": radio_state(d, m)}
            for m in reversed(d.messages)]
    return {"alerts": [alert_view(d, a) for a in by_urgency(d.alerts)],
            "sent": sent,
            "templates": list(d.templates.values()),
            "areas": [{"name": name, "count": count} for name, count in areas.items()],
            "nodes": [node_view(d, n) for n in d.nodes.values()]}


# ---------- screen: Palen ----------

def node_detail(d, node_id):
    s = d.status[node_id]
    log = []

    def add(at, direction, kind, body, status):
        log.append({"at": ms(at), "direction": direction, "type": kind, "body": body, "status": status})

    for r in d.received:
        if r["nodeId"] == node_id:
            add(r["at"], "in", "bericht", r["text"], "ok")
    for a in d.alerts:
        if a["nodeId"] == node_id and "text" not in a:
            times = f" ({a['count']}×)" if a["count"] > 1 else ""
            add(a["receivedAt"], "in", "melding", ALERT_KINDS[a["kind"]][1] + times, a["status"].lower())
    for m in d.messages:
        if node_id in m["targets"] or m["targetLabel"] == "Hele groep":
            acked = node_id in m["acks"]
            state = radio_state(d, m) or ("bevestigd" if acked else "niet bevestigd" if timed_out(d, m) else "onderweg")
            add(m["sentAt"], "uit", "bericht", f"#{m['id']:04} {d.templates[m['templateId']]['label']}", state)
            if acked:
                add(m["acks"][node_id], "in", "bevestiging", f"#{m['id']:04} getoond", "ok")
    for hb in [x for x in s["samples"] if x["millivolt"]][-4:]:
        volt = f"{hb['millivolt'] / 1000:.2f}".replace(".", ",")
        add(hb["at"], "in", "heartbeat", f"accu {hb['battery']}% · {volt} V · drukte {hb['crowd']}", "ok")

    shown = d.message(s["last_shown"])
    template = d.templates[shown["templateId"]] if shown else None
    if template and template["freeText"]:
        template = {**template, "text": shown["freeText"]}

    seen = s["sequences"]
    gaps = [i for i in range(min(seen), max(seen)) if i not in seen][:50] if seen else []
    left = hours_left(s["samples"])
    link = s["link"] or {}

    return {"node": node_view(d, d.nodes[node_id]), "millivolt": s["millivolt"],
            "remaining": None if left is None else f"ca. {left} uur",
            "highestSequence": max(seen, default=0), "gaps": gaps,
            "samples": [{**x, "at": ms(x["at"])} for x in s["samples"][-48:]],
            "log": sorted(log, key=lambda line: line["at"], reverse=True)[:14],
            "showing": template, "showingId": s["last_shown"],
            "showingAt": ms(shown["sentAt"]) if shown else None,
            "route": link.get("route") or [], "rssi": link.get("rssi"),
            "snr": link.get("snr"), "hops": link.get("hops")}
