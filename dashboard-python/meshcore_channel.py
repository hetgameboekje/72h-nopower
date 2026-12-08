"""Sends and receives text on a MeshCore channel ("group").

Needs a radio with MeshCore "Companion USB" firmware and:  pip install meshcore
"""
import asyncio
import hashlib
import queue
import re
import threading
import time
from collections import deque

from meshcore import EventType, MeshCore

from dashboard import DashboardError

MAX_BYTES = 120   # per radio message; MeshCore allows about 160 including the sender name


def split_text(text):
    """Cut a long text into parts that fit, between words where possible."""
    parts = [""]
    for word in text.split():
        longer = (parts[-1] + " " + word).strip()
        if len(longer.encode()) <= MAX_BYTES:
            parts[-1] = longer
            continue
        if parts[-1]:
            parts.append("")
        for letter in word:                       # a single word that is too long on its own
            if len((parts[-1] + letter).encode()) > MAX_BYTES:
                parts.append("")
            parts[-1] += letter
    return parts


def group_key(password, channel):
    """The 16-byte key of a private group.

    A MeshCore key (32 characters 0-9 a-f) is used as it is. Any other password is turned
    into a key; other devices then need that key, not the password.
    """
    if re.fullmatch(r"[0-9a-fA-F]{32}", password):
        return bytes.fromhex(password)
    # scrypt is slow on purpose, so a password is harder to guess from captured radio traffic
    return hashlib.scrypt(password.encode(), salt=("72h:" + channel).encode(), n=2**14, r=8, p=1, dklen=16)


def check(reply, what):
    if reply.type == EventType.ERROR:
        raise DashboardError(f"{what} mislukt: {reply.payload}")
    return reply


class MeshCoreChannel:
    def __init__(self, dashboard):
        self.dashboard = dashboard
        self.name = "MeshCore"
        self.status = "niet verbonden"
        self.radio = None
        self.index = None
        self.busy = False                         # True while firmware is read or written
        self.lock = threading.Lock()              # do not reconnect while sending
        self.channel = self.region = ""
        self.names = {}                           # public key -> name, to name the hops
        self.debug = deque(maxlen=300)            # shown in the browser console, not saved
        self.debug_seq = int(time.time() * 1000)  # keeps counting up after a restart
        self.debug_lock = threading.Lock()
        self.loop = asyncio.new_event_loop()      # the meshcore library is asynchronous
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.inbox = queue.Queue()                # handled outside that loop, so sending never blocks it
        threading.Thread(target=self._process_inbox, daemon=True).start()

    def _wait(self, task):
        return asyncio.run_coroutine_threadsafe(task, self.loop).result(timeout=30)

    # ---------- debug information for the browser console ----------

    def trace(self, what, **info):
        with self.debug_lock:
            self.debug_seq += 1
            self.debug.append({"seq": self.debug_seq, "at": int(time.time() * 1000), "what": what,
                               **{k: v for k, v in info.items() if v not in (None, "", [])}})

    def trace_since(self, seq):
        with self.debug_lock:
            return [entry for entry in self.debug if entry["seq"] > seq]

    def hop_names(self, path, size):
        """The route as repeater key prefixes (hex), with the name when the module knows it."""
        step = 2 * (size or 1)
        hops = []
        for start in range(0, len(path or ""), step):
            prefix = path[start:start + step]
            known = [name for key, name in self.names.items() if key.startswith(prefix)]
            hops.append(f"{prefix} ({' of '.join(known[:3])})" if known else prefix)
        return hops

    def _on_rf(self, event):
        """Every packet the radio hears, also repeats of our own messages."""
        p = event.payload
        if p.get("adv_key") and p.get("adv_name"):
            self.names[p["adv_key"]] = p["adv_name"]
        ours = p.get("chan_name") == self.channel
        self.trace("radio", soort=p.get("payload_typename"), route=p.get("route_typename"),
                   hops=p.get("path_len"), via=self.hop_names(p.get("path"), p.get("path_hash_size")),
                   rssi=p.get("rssi"), snr=p.get("snr"), groep=p.get("chan_name"),
                   tekst=p.get("message") if ours else None,    # never the text of other groups
                   naam=p.get("adv_name"), regio=p.get("scope"),
                   pakket=f"{p['pkt_hash']:08x}" if p.get("pkt_hash") else None)

    def _start_debug(self, radio):
        radio.set_decrypt_channel_logs(True)
        radio.set_known_scopes([self.region] if self.region else [])
        contacts = self._wait(radio.commands.get_contacts())
        if contacts.type != EventType.ERROR:
            self.names = {key: c.get("adv_name") for key, c in contacts.payload.items() if c.get("adv_name")}
        self._wait(radio.commands.get_channel(self.index))     # so the library knows our group
        radio.subscribe(EventType.RX_LOG_DATA, self._on_rf)
        me = radio.self_info or {}
        device = self._wait(radio.commands.send_device_query()).payload
        self.trace("verbonden", module=device.get("model"), firmware=device.get("ver"), naam=me.get("name"),
                   groep=self.channel, slot=self.index, regio=self.region or "geen",
                   mhz=me.get("radio_freq"), bandbreedte=me.get("radio_bw"), sf=me.get("radio_sf"),
                   cr=me.get("radio_cr"), zendvermogen=me.get("tx_power"), bekende_namen=len(self.names))

    def stats(self):
        """Counters from the module, asked for with loraStats() in the console."""
        with self.lock:
            if self.index is None:
                raise DashboardError("module niet verbonden")
            commands = self.radio.commands
            result = {}
            for ask in (commands.get_stats_core, commands.get_stats_radio, commands.get_stats_packets):
                reply = self._wait(ask())
                if reply.type != EventType.ERROR:
                    result.update(reply.payload)
            return result

    # ---------- connection ----------

    def connect(self, settings):
        """(Re)connect with the settings from .env. Raises DashboardError."""
        port, channel = settings["MESHCORE_PORT"], settings["MESHCORE_CHANNEL"]
        if self.busy:
            raise DashboardError("De module is bezig met firmware")
        with self.lock:
            try:
                if self.radio:
                    self._wait(self.radio.disconnect())
                    self.radio = None
                # RTS off: otherwise an ESP32-S3 reboots every time the port is closed
                radio = self._open(port)
                if radio is None:
                    raise DashboardError(
                        f"Geen MeshCore-module op {port}. Klopt de poort en gebruikt geen ander programma hem?")
                self.radio = radio
                username = settings["MESHCORE_USERNAME"]
                if username and username != (radio.self_info or {}).get("name"):
                    check(self._wait(radio.commands.set_name(username)), "Naam instellen")
                self.index = self._wait(self._join(channel, settings["MESHCORE_PASSWORD"]))
                region = settings["MESHCORE_REGION"]
                # "*" = send without a region, whatever the radio's own default is
                check(self._wait(radio.commands.set_flood_scope(region or "*")), "Regio instellen")
                self.channel, self.region = channel, region
                try:                            # debugging must never stop the connection
                    self._start_debug(radio)
                except Exception as error:
                    self.trace("fout", bij="debug starten", reden=str(error))
                radio.subscribe(EventType.CHANNEL_MSG_RECV, self._on_message)
                self._wait(radio.start_auto_message_fetching())
            except Exception as error:
                self.index = None
                self.status = str(error) or type(error).__name__
                self.trace("fout", bij="verbinden", poort=port, reden=self.status)
                raise DashboardError(self.status)
            self.name = f"MeshCore {channel}"
            self.status = f"verbonden op {port}, groep {channel}" + (f", regio {region}" if region else ", zonder regio")

    def ask(self, command, *args):
        """One command to the module, returns its answer. Also works when joining the group failed."""
        with self.lock:
            if self.radio is None:
                raise DashboardError("Module niet verbonden: " + self.status)
            try:
                reply = self._wait(getattr(self.radio.commands, command)(*args))
            except Exception as error:
                raise DashboardError(f"{command}: {error or type(error).__name__}")
            if not hasattr(reply, "payload"):
                return reply
            return check(reply, command).payload

    def release(self, reason):
        """Let go of the serial port, so another program (esptool) can use it."""
        with self.lock:
            self.busy = True
            self.index = None
            if self.radio:
                self._wait(self.radio.disconnect())
                self.radio = None
            self.status = reason
        time.sleep(1)

    def _on_message(self, event):
        p = event.payload
        if p.get("channel_idx") == self.index:     # only our own group
            hops = p.get("path_len")
            self.trace("ontvangen", tekst=p.get("text"), groep=self.channel, snr=p.get("SNR"),
                       hops=hops if isinstance(hops, int) and 0 <= hops < 64 else "direct",
                       tijd_afzender=p.get("sender_timestamp"))
            self.inbox.put(p)

    def _process_inbox(self):
        while True:
            payload = self.inbox.get()
            try:
                name, found, text = payload.get("text", "").partition(": ")   # "Sender: message"
                if not found:
                    name, text = "onbekend", name
                hops = payload.get("path_len")
                hops = hops if isinstance(hops, int) and 0 <= hops < 64 else None
                self.dashboard.hear(name.strip()[:40] or "onbekend", text, payload.get("SNR"), hops)
            except Exception as error:                  # one bad message must not stop receiving
                print(f"Ontvangen bericht overgeslagen: {error}")

    def _open(self, port):
        """Windows frees a COM port a moment after closing it, so try a few times."""
        for attempt in range(1, 7):
            try:
                return self._wait(MeshCore.create_serial(port, 115200, rts=False, dtr=True))
            except Exception:
                if attempt == 6:
                    raise
                time.sleep(0.5)

    async def _join(self, channel, password):
        """Find the group on the radio and add it (or update its key) if needed."""
        info = await self.radio.commands.send_device_query()
        found = free = saved_key = None
        for index in range(info.payload.get("max_channels", 8)):
            reply = await self.radio.commands.get_channel(index)
            if reply.type == EventType.ERROR:
                continue
            name = reply.payload.get("channel_name")
            if name == channel:
                found, saved_key = index, reply.payload.get("channel_secret")
                break
            if not name and free is None:
                free = index

        private = not channel.startswith("#")
        if found is not None and not (private and password):
            return found                          # already on the radio, nothing to change
        if private and not password:
            raise DashboardError(f"De groep '{channel}' staat niet op de module: vul het wachtwoord in.")
        index = free if found is None else found
        if index is None:
            raise DashboardError("De module heeft geen vrije plek voor nog een groep.")
        key = group_key(password, channel) if private else None      # a #group gets its key from the name
        if found is not None and key == saved_key:
            return found                          # the module already has this key
        check(await self.radio.commands.set_channel(index, channel, key), "Groep toevoegen")
        return index

    def send(self, message):
        template = self.dashboard.templates[message["templateId"]]
        text = message["freeText"] or f"{template['title']}: {template['text']}"
        if message["targetLabel"] != "Hele groep":
            text = f"[{message['targetLabel']}] {text}"   # a group reaches everyone: say who it is for
        parts = split_text(text)
        number = 0
        try:
            with self.lock:
                if self.index is None:
                    raise DashboardError("module niet verbonden, zie Instellingen")
                for number, part in enumerate(parts, 1):
                    self.trace("zenden", bericht=message["id"], deel=f"{number}/{len(parts)}", tekst=part,
                               groep=self.channel, regio=self.region or "geen", bytes=len(part.encode()))
                    check(self._wait(self.radio.commands.send_chan_msg(self.index, part)), "Zenden")
                    self.trace("uitgezonden", bericht=message["id"], deel=f"{number}/{len(parts)}")
        except Exception as error:
            reason = str(error) or type(error).__name__
            self.dashboard.log("systeem", "verzenden mislukt",
                               f"#{message['id']:04} deel {number}/{len(parts)}: {reason}")
            self.trace("fout", bij="zenden", bericht=message["id"], reden=reason)
            self.dashboard.mark_failed(message["id"])
            raise DashboardError(f"Verzenden via de radio mislukt ({reason})")
        self.dashboard.log("systeem", "uitgezonden",
                           f"#{message['id']:04} via {self.name}: {text}")
