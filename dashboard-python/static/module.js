// Page "Module": everything on the MeshCore radio, plus firmware backup and restore.
// Uses api(), esc(), toast() and $app from app.js. Names from the radio are always escaped.
'use strict';

// [setting, label, choices]
const MODULE_FIELDS = [
  ['name', 'Naam'],
  ['radio_freq', 'Frequentie (MHz)'],
  ['radio_bw', 'Bandbreedte (kHz)', [7.8, 10.4, 15.6, 20.8, 31.25, 41.7, 62.5, 125, 250, 500].map(v => [v, v])],
  ['radio_sf', 'Spreading factor (SF)', [5, 6, 7, 8, 9, 10, 11, 12].map(v => [v, v])],
  ['radio_cr', 'Coding rate (CR)', [5, 6, 7, 8].map(v => [v, v])],
  ['tx_power', 'Zendvermogen (dBm)'],
  ['adv_lat', 'Breedtegraad (0 = geen)'],
  ['adv_lon', 'Lengtegraad (0 = geen)'],
  ['default_region', 'Standaardregio van de module'],
  ['manual_add_contacts', 'Contacten toevoegen', [[0, 'automatisch'], [1, 'handmatig']]],
  ['adv_loc_policy', 'Locatie in advertentie', [[0, 'niet delen'], [1, 'GPS van de module'], [2, 'ingestelde positie']]],
  ['multi_acks', 'Extra bevestigingen (multi acks)'],
  ['path_hash_mode', 'Bytes per hop in de route', [[0, '1'], [1, '2'], [2, '3']]],
  ['telemetry_mode_base', 'Telemetrie: basis', [[0, 'weigeren'], [1, 'per contact'], [2, 'iedereen']]],
  ['telemetry_mode_loc', 'Telemetrie: locatie', [[0, 'weigeren'], [1, 'per contact'], [2, 'iedereen']]],
  ['telemetry_mode_env', 'Telemetrie: omgeving', [[0, 'weigeren'], [1, 'per contact'], [2, 'iedereen']]],
  ['rx_delay', 'Ontvangstvertraging (tuning)'],
  ['airtime_factor', 'Zendtijdfactor (tuning, ×1000)']
];

const moment_ = t => t ? new Date(t).toLocaleString('nl-NL') : '–';

function settingField([key, label, choices], value) {
  const input = choices
    ? `<select class="field" id="m_${key}">${(choices.some(c => c[0] == value) ? choices : [[value, value], ...choices])
        .map(([v, text]) => `<option value="${esc(v)}" ${v == value ? 'selected' : ''}>${esc(text)}</option>`).join('')}</select>`
    : `<input class="field" id="m_${key}" value="${esc(value)}">`;
  return `<div><label class="muted small" for="m_${key}">${label}</label>${input}</div>`;
}

function viewModule(m) {
  return `<div id="module" class="stack" style="gap:20px">
  <section class="card"><div class="head"><h2>Module</h2><div class="right">
      <button class="btn" data-m="refresh">Opnieuw uitlezen</button><button class="btn" data-m="time">Klok gelijkzetten</button>
      <button class="btn" data-m="advert">Advertentie (dichtbij)</button><button class="btn" data-m="advert" data-flood="1">Advertentie (netwerk)</button>
      <button class="btn" data-m="reboot" data-sure="Herstarten?">Herstarten</button></div></div>
    <dl class="grid">${Object.entries(m.info).map(([k, v]) => `<div><dt>${k}</dt><dd class="mono">${esc(v ?? '–')}</dd></div>`).join('')}</dl>
    <div class="small" id="mResult" style="margin-top:10px; word-break:break-all"></div></section>

  <section class="card stack"><h2>Radio en apparaat</h2>
    <div class="muted small">Alle modules die elkaar moeten horen, hebben dezelfde frequentie, bandbreedte, SF en CR nodig. Maximaal ${esc(m.maxTxPower)} dBm.</div>
    <div class="facts">${MODULE_FIELDS.map(f => settingField(f, m.settings[f[0]])).join('')}</div>
    ${Object.keys(m.customVars).length ? `<div class="muted small">Extra variabelen: ${Object.entries(m.customVars).map(([k, v]) => `${esc(k)}=${esc(v)}`).join(', ')}</div>` : ''}
    <button class="btn send" data-m="save">Wijzigingen opslaan op de module</button></section>

  <section class="card stack"><h2>Kanalen (${m.channels.length} van ${m.slots})</h2>
    <div style="overflow-x:auto"><table><thead><tr><th>Plek</th><th>Naam</th><th>Soort</th><th></th></tr></thead><tbody>
    ${m.channels.map(c => `<tr><td class="mono">${c.slot}</td><td><b>${esc(c.name)}</b>${c.active ? ' <span class="pill ok">dashboard</span>' : ''}</td>
      <td>${c.open ? 'openbaar' : 'privé'}</td><td>
        <button class="btn" data-m="channel-use" data-slot="${c.slot}" ${c.active ? 'disabled' : ''}>Gebruik in dashboard</button>
        <button class="btn" data-m="channel-link" data-slot="${c.slot}">Toon uitnodigingslink</button>
        <button class="btn" data-m="channel-remove" data-slot="${c.slot}" data-sure="Verwijderen?" ${c.active ? 'disabled' : ''}>Verwijderen</button></td></tr>`).join('')}
    </tbody></table></div>
    <div class="facts">
      <div><label class="muted small" for="cLink">Uitnodigingslink…</label><input class="field" id="cLink" type="password" autocomplete="off" placeholder="meshcore://channel/add?…"></div>
      <div></div>
      <div><label class="muted small" for="cName">…of naam (# = openbaar)</label><input class="field" id="cName"></div>
      <div><label class="muted small" for="cKey">Sleutel of wachtwoord (privé)</label><input class="field" id="cKey" type="password" autocomplete="new-password"></div>
    </div>
    <button class="btn big" data-m="channel-add">Kanaal toevoegen</button></section>

  <section class="card"><h2>Contacten (${m.contacts.length})</h2>
    ${m.contacts.length ? `<div style="overflow-x:auto"><table><thead><tr><th>Naam</th><th>Sleutel</th><th>Laatste advertentie</th><th></th></tr></thead><tbody>
    ${m.contacts.map(c => `<tr><td>${esc(c.name)}</td><td class="mono">${esc(c.key.slice(0, 12))}…</td><td>${moment_(c.lastAdvert)}</td>
      <td><button class="btn" data-m="contact-remove" data-key="${esc(c.key)}" data-sure="Verwijderen?">Verwijderen</button></td></tr>`).join('')}
    </tbody></table></div>` : '<div class="empty">De module kent nog geen contacten.</div>'}</section>

  <section class="card stack"><h2>Firmware</h2>
    <div class="muted small">Een back-up is de hele module zoals hij nu is: firmware, instellingen én sleutels. Houd het bestand privé.
      Terugzetten kan alleen op dezelfde module. Sluit het dashboard niet en trek de kabel niet los terwijl dit loopt.</div>
    <div id="firmware"></div></section>
  </div>`;
}

let firmwareShown = '';
function viewFirmware(f) {
  return `<div class="preview mono small">${esc(f.status)}</div>
    <button class="btn big" data-m="backup" ${f.busy ? 'disabled' : ''}>Back-up maken van de huidige firmware</button>
    ${f.backups.length ? `
      <label class="muted small" for="fwFile">Back-up</label>
      <select class="field" id="fwFile">${f.backups.map(b => `<option value="${esc(b.file)}">${moment_(b.made)} · ${esc(b.model)} · ${esc(b.version)} · ${Math.round(b.size / 1048576)} MB</option>`).join('')}</select>
      <label class="muted small" for="fwConfirm">Typ FLASH om te bevestigen (overschrijft alles op de module)</label>
      <input class="field" id="fwConfirm" autocomplete="off">
      <button class="btn send" data-m="restore" ${f.busy ? 'disabled' : ''}>Deze back-up terugflashen</button>` : '<div class="empty">Nog geen back-up.</div>'}`;
}

async function refreshFirmware() {
  const box = document.getElementById('firmware');
  if (!box) { firmwareShown = ''; return; }
  const f = await api('firmware');
  const state = JSON.stringify(f);
  if (state !== firmwareShown || !box.innerHTML) { box.innerHTML = viewFirmware(f); firmwareShown = state; }
}

async function showModule(message = '') {
  try {
    const m = await api('module');
    if (route().page !== 'module') return;
    $app.innerHTML = viewModule(m);
    document.getElementById('mResult').textContent = message;
  } catch (e) {
    if (route().page !== 'module') return;
    // still offer the firmware part: it is what helps when the module does not answer
    $app.innerHTML = `<div id="module" class="stack"><div class="card empty">Module niet uit te lezen: ${esc(e.message)}</div>
      <button class="btn big" data-m="refresh">Opnieuw proberen</button><section class="card stack"><h2>Firmware</h2><div id="firmware"></div></section></div>`;
  }
  refreshFirmware().catch(() => { });
}

const post = (path, data = {}) => api(path, { method: 'POST', body: JSON.stringify(data) });

$app.addEventListener('click', async ev => {
  const b = ev.target.closest('button[data-m]');
  if (!b || b.disabled) return;
  if (b.dataset.sure && b.textContent !== b.dataset.sure) {        // risky buttons: click twice
    const label = b.textContent;
    b.textContent = b.dataset.sure;
    setTimeout(() => { b.textContent = label; }, 4000);
    return;
  }
  const action = b.dataset.m, value = id => document.getElementById(id)?.value ?? '';
  const result = document.getElementById('mResult');
  b.disabled = true;
  try {
    if (action === 'refresh') return await showModule();
    if (action === 'backup' || action === 'restore') {
      await post('firmware/' + action, { file: value('fwFile'), confirm: value('fwConfirm') });
      return await refreshFirmware();
    }
    if (action === 'channel-link') { result.textContent = (await post('module/channel-link', { slot: b.dataset.slot })).message; result.scrollIntoView(); return; }
    if (result) result.textContent = 'Bezig…';
    const data = action === 'save' ? Object.fromEntries(MODULE_FIELDS.map(f => [f[0], value('m_' + f[0])]))
      : action === 'channel-add' ? { link: value('cLink'), name: value('cName'), password: value('cKey') }
      : { slot: b.dataset.slot, key: b.dataset.key, flood: !!b.dataset.flood };
    const message = (await post('module/' + action, data)).message;
    toast(message);
    await showModule(message);
  } catch (e) { toast(e.message, true); if (result) result.textContent = e.message; }
  finally { b.disabled = false; }
});

setInterval(() => refreshFirmware().catch(() => { }), 2000);
