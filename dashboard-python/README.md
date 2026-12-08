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
- Positions on the map are made up: the module's location is not used.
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
| `views.py` | Builds the data for each screen |
| `settings.py` | Reads and writes `.env` |
| `static/` | The screens |
| `config.json` | Mode, fixed messages, thresholds, registration time |

## Meshtastic mode

`"mode": "meshtastic"` uses signed binary packets (`packets.py`) and `meshtastic_bridge.py`.
Add the real nodes to `"nodes"` in `config.json` first (`id`, `number`, `name`, `area`, `x`, `y`).
