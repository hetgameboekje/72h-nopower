# Digital Lighthouse dashboard (Python, MeshCore)

The coordination dashboard in Python, with one MeshCore LoRa module on USB. Screens are in Dutch.

Needs a radio with MeshCore **Companion USB** firmware (tested hardware: Heltec V4.3, v1.19.0).

```powershell
pip install meshcore
```

Then double-click `start.bat`, or run `python app.py` and open http://localhost:5036.

## How the radio feeds the dashboard

| In the group | In the dashboard |
|---|---|
| A module sends anything | It becomes a **paal** under its MeshCore name, for at least 72 hours |
| A normal message | A **melding**: pick up, resolve or forward it |
| `HEARTBEAT` | Only a sign of life, no melding |
| `HEARTBEAT accu=80 drukte=5` | Also fills the battery and crowd figures and graphs |
| `HEARTBEAT lat=51.4816 lon=5.4697` | Puts the paal at that spot on the map (any combination with the above works; `51,4816` with a comma works too) |

### Test from your phone

Open the MeshCore app, go to the same group as the dashboard and send these two messages.
Your phone's MeshCore name becomes the paal name.

```
HEARTBEAT accu=72 drukte=14
```
The phone appears under **Palen** as online with 72% battery and crowd 14. Send it again with
other numbers (e.g. `accu=20`) to see the battery turn amber and the graph grow.

```
Drinkwater nodig bij sporthal Best, ongeveer 30 mensen
```
A new melding appears under **Berichten** and on the map, with the text as written.

To see the map position work, send `HEARTBEAT accu=72 lat=51.4816 lon=5.4697` (Woensel).

Sending from **Berichten** to "Hele netwerk" broadcasts to the group, also when no paal is known.

**Instellingen** holds COM port, username, group, key and region, saved in `.env` (ignored by git).
Paste an invite link (`meshcore://channel/add?...`) to fill in group, key and region at once.
**Regio verwijderen** sends without a region again, so repeaters are not limited to e.g. `#nl-nb`.
Everything is logged in `data/meshcore.jsonl` and under **Logboek** (CSV export).

## Module page

Everything on the radio: name, frequency, bandwidth, SF, CR, power, position, region, contact and
telemetry options, tuning; channels (add, remove, invite link, choose the dashboard's channel);
contacts; clock, advert and reboot. Exporting the private key and factory reset are left out.

**Firmware** saves the whole flash (16 MB: firmware, settings and keys) to `firmware/` and can flash
it back, only onto the same module. It needs `pip install esptool`. The folder is ignored by git.
To install other or newer firmware use https://flasher.meshcore.co.uk.

## Setting up a new module and extra info per paal

**Module → Firmware → Nieuwe module klaarzetten** puts a group, name, region and radio settings on a module,
optionally after flashing new firmware. Put a `…-merged.bin` from https://flasher.meshcore.co.uk in `firmware/`,
plug the new module into the dashboard's USB port and fill in the form. Choose the dashboard's own group or another
one (invite link, or name and key). Without a firmware file it only applies the settings. Afterwards the dashboard
disconnects, so the new module does not get your own name and group: plug your own module back in and press
**Opnieuw verbinden**. Needs `pip install esptool`.

The form also asks for the planned place (text, optional lat/lon) and notes. These are saved under the module's
**MAC address** in `data/palen.json`, linked to the paal by its name in the group. On a paal's page you can edit them,
or link an unknown paal to a MAC address by hand. Palen that are registered but silent show under **Palen**.

The map position of a paal comes from, in this order: the `lat`/`lon` in its heartbeat, the planned lat/lon, or a
made-up spot. The map covers Eindhoven and surroundings (see `BBOX` in `geo.py`).

**Correcting a position by hand:** drag a paal on the map. It stays there, also after a restart, until the paal sends
a heartbeat with `lat`/`lon`. A heartbeat without a position does not undo it. **Positie herstellen** in the paal's
card on the map goes back to the measured or planned spot. The coordination point can be dragged too
(**Coördinatiepunt herstellen** puts it back on Eindhoven centre). Each move is in the Logboek.

## Debugging in the browser

Press F12, open **Console** and filter on `LoRa`.

| Line | Meaning |
|---|---|
| `VERBONDEN` | Module, firmware, radio settings, group, region |
| `ZENDEN` / `UITGEZONDEN` | Text handed to the module, and the module accepting it |
| `ONTVANGEN` | A message in your group: SNR and number of hops |
| `RADIO` | Every packet the module hears: type, route (`via`), RSSI, SNR |
| `FOUT` | Connecting or sending failed, with the reason |

To follow your own message, look after `UITGEZONDEN` for `RADIO` lines with your group and text:
those are repeaters passing it on, and `via` shows which. `loraStats()` prints the module counters.
Only the last 300 lines are kept, and only in memory.

## Limits

- A module that only listens never appears. A paal shows "geen contact" after 2 hours of silence.
- A paal without `lat`/`lon` in its heartbeat and without a planned position gets a made-up spot on the map.
- Sender names are chosen by the sender and are not checked.
- No delivery confirmation: "uitgezonden" means your own module accepted the message.
- Messages go as Dutch text without translations. A message "for" one paal reaches the whole group.
- Direct messages and other groups are ignored.
- There is no login. Keep the default `--host 127.0.0.1`.

## Files

| File | What it does |
|---|---|
| `app.py` | Web server and URLs |
| `meshcore_channel.py` | The radio: connect, send, receive |
| `dashboard.py` | The data and everything that changes it |
| `palen.py` | Extra info per paal, by MAC address (`data/palen.json`) |
| `firmware.py`, `module.py` | Back-up, flashing, and everything on the module |
| `views.py` | Builds the data for each screen |
| `settings.py` | Reads and writes `.env` |
| `static/` | The screens |
| `config.json` | Mode, fixed messages, thresholds, registration time |

## Meshtastic mode

`"mode": "meshtastic"` uses signed binary packets (`packets.py`) and `meshtastic_bridge.py`.
Add the real nodes to `"nodes"` in `config.json` first (`id`, `number`, `name`, `area`, `x`, `y`).
