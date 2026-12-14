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
  return `<label>${label}${input}</label>`;
}

function viewModule(m) {
  return `<div id="module" class="cols">
  <div class="stack">
  <section class="card"><div class="head"><h2>Module</h2><div class="right">
      <button class="btn" data-m="refresh" title="Alles opnieuw van de module lezen">Uitlezen</button><button class="btn" data-m="time">Klok gelijkzetten</button>
      <button class="btn" data-m="advert" title="Advertentie alleen naar apparaten in de buurt">Advert dichtbij</button>
      <button class="btn" data-m="advert" data-flood="1" title="Advertentie door het hele netwerk">Advert netwerk</button>
      <button class="btn" data-m="reboot" data-sure="Zeker weten?">Herstarten</button></div></div>
    <dl class="info">${Object.entries(m.info).map(([k, v]) => `<div><dt>${k}</dt><dd class="mono">${esc(v ?? '–')}</dd></div>`).join('')}</dl>
    <div class="small result" id="mResult"></div></section>

  <section class="card stack"><div class="head"><h2>Radio en apparaat</h2>
      <span class="muted small">Frequentie, bandbreedte, SF en CR moeten overal gelijk zijn · max. ${esc(m.maxTxPower)} dBm</span></div>
    <div class="form3">${MODULE_FIELDS.map(f => settingField(f, m.settings[f[0]])).join('')}</div>
    ${Object.keys(m.customVars).length ? `<div class="muted small">Extra variabelen: ${Object.entries(m.customVars).map(([k, v]) => `${esc(k)}=${esc(v)}`).join(', ')}</div>` : ''}
    <button class="btn send" data-m="save">Wijzigingen opslaan op de module</button></section>
  </div>

  <div class="stack">
  <section class="card stack"><h2>Kanalen (${m.channels.length} van ${m.slots})</h2>
    <div class="scroll"><table><tbody>
    ${m.channels.map(c => `<tr><td class="mono muted">${c.slot}</td><td><b>${esc(c.name)}</b>${c.active ? ' <span class="pill ok">dashboard</span>' : ''}
        <div class="muted small">${c.open ? 'openbaar' : 'privé'}</div></td><td class="buttons">
        <button class="btn" data-m="channel-use" data-slot="${c.slot}" ${c.active ? 'disabled' : ''}>Gebruik</button>
        <button class="btn" data-m="channel-link" data-slot="${c.slot}">Link</button>
        <button class="btn" data-m="channel-remove" data-slot="${c.slot}" data-sure="Zeker?" ${c.active ? 'disabled' : ''}>Wis</button></td></tr>`).join('')}
    </tbody></table></div>
    <input class="field" id="cLink" type="password" autocomplete="off" aria-label="Uitnodigingslink" placeholder="Uitnodigingslink: meshcore://channel/add?…">
    <div class="line"><input class="field" id="cName" aria-label="Kanaalnaam" placeholder="…of naam (# = openbaar)">
      <input class="field" id="cKey" type="password" autocomplete="new-password" aria-label="Sleutel of wachtwoord" placeholder="sleutel (privé)">
      <button class="btn" data-m="channel-add">Toevoegen</button></div></section>

  <section class="card stack"><h2>Contacten (${m.contacts.length})</h2>
    ${m.contacts.length ? `<div class="scroll"><table><tbody>
    ${m.contacts.map(c => `<tr><td>${esc(c.name)}<div class="muted small mono">${esc(c.key.slice(0, 12))}… · ${moment_(c.lastAdvert)}</div></td>
      <td class="buttons"><button class="btn" data-m="contact-remove" data-key="${esc(c.key)}" data-sure="Zeker?">Wis</button></td></tr>`).join('')}
    </tbody></table></div>` : '<div class="muted small">De module kent nog geen contacten.</div>'}</section>

  <section class="card stack"><h2>Firmware</h2>
    <div class="muted small">Een back-up is de hele module: firmware, instellingen én sleutels. Houd hem privé. Terugzetten kan alleen op
      dezelfde module. Sluit niets af en trek de kabel niet los terwijl dit loopt.</div>
    <div id="firmware" class="stack"></div></section>
  </div></div>`;
}

let firmwareShown = '';
const flash = { group: 'dashboard' };                  // what was typed in the flash form; survives a redraw

function flashForm(f) {
  const v = (key, fallback = '') => esc(flash[key] ?? fallback);
  const input = (key, label, extra = '', fallback = '') =>
    `<label class="small muted">${label}<input class="field" data-ff="${key}" value="${v(key, fallback)}" ${extra}></label>`;
  const other = flash.group === 'other';
  const hasImage = !!(flash.image && f.images.includes(flash.image));
  return `<details class="stack" ${flash.open ? 'open' : ''} id="flashBox"><summary><b>Nieuwe module klaarzetten</b>
      <span class="muted small"> · groep, naam, regio en plek instellen, met of zonder nieuwe firmware</span></summary>
    <div class="stack" style="margin-top:8px">
    <label class="small muted">Firmware
      <select class="field" data-ff="image"><option value="">Niet flashen, alleen instellingen toepassen</option>
        ${f.images.map(i => `<option value="${esc(i)}" ${flash.image === i ? 'selected' : ''}>${esc(i)}</option>`).join('')}</select></label>
    ${f.images.length ? '' : `<div class="muted small">Zet een <span class="mono">…-merged.bin</span> van flasher.meshcore.co.uk in de map <span class="mono">firmware/</span> om te kunnen flashen.</div>`}
    <label class="small inline"><input type="checkbox" data-ff="erase" ${flash.erase ? 'checked' : ''} ${hasImage ? '' : 'disabled'}> Eerst alles wissen (ook de sleutels van die module)</label>

    <div class="small muted">Groep</div>
    <label class="small inline"><input type="radio" name="ffgroup" data-ff="group" value="dashboard" ${other ? '' : 'checked'}>
      Dezelfde groep als het dashboard: <b>${esc(f.group.name)}</b> (${f.group.private ? 'privé, sleutel uit het dashboard' : 'openbaar'})</label>
    <label class="small inline"><input type="radio" name="ffgroup" data-ff="group" value="other" ${other ? 'checked' : ''}> Een andere groep</label>
    <input class="field" type="password" autocomplete="off" data-ff="link" data-other value="${v('link')}" ${other ? '' : 'disabled'} aria-label="Uitnodigingslink" placeholder="Uitnodigingslink: meshcore://channel/add?…">
    <div class="line"><input class="field" data-ff="channel" data-other value="${v('channel')}" ${other ? '' : 'disabled'} aria-label="Groepsnaam" placeholder="…of naam (# = openbaar)">
      <input class="field" type="password" autocomplete="new-password" data-ff="password" data-other value="${v('password')}" ${other ? '' : 'disabled'} aria-label="Sleutel" placeholder="sleutel (privé)"></div>

    <div class="form2">
      ${input('name', 'Naam van de paal (zo zie je hem op het dashboard)', 'maxlength="31"', f.nextName)}
      ${input('region', 'Regio (bijv. #nl-nb, leeg = zonder)', '', f.group.region)}
    </div>
    <div class="small muted">Radio (leeg = zoals de firmware het heeft)</div>
    <div class="form3">${input('radio_freq', 'Frequentie (MHz)')}${input('radio_bw', 'Bandbreedte (kHz)')}${input('radio_sf', 'SF')}${input('radio_cr', 'CR')}${input('tx_power', 'Vermogen (dBm)')}</div>
    <div class="small muted">Plek en notities (bewaard onder het MAC-adres van de module)</div>
    ${input('location', 'Geplande locatie', 'maxlength="80" placeholder="bijv. Woensel, Eindhoven"')}
    <div class="form2">${input('lat', 'Breedtegraad (gepland, mag leeg)', 'inputmode="decimal"')}${input('lon', 'Lengtegraad (gepland, mag leeg)', 'inputmode="decimal"')}</div>
    <label class="small muted">Notities<textarea data-ff="notes" maxlength="500" style="min-height:50px">${v('notes')}</textarea></label>
    <div class="line"><input class="field" data-ff="confirm" value="${v('confirm')}" autocomplete="off" aria-label="Typ FLASH om te bevestigen" placeholder="${hasImage ? 'Typ FLASH om te flashen' : 'Alleen nodig bij flashen'}">
      <button class="btn send" style="width:auto;padding:0 16px" data-m="flash" ${f.busy ? 'disabled' : ''}>${hasImage ? 'Flashen en klaarzetten' : 'Instellingen toepassen'}</button></div>
    <div class="muted small">Hang de nieuwe module aan de USB-poort van het dashboard. Daarna wordt het dashboard losgekoppeld,
      zodat deze module niet met jouw eigen instellingen overschreven wordt. Steek je eigen module terug en kies <b>Opnieuw verbinden</b>.</div>
    </div></details>`;
}

function viewFirmware(f) {
  return `<div class="line"><span class="mono small grow">${esc(f.status)}</span>
      <button class="btn" data-m="reconnect" ${f.busy ? 'disabled' : ''} title="Verbinden met de module van het dashboard (instellingen)">Opnieuw verbinden</button>
      <button class="btn" data-m="backup" ${f.busy ? 'disabled' : ''}>Back-up maken</button></div>
    ${f.backups.length ? `
      <select class="field" id="fwFile" aria-label="Back-up">${f.backups.map(b => `<option value="${esc(b.file)}">${moment_(b.made)} · ${esc(b.model)} · ${esc(b.version)} · ${Math.round(b.size / 1048576)} MB</option>`).join('')}</select>
      <div class="line"><input class="field" id="fwConfirm" autocomplete="off" aria-label="Typ FLASH om te bevestigen" placeholder="Typ FLASH om alles te overschrijven">
        <button class="btn danger" data-m="restore" ${f.busy ? 'disabled' : ''}>Terugflashen</button></div>` : '<div class="muted small">Nog geen back-up.</div>'}
    ${flashForm(f)}`;
}

// keep what is typed in the flash form, and switch the "other group" fields on and off
$app.addEventListener('input', ev => {
  const key = ev.target.dataset?.ff;
  if (key && ev.target.type !== 'radio') flash[key] = ev.target.type === 'checkbox' ? ev.target.checked : ev.target.value;
});
$app.addEventListener('change', ev => {
  const key = ev.target.dataset?.ff;
  if (!key) return;
  if (key === 'group') {
    flash.group = ev.target.value;
    $app.querySelectorAll('[data-other]').forEach(el => { el.disabled = flash.group !== 'other'; });
  }
  if (key === 'image') {                                   // the erase option and the button text depend on it
    flash.image = ev.target.value; firmwareShown = ''; refreshFirmware().catch(() => { });
  }
});
$app.addEventListener('toggle', ev => { if (ev.target.id === 'flashBox') flash.open = ev.target.open; }, true);

async function refreshFirmware() {
  const box = document.getElementById('firmware');
  if (!box) { firmwareShown = ''; return; }
  const f = await api('firmware');
  const state = JSON.stringify(f);
  if (state !== firmwareShown || !box.innerHTML) { box.innerHTML = viewFirmware(f); firmwareShown = state; }
}

// The module is read once and then remembered, so switching pages is instant and does not keep the radio busy.
let moduleData = null, moduleRead = null;
function forgetModule() { moduleData = null; }

async function showModule(message = '', fresh = false) {
  if (fresh) forgetModule();
  if (!moduleData && !document.getElementById('module'))
    $app.innerHTML = '<div id="module" class="card empty">Module uitlezen…</div>';
  try {
    if (!moduleData) {
      moduleRead = moduleRead || api('module').finally(() => { moduleRead = null; });   // never two reads at once
      moduleData = await moduleRead;
    }
    if (route().page !== 'module') return;
    $app.innerHTML = viewModule(moduleData);
    document.getElementById('mResult').textContent = message;
  } catch (e) {
    if (route().page !== 'module') return;
    // still offer the firmware part: it is what helps when the module does not answer
    $app.innerHTML = `<div id="module" class="stack narrow"><div class="card empty">Module niet uit te lezen: ${esc(e.message)}</div>
      <button class="btn" data-m="refresh">Opnieuw proberen</button><section class="card stack"><h2>Firmware</h2><div id="firmware" class="stack"></div></section></div>`;
  }
  firmwareShown = '';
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
    if (action === 'refresh') return await showModule('', true);
    if (action === 'flash') {
      const form = {};                                     // read the screen, so suggested values (name, region) are included
      $app.querySelectorAll('[data-ff]').forEach(el => {
        if (el.type === 'radio') { if (el.checked) form[el.dataset.ff] = el.value; }
        else form[el.dataset.ff] = el.type === 'checkbox' ? el.checked : el.value;
      });
      await post('firmware/flash', form);
      flash.confirm = '';
      return await refreshFirmware();
    }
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
    await showModule(message, true);
  } catch (e) { toast(e.message, true); if (result) result.textContent = e.message; }
  finally { b.disabled = false; }
});

let wasBusy = false;
setInterval(async () => {
  try {
    await refreshFirmware();
    const busy = !!document.querySelector('[data-m=backup]:disabled');
    if (wasBusy && !busy) forgetModule();            // after flashing the module may differ
    wasBusy = busy;
  } catch { }
}, 2000);
