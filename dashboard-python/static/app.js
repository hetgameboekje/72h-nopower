// Digital Lighthouse – dashboard coördinatiepunt.
// Eén klein script zonder framework of CDN: werkt volledig offline (NFR01).
// De API doet het rekenwerk; dit script toont alleen en stuurt acties terug.
'use strict';

const $app = document.getElementById('app');
const ui = {
  layers: { status: true, heat: true, alerts: true },
  filter: 'open',
  selAlert: null,
  tpl: 3, mode: 'alle', areas: new Set(), nodes: new Set(), freeText: '',
  pulse: new Set()
};
let cache = { overview: null, messages: null, node: null, audit: null };

// ---------- hulpfuncties ----------
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hm = t => t ? new Date(t).toLocaleTimeString('nl-NL', { hour: '2-digit', minute: '2-digit' }) : '–';
const ago = t => {
  if (!t) return 'nog nooit';
  const s = Math.max(0, (Date.now() - new Date(t)) / 1000);
  if (s < 60) return `${Math.round(s)} s geleden`;
  if (s < 3600) return `${Math.round(s / 60)} min geleden`;
  return `${Math.floor(s / 3600)} u ${Math.round((s % 3600) / 60)} min geleden`;
};
const user = () => { const [name, role] = document.getElementById('user').value.split('|'); return { name, role }; };
const role = () => user().role;

async function api(path, opts = {}) {
  const u = user();
  const res = await fetch('/api/' + path, {
    ...opts,
    headers: { 'Content-Type': 'application/json', 'X-Actor': u.name, 'X-Role': u.role, ...(opts.headers || {}) }
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).error || msg; } catch { }
    throw new Error(msg);
  }
  return res.status === 204 || res.status === 202 ? null : res.json().catch(() => null);
}

function toast(text, err = false) {
  const el = document.createElement('div');
  el.textContent = text; if (err) el.className = 'err';
  document.getElementById('toast').appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

const icons = {
  house: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
  home: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M12 13v4M10 15h4"/>',
  water: '<path d="M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z"/>',
  bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
  alert: '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18v.01"/>',
  text: '<path d="M4 6h16M4 12h16M4 18h10"/>'
};
const icon = (name, size = 40) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="#111" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.text}</svg>`;

const isMesh = () => cache.overview?.mode === 'MeshCore';

// ---------- header ----------
function renderHeader(o) {
  if (!o) return;
  const start = o.outageStartedAt ? new Date(o.outageStartedAt) : null;
  if (start) {
    const m = Math.floor((Date.now() - start) / 60000);
    document.getElementById('tplus').textContent = `T+ ${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')} sinds uitval`;
  }
  const gw = document.getElementById('gateway');
  const age = o.lastPacketAt ? (Date.now() - new Date(o.lastPacketAt)) / 1000 : null;
  gw.textContent = age === null ? 'Gateway · wacht op eerste pakket' : `Gateway actief · laatste pakket ${age < 60 ? Math.round(age) + ' s' : Math.round(age / 60) + ' min'}`;
  gw.className = 'chip ' + (age !== null && age < 120 ? 'live' : 'stale');
  document.getElementById('mode').textContent = o.mode === 'Simulator' ? 'Simulator · voorbeelddata' : o.radioOk ? `${o.mode} · live` : o.radio ? `${o.mode}: ${o.radio}` : `${o.mode} · live`;
}

// ---------- Overzicht ----------
const places = [['Best', 22, 17], ['Son', 44, 8], ['Eindhoven', 33, 30], ['Nuenen', 58, 24], ['Veldhoven', 17, 62], ['Geldrop', 59, 67],
  ['Mierlo', 69, 62], ['Helmond', 78, 52], ['Deurne', 86, 30], ['Waalre', 27, 72], ['Valkenswaard', 41, 89]];
const heatSize = { hoog: [240, .55], midden: [160, .38], laag: [90, .2] };

function viewOverview(o) {
  const k = o.kpis;
  const L = ui.layers;
  const toggle = (key, label) => `<button class="btn" aria-pressed="${L[key]}" data-layer="${key}">${label}</button>`;
  return `
  <section class="kpis" aria-label="Kerncijfers">
    <div class="card kpi"><div class="label">Palen online</div><div class="value">${k.online}<small> / ${k.total}</small></div><div class="sub">${esc(k.onlineSub)}</div></div>
    <div class="card kpi"><div class="label">Accu onder 25%</div><div class="value" style="color:var(--amber)">${k.lowBattery}</div><div class="sub">${esc(k.lowBatterySub)}</div></div>
    <div class="card kpi"><div class="label">Open meldingen</div><div class="value" style="color:var(--red)">${k.openAlerts}</div><div class="sub">${esc(k.openAlertsSub)}</div></div>
    <div class="card kpi"><div class="label">Laatste bericht naar palen${isMesh() ? '' : ' (bevestigd)'}</div><div class="value">${esc(k.lastMessage).replace(' / ', '<small> / ') + (k.lastMessage.includes('/') ? '</small>' : '')}</div><div class="sub">${esc(k.lastMessageSub)}</div></div>
  </section>
  <div class="row">
    <section class="card" aria-label="Kaart" style="flex: 999 1 640px">
      <div class="head">
        <h2>Situatiebeeld</h2><span class="muted" style="font-size:13px">offline kaart · ${isMesh() ? 'posities van modules zijn niet echt' : 'geen internet nodig'}</span>
        <div class="right" role="group" aria-label="Kaartlagen">${toggle('status', 'Status palen')}${toggle('heat', 'Drukte (heatmap)')}${toggle('alerts', 'Meldingen')}</div>
      </div>
      <div class="map">
        <div class="road" style="left:6%;top:50%;width:92%;height:3px;transform:rotate(-4deg)"></div>
        <div class="road" style="left:40%;top:4%;width:3px;height:92%;transform:rotate(8deg)"></div>
        <div class="road" style="left:52%;top:20%;width:3px;height:70%;transform:rotate(-30deg)"></div>
        ${L.heat ? o.nodes.filter(n => heatSize[n.crowdLevel]).map(n => {
          const s = heatSize[n.crowdLevel];
          return `<div class="heat" style="left:${n.x}%;top:${n.y}%;width:${s[0]}px;height:${s[0]}px;background:radial-gradient(circle, rgba(255,122,89,${s[1]}) 0%, rgba(245,178,61,${(s[1] * .45).toFixed(2)}) 45%, rgba(245,178,61,0) 70%)"></div>`;
        }).join('') : ''}
        ${places.map(p => `<div class="place" style="left:${p[1]}%;top:${p[2]}%">${p[0]}</div>`).join('')}
        <div class="cp"><i></i><span>Coördinatiepunt</span></div>
        ${L.status ? o.nodes.map(n => `
          <a class="node" href="#/paal/${n.id}" style="left:${n.x}%;top:${n.y}%"
             aria-label="${esc(`${n.id} ${n.name}, ${n.healthText}${n.battery != null && n.health !== 'off' ? ', accu ' + n.battery + '%' : ''}`)}"
             title="${esc(`${n.id} ${n.name} · ${n.healthText}${n.battery != null ? ' · accu ' + n.battery + '%' : ''} · drukte ${n.crowd} · ${ago(n.lastSeen)}`)}">
            <span class="dot ${n.health}${ui.pulse.has(n.id) ? ' pulse' : ''}"></span><span class="lbl">${n.id}</span>
          </a>`).join('') : ''}
        ${L.alerts ? o.nodes.filter(n => n.openAlerts > 0).map(n => `<div class="abadge" style="left:${n.x}%;top:${n.y}%" aria-label="${n.openAlerts} open meldingen bij ${n.id}">${n.openAlerts}</div>`).join('') : ''}
        <div class="legend">
          <div><span class="dot ok"></span>Online</div>
          <div><span class="dot warn"></span>Accu laag (&lt; 25%)</div>
          <div><span class="dot off"></span>Geen contact</div>
          <div><span style="width:16px;height:12px;border-radius:6px;background:var(--red)"></span>Open melding</div>
        </div>
      </div>
    </section>
    <aside class="card stack" aria-label="Aandacht nodig" style="flex:1 1 320px">
      <h2>Aandacht nodig</h2>
      <div class="stack scrolls">
      ${o.attention.length ? o.attention.map(a => `
        <a class="att" href="${a.link}"><span class="bar ${a.kind}"></span>
          <span><b>${esc(a.title)}</b><span class="w">${esc(a.where)}</span><br><span class="m">${esc(a.meta)}</span></span></a>`).join('')
        : '<div class="empty">Niets dat nu aandacht vraagt.</div>'}
      </div>
      <a class="btn big" href="#/berichten" style="justify-content:center">Naar berichtencentrum</a>
    </aside>
  </div>`;
}

// ---------- Berichten ----------
function viewMessages(d) {
  const alerts = d.alerts.filter(a => ui.filter === 'alles' || a.status !== 'Afgehandeld');
  if (ui.selAlert == null || !d.alerts.some(a => a.id === ui.selAlert)) ui.selAlert = alerts[0]?.id ?? null;
  const sel = d.alerts.find(a => a.id === ui.selAlert);
  const tpl = d.templates.find(t => t.id === ui.tpl) || d.templates[0];
  const isCoord = role() === 'Coordinator';
  let count = d.nodes.length;
  if (ui.mode === 'gebied') count = d.areas.filter(a => ui.areas.has(a.name)).reduce((t, a) => t + a.count, 0);
  if (ui.mode === 'paal') count = ui.nodes.size;
  const textBytes = tpl.freeText ? new TextEncoder().encode(ui.freeText).length : 0;
  const size = 10 + (ui.mode === 'alle' ? 0 : count) + 1 + textBytes + 8;
  const chip = (on, attrs, label, cls = '') => `<button class="btn ${cls}" aria-pressed="${on}" ${attrs}>${esc(label)}</button>`;
  const openCount = d.alerts.filter(a => a.status !== 'Afgehandeld').length;

  return `<div class="row">
  <section class="card stack" aria-label="Inkomend" style="flex:1 1 340px">
    <div class="head" style="margin:0"><h2>Inkomend</h2><span class="muted" style="font-size:13px">van palen en meldpagina’s</span></div>
    <div role="group" aria-label="Filter" class="nodepick">
      ${chip(ui.filter === 'open', 'data-filter="open"', `Open (${openCount})`)}${chip(ui.filter === 'alles', 'data-filter="alles"', `Alles (${d.alerts.length})`)}
    </div>
    <div class="stack scrolls">
    ${alerts.length ? alerts.map(a => `
      <button class="item" aria-pressed="${a.id === ui.selAlert}" data-alert="${a.id}">
        <span class="t"><b>${esc(a.title)}</b><span class="pill ${a.status}">${a.status}</span></span>
        <span class="soft" style="font-size:13px">${a.nodeId} ${esc(a.nodeName)}${a.count > 1 ? ` · ${a.count} meldingen` : ''}</span>
        ${a.text ? `<span>${esc(a.text)}</span>` : ''}
        <span class="muted small mono">${hm(a.receivedAt)} · ${a.text ? (a.hops ?? 0) + ' hops' : (a.route.length - 1) + ' hop' + (a.route.length === 2 ? '' : 's')}</span>
      </button>`).join('') : '<div class="empty">Geen open meldingen.</div>'}
    </div>
  </section>

  <section class="card stack" aria-label="Detail melding" style="flex:2 1 420px">
    ${sel ? `
    <div class="head" style="margin:0"><h1>${esc(sel.title)}</h1><span class="pill ${sel.status}" style="margin-left:0">${sel.status}</span></div>
    ${sel.text ? `<div class="preview">${esc(sel.text)}</div>` : ''}
    <dl class="grid">
      <div><dt>Paal</dt><dd><a href="#/paal/${sel.nodeId}">${sel.nodeId} ${esc(sel.nodeName)}</a></dd></div>
      <div><dt>Ontvangen</dt><dd class="mono">${hm(sel.receivedAt)} · ${ago(sel.receivedAt)}</dd></div>
      <div><dt>Bron</dt><dd>${esc(sel.source)}</dd></div>
      <div><dt>Handtekening</dt><dd style="color:#8CC0FF">${sel.text ? 'Niet per paal gecontroleerd' : 'Geldig · sleutel ' + sel.nodeId}</dd></div>
      <div><dt>Aantal meldingen op deze paal</dt><dd>${sel.count}</dd></div>
      <div><dt>Opgepakt door</dt><dd>${esc(sel.pickedUpBy || '–')}</dd></div>
      <div><dt>Signaal</dt><dd class="mono">${sel.rssi != null ? sel.rssi + ' dBm' : '–'} · SNR ${sel.snr != null ? String(sel.snr).replace('.', ',') + ' dB' : '–'}</dd></div>
      <div><dt>Pakketgrootte</dt><dd class="mono">${sel.text ? new TextEncoder().encode(sel.text).length + ' bytes tekst' : '22 bytes'}</dd></div>
    </dl>
    <div><div class="muted small" style="margin-bottom:8px">Route door het mesh-netwerk</div>
      <div class="route">${sel.route.map((r, i) => `<span>${esc(r)}</span>${i < sel.route.length - 1 ? '<em>→</em>' : ''}`).join('')}</div></div>
    <div><div class="muted small" style="margin-bottom:8px">Verloop</div>
      <ol class="log">${sel.log.map(l => `<li><span class="tm">${hm(l.at)}</span><span>${esc(l.text)}</span></li>`).join('')}</ol></div>
    <div class="actions">
      <button class="btn big primary" data-act="oppakken" ${sel.status !== 'Nieuw' ? 'disabled' : ''}>Ik pak dit op</button>
      <button class="btn big" data-act="afhandelen" ${sel.status === 'Afgehandeld' ? 'disabled' : ''}>Afhandelen</button>
      <button class="btn big" data-act="doorzetten" ${sel.status === 'Afgehandeld' ? 'disabled' : ''}>Doorzetten naar hulpdienst</button>
      <a href="#/paal/${sel.nodeId}" style="margin-left:auto">Bekijk paal</a>
    </div>` : '<div class="empty">Kies links een melding.</div>'}
  </section>

  <section aria-label="Bericht naar palen" class="stack" style="flex:1.4 1 380px">
    <div class="card stack">
      <h2>Nieuw bericht naar palen</h2>
      <div><div class="muted small" style="margin-bottom:8px">Vast bericht (sjabloon)</div>
        <div class="nodepick">${d.templates.map(t => chip(t.id === ui.tpl, `data-tpl="${t.id}"`, t.label)).join('')}</div></div>
      ${tpl.freeText ? `
        <div><label class="muted small" for="free">Eigen tekst (max. 180 bytes · ${textBytes} gebruikt)</label>
        <textarea id="free" maxlength="180" ${isCoord ? '' : 'disabled'} placeholder="${isCoord ? 'Typ het bericht…' : 'Alleen de rol coördinator mag een vrij bericht sturen'}">${esc(ui.freeText)}</textarea>
        <div class="muted small">Wordt niet automatisch vertaald of uitgesproken.</div></div>`
      : `<div class="preview"><div class="muted small" style="margin-bottom:6px">Tekst op de paal</div><b>${esc(tpl.title)}</b><br>${esc(tpl.text)}</div>`}
      <div><div class="muted small" style="margin-bottom:8px">Ontvangers</div>
        <div role="group" aria-label="Ontvangers" class="nodepick" style="margin-bottom:10px">
          ${chip(ui.mode === 'alle', 'data-mode="alle"', isMesh() ? 'Hele netwerk' : 'Alle palen')}${isMesh() ? '' : chip(ui.mode === 'gebied', 'data-mode="gebied"', 'Gebied')}${chip(ui.mode === 'paal', 'data-mode="paal"', 'Specifieke paal')}
        </div>
        ${ui.mode === 'gebied' ? `<div class="nodepick">${d.areas.map(a => chip(ui.areas.has(a.name), `data-area="${esc(a.name)}"`, `${a.name} (${a.count})`, 'pillchip')).join('')}</div>` : ''}
        ${ui.mode === 'paal' ? `<div class="nodepick">${d.nodes.map(n => chip(ui.nodes.has(n.id), `data-node="${n.id}" title="${esc(n.name + ' · ' + n.healthText)}"`, n.id, 'pillchip')).join('')}</div>` : ''}
      </div>
      <div class="facts">
        <div><div class="k">Talen</div><div class="v">${tpl.freeText || isMesh() ? 'NL (niet vertaald)' : 'NL · ' + Object.keys(tpl.translations).join(' · ')}</div></div>
        <div><div class="k">Toegankelijk</div><div class="v">${tpl.freeText || isMesh() ? 'Alleen tekst' : 'Pictogram · uitspreken · lichtsignaal'}</div></div>
        <div><div class="k">Grootte via LoRa</div><div class="v mono">${isMesh() ? new TextEncoder().encode(tpl.freeText ? ui.freeText : tpl.title + ': ' + tpl.text).length + ' bytes tekst' : size + ' bytes'}</div></div>
        <div><div class="k">${isMesh() ? 'Versleuteld met' : 'Ondertekend met'}</div><div class="v">${isMesh() ? 'Groepssleutel' : 'Sleutel coördinatiepunt'}</div></div>
      </div>
      <button class="btn send" id="send" ${(count === 0 && !(isMesh() && ui.mode === 'alle')) || (tpl.freeText && (!isCoord || !ui.freeText.trim())) ? 'disabled' : ''}>${isMesh() && ui.mode === 'alle' ? 'Versturen naar het netwerk' : `Versturen naar ${count} ${count === 1 ? 'paal' : 'palen'}`}</button>
    </div>
    <div class="card stack">
      <h2>Verzonden</h2>
      <div class="stack scrolls short">
      ${d.sent.length ? d.sent.map(s => {
        if (s.radio) return `<div class="sent"><div class="l"><span class="mono muted">${hm(s.sentAt)}</span><b>${esc(s.title)} (#${String(s.id).padStart(4, '0')})</b>
          <span style="margin-left:auto">${s.radio}</span></div><div class="muted small">${esc(s.targetLabel)} · door ${esc(s.sentBy)}</div></div>`;
        const pct = s.total ? Math.round(100 * s.acked / s.total) : 0;
        const done = s.acked === s.total;
        return `<div class="sent">
          <div class="l"><span class="mono muted">${hm(s.sentAt)}</span><b>${esc(s.title)} (#${String(s.id).padStart(4, '0')})</b>
            <span class="mono" style="margin-left:auto">${s.acked}/${s.total}</span></div>
          <div class="progress" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100" aria-label="Bevestigd"><div class="${done ? '' : 'part'}" style="width:${pct}%"></div></div>
          <div class="muted small">${esc(s.targetLabel)} · door ${esc(s.sentBy)} · ${done ? 'alle palen bevestigd' : s.timedOut ? 'niet bevestigd: ' + esc(s.missing.join(', ')) : 'wacht op bevestiging van ' + s.missing.length + ' palen…'}</div>
        </div>`;
      }).join('') : '<div class="empty">Nog geen berichten verstuurd.</div>'}
      </div>
    </div>
  </section></div>`;
}

// ---------- Paaldetail ----------
function viewNode(d, all) {
  const n = d.node;
  const pillCls = { ok: 'ok', warn: 'warn', off: 'off', unknown: 'off' }[n.health];
  const samples = d.samples;
  const bars = (vals, max, lowFn) => vals.map(v => `<div class="b${lowFn && lowFn(v.v) ? ' low' : ''}" style="height:${Math.max(2, 100 * v.v / max)}%" title="${esc(v.tip)}"></div>`).join('');
  const axis = samples.length ? `<div class="axis"><span>${hm(samples[0].at)}</span><span>${hm(samples[Math.floor(samples.length / 2)].at)}</span><span>${hm(samples[samples.length - 1].at)}</span></div>` : '';
  const maxCrowd = Math.max(10, ...samples.map(s => s.crowd));
  const showing = d.showing;
  return `
  <div class="head" style="margin:0; gap:14px">
    <a class="back" href="#/overzicht">← Terug naar overzicht</a>
    <label class="muted" style="margin-left:auto">Andere paal
      <select id="nodeSel" style="background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 8px;min-height:36px">
        ${all.map(o => `<option value="${o.id}" ${o.id === n.id ? 'selected' : ''}>${o.id} ${esc(o.name)} · ${o.healthText}</option>`).join('')}
      </select></label>
  </div>
  <div class="head" style="margin:0">
    <h1>${n.id}${n.name ? ' · ' + esc(n.name) : ''}</h1><span class="pill ${pillCls}" style="margin-left:0">${n.healthText}</span>
    <div class="right"><a class="btn big" href="#/berichten?paal=${n.id}">Bericht naar deze paal</a></div>
  </div>
  <section class="tiles" aria-label="Status">
    <div class="card tile"><div class="label">Accu</div><div class="value" style="color:${n.health === 'warn' ? 'var(--amber)' : 'inherit'}">${n.battery ?? '–'}%</div><div class="sub">${d.remaining ? d.remaining + ' resterend' : 'resterende tijd onbekend'}</div></div>
    <div class="card tile"><div class="label">Spanning</div><div class="value">${d.millivolt ? (d.millivolt / 1000).toFixed(2).replace('.', ',') + ' V' : '–'}</div><div class="sub">Li-ion · wisseldrempel 25%</div></div>
    <div class="card tile"><div class="label">Laatste contact</div><div class="value" style="font-size:20px">${ago(n.lastSeen)}</div><div class="sub">via ${esc(n.source || '–')} · leeftijd: ${n.age}</div></div>
    <div class="card tile"><div class="label">Drukte nu</div><div class="value">${n.crowd}</div><div class="sub">verbindingen · alleen een teller</div></div>
    <div class="card tile"><div class="label">Volgnummer</div><div class="value">${d.highestSequence}</div><div class="sub">${d.gaps.length ? `<span class="gaps">${d.gaps.length} ontbrekend → ophaallijst</span>` : 'geen gaten'}</div></div>
  </section>
  <div class="row">
    <div class="stack" style="flex:2 1 520px; gap:20px; min-width:0">
      <section class="card" aria-label="Accuverloop">
        <div class="head" style="margin-bottom:4px"><h2>Accu sinds uitval</h2><span class="muted small">% per heartbeat · stippellijn = wisseldrempel 25%</span></div>
        ${samples.length ? `<div class="chart"><div class="thr" style="bottom:25%"></div>${bars(samples.map(s => ({ v: s.battery, tip: `${hm(s.at)} · ${s.battery}%` })), 100, v => v < 25)}</div>${axis}` : '<div class="empty">Nog geen heartbeats ontvangen.</div>'}
      </section>
      <section class="card" aria-label="Drukte">
        <div class="head" style="margin-bottom:4px"><h2>Drukte bij de paal</h2><span class="muted small">verbindingen met meldpagina · geen MAC-adressen</span></div>
        ${samples.length ? `<div class="chart">${bars(samples.map(s => ({ v: s.crowd, tip: `${hm(s.at)} · ${s.crowd}` })), maxCrowd)}</div>${axis}` : '<div class="empty">Nog geen data.</div>'}
      </section>
      <section class="card" aria-label="Berichtenlog">
        <h2 style="margin-bottom:8px">Berichtenlog</h2>
        <div style="overflow-x:auto"><table><thead><tr><th>Tijd</th><th>Richting</th><th>Type</th><th>Inhoud</th><th>Status</th></tr></thead><tbody>
        ${d.log.map(l => `<tr><td class="mono">${hm(l.at)}</td><td>${l.direction === 'in' ? '← in' : '→ uit'}</td><td>${esc(l.type)}</td><td>${esc(l.body)}</td><td>${esc(l.status)}</td></tr>`).join('')}
        </tbody></table></div>
        ${d.gaps.length ? `<p class="muted small">Ontbrekende volgnummers (ophalen bij volgende accuwissel via GET): <span class="gaps">${d.gaps.join(', ')}</span></p>` : ''}
      </section>
    </div>
    <aside class="stack" style="flex:1 1 320px; gap:20px">
      <section class="card stack" aria-label="Wat de paal nu toont">
        <h2>Wat de paal nu toont</h2>
        ${showing ? `<div class="muted small">e-ink scherm · bericht #${String(d.showingId).padStart(4, '0')} · ${hm(d.showingAt)}</div>
        <div class="eink">
          <div class="ttl">${icon(showing.icon, 48)}<span>${esc(showing.title)}</span></div>
          <div class="tx">${esc(showing.text)}</div>
          <div class="tr">${Object.entries(showing.translations).map(([k, v]) => `<span ${k === 'AR' ? 'lang="ar" dir="rtl"' : ''}>${k} · ${esc(v)}</span>`).join('')}</div>
          <div class="ft"><span>Veiligheidsregio Brabant-Zuidoost</span><span>${hm(d.showingAt)}</span></div>
        </div>
        <div class="muted small">Handtekening bericht: geldig · bevestigd door paal</div>`
        : `<div class="empty">${isMesh() ? 'Een MeshCore-module meldt niet wat hij toont.' : 'Nog geen bericht bevestigd door deze paal. Stuur er een via Berichten.'}</div>`}
      </section>
      <section class="card stack" aria-label="Verbinding">
        <h2>Verbinding</h2>
        <div class="route">${d.route.length ? d.route.map((r, i) => `<span>${esc(r)}</span>${i < d.route.length - 1 ? '<em>→</em>' : ''}`).join('') : '<span>geen route</span>'}</div>
        <dl class="grid">
          <div><dt>Signaal (RSSI)</dt><dd class="mono">${d.rssi != null ? d.rssi + ' dBm' : '–'}</dd></div>
          <div><dt>SNR</dt><dd class="mono">${d.snr != null ? String(d.snr).replace('.', ',') + ' dB' : '–'}</dd></div>
          <div><dt>Hops</dt><dd class="mono">${d.hops ?? '–'}</dd></div>
          <div><dt>Gebied</dt><dd>${esc(n.area)}</dd></div>
        </dl>
      </section>
    </aside>
  </div>`;
}

// ---------- Logboek ----------
function viewAudit(list) {
  return `<section class="card">
    <div class="head"><h2>Audit log</h2><span class="muted small">elke verzending, statuswijziging en geweigerd pakket · niet te wijzigen via de UI</span>
      <div class="right"><a class="btn big" href="/api/export/audit.csv">Exporteer CSV</a></div></div>
    <div style="overflow-x:auto"><table><thead><tr><th>Tijd</th><th>Wie</th><th>Actie</th><th>Details</th></tr></thead><tbody>
    ${list.length ? list.map(a => `<tr><td class="mono">${new Date(a.at).toLocaleString('nl-NL')}</td><td>${esc(a.actor)}</td><td>${esc(a.action)}</td><td>${esc(a.details)}</td></tr>`).join('') : '<tr><td colspan="4" class="muted">Nog geen gebeurtenissen.</td></tr>'}
    </tbody></table></div></section>`;
}

// ---------- Instellingen ----------
function viewSettings(s) {
  const field = (id, label, value, extra = '') => `<label>${label}<input class="field" id="${id}" value="${esc(value)}" ${extra}></label>`;
  return `<section class="card stack narrow" id="settings">
    <div class="head"><h2>MeshCore-instellingen</h2><span class="muted small">${s.mode === 'meshcore' ? 'Module: ' + esc(s.status)
      : `Het dashboard staat in de stand "${esc(s.mode)}". Opslaan kan, verbinden gebeurt in de stand "meshcore".`}</span></div>
    <div class="preview small"><b>Opgeslagen in .env</b> · groep: ${esc(s.channel)} · poort: ${esc(s.port)} · naam: ${esc(s.username || '–')}
      · sleutel: ${s.hasPassword ? 'opgeslagen' + (s.keyHint ? ' (eindigt op ' + esc(s.keyHint) + ')' : '') : 'geen'} · regio: ${esc(s.region || 'geen')}</div>
    ${field('sLink', 'Nieuwe uitnodigingslink (alleen om van groep te wisselen)', '',
      'type="password" autocomplete="off" placeholder="meshcore://channel/add?…"')}
    <div class="form2">
      ${field('sPort', 'COM-poort', s.port, 'list="ports"')}
      ${field('sUser', 'Gebruikersnaam (leeg = niet wijzigen)', s.username)}
      ${field('sChannel', 'Groep (# = openbaar, anders privé)', s.channel)}
      ${field('sPass', 'Groepswachtwoord of sleutel (privégroep)', '',
        `type="password" autocomplete="new-password" placeholder="${s.hasPassword ? '•••••••• opgeslagen, leeg = houden' : ''}"`)}
      ${field('sRegion', 'Regio (bijv. #nl-nb; leeg = zonder)', s.region)}
      <button class="btn" id="clearRegion" ${s.region ? '' : 'disabled'}>Regio verwijderen</button>
    </div>
    <datalist id="ports">${s.ports.map(p => `<option value="${esc(p.port)}">${esc(p.name)}</option>`).join('')}</datalist>
    <button class="btn send" id="saveSettings">Opslaan en verbinden</button>
    <div id="sResult" class="small" style="word-break:break-all"></div>
  </section>`;
}

async function saveSettings(button) {
  const value = id => document.getElementById(id).value;
  let message;
  button.disabled = true; document.getElementById('sResult').textContent = 'Bezig…';
  try {
    const r = await api('settings', { method: 'POST', body: JSON.stringify({
      link: value('sLink'), region: value('sRegion'), port: value('sPort'), username: value('sUser'), channel: value('sChannel'), password: value('sPass') }) });
    message = r.status + (r.key ? ` · sleutel voor de andere apparaten: ${r.key}` : '');
  } catch (e) { message = 'Niet gelukt: ' + e.message; }
  forgetModule();                                         // the Module page must read again
  const saved = await api('settings');
  if (route().page !== 'instellingen') return toast(message);
  $app.innerHTML = viewSettings(saved);                   // show what is saved now
  document.getElementById('sResult').textContent = message;
}

// ---------- router ----------
function route() {
  const [path, query] = (location.hash || '#/overzicht').slice(2).split('?');
  const parts = path.split('/');
  return { page: parts[0] || 'overzicht', id: parts[1] && decodeURIComponent(parts[1]), query: new URLSearchParams(query || '') };
}

let loading = false, pending = false;
async function render() {
  if (loading) { pending = true; return; }
  loading = true;
  try {
    const r = route();
    document.querySelectorAll('nav a').forEach(a => a.toggleAttribute('aria-current', a.dataset.nav === r.page) || a.setAttribute('aria-current', a.dataset.nav === r.page ? 'page' : ''));
    document.querySelectorAll('nav a').forEach(a => { if (a.dataset.nav !== r.page) a.removeAttribute('aria-current'); });
    cache.overview = await api('overview');
    renderHeader(cache.overview);
    const focusId = document.activeElement?.id, caret = document.activeElement?.selectionStart;
    const scrolled = $app.dataset.page === r.page ? [...$app.querySelectorAll('.scrolls')].map(e => e.scrollTop) : [];
    if (r.page === 'overzicht') $app.innerHTML = viewOverview(cache.overview);
    else if (r.page === 'berichten') {
      if (r.id) ui.selAlert = Number(r.id);
      if (r.query.get('paal')) { ui.mode = 'paal'; ui.nodes = new Set([r.query.get('paal')]); history.replaceState(null, '', '#/berichten'); }
      cache.messages = await api('messages');
      $app.innerHTML = viewMessages(cache.messages);
    } else if (r.page === 'paal') {
      const known = cache.overview.nodes;
      const id = (known.find(n => n.id === r.id) || known[0])?.id;
      if (!id) $app.innerHTML = '<div class="card empty">Nog geen paal gehoord. Een module verschijnt zodra hij iets in de groep stuurt.</div>';
      else {
        cache.node = await api('nodes/' + encodeURIComponent(id));
        $app.innerHTML = viewNode(cache.node, known);
      }
    } else if (r.page === 'logboek') {
      $app.innerHTML = viewAudit(await api('audit'));
    } else if (r.page === 'module') {
      if (!document.getElementById('module')) showModule();      // not awaited: other pages stay usable
    } else if (r.page === 'instellingen') {
      // draw once: a redraw would wipe what is being typed
      if (!document.getElementById('settings')) {
        const settings = await api('settings');
        if (route().page === 'instellingen') $app.innerHTML = viewSettings(settings);
      }
    }
    if (focusId) { const el = document.getElementById(focusId); if (el) { el.focus(); if (caret != null && el.setSelectionRange) el.setSelectionRange(caret, caret); } }
    $app.querySelectorAll('.scrolls').forEach((e, i) => { e.scrollTop = scrolled[i] || 0; });
    $app.dataset.page = r.page;
    ui.pulse.clear();
  } catch (e) {
    $app.innerHTML = `<div class="card empty">${e instanceof TypeError
      ? 'Het dashboard draait niet meer. Start start.bat opnieuw. De oorzaak staat in data/dashboard.log.'
      : 'Fout: ' + esc(e.message)}</div>`;
  } finally {
    loading = false;
    if (pending) { pending = false; setTimeout(render, 50); }
  }
}

// ---------- acties ----------
$app.addEventListener('click', async ev => {
  const b = ev.target.closest('button'); if (!b || b.disabled) return;
  const ds = b.dataset;
  if (ds.layer) { ui.layers[ds.layer] = !ui.layers[ds.layer]; return render(); }
  if (ds.filter) { ui.filter = ds.filter; return render(); }
  if (ds.alert) { ui.selAlert = Number(ds.alert); return render(); }
  if (ds.tpl) { ui.tpl = Number(ds.tpl); return render(); }
  if (ds.mode) { ui.mode = ds.mode; return render(); }
  if (ds.area) { ui.areas.has(ds.area) ? ui.areas.delete(ds.area) : ui.areas.add(ds.area); return render(); }
  if (ds.node) { ui.nodes.has(ds.node) ? ui.nodes.delete(ds.node) : ui.nodes.add(ds.node); return render(); }
  if (ds.act) {
    try { await api(`alerts/${ui.selAlert}/${ds.act}`, { method: 'POST' }); toast(`Melding ${ds.act === 'oppakken' ? 'opgepakt' : ds.act === 'afhandelen' ? 'afgehandeld' : 'doorgezet'}`); }
    catch (e) { toast(e.message, true); }
    return render();
  }
  if (b.id === 'saveSettings') return saveSettings(b);
  if (b.id === 'clearRegion') {
    document.getElementById('sRegion').value = document.getElementById('sLink').value = '';
    return saveSettings(b);
  }
  if (b.id === 'send') {
    b.disabled = true;
    try {
      const res = await api('messages', { method: 'POST', body: JSON.stringify({
        templateId: ui.tpl, freeText: ui.freeText || null, mode: ui.mode, areas: [...ui.areas], nodeIds: [...ui.nodes] }) });
      toast(`Bericht #${String(res.id).padStart(4, '0')} ` + (isMesh() ? 'uitgezonden' : `verstuurd naar ${res.targets} palen · wacht op bevestiging`));
      ui.freeText = '';
    } catch (e) { toast(e.message, true); }
    return render();
  }
});
$app.addEventListener('input', ev => { if (ev.target.id === 'free') { ui.freeText = ev.target.value; clearTimeout(window._ft); window._ft = setTimeout(render, 400); } });
$app.addEventListener('change', ev => { if (ev.target.id === 'nodeSel') location.hash = '#/paal/' + ev.target.value; });
document.getElementById('user').addEventListener('change', render);
window.addEventListener('hashchange', render);

// ---------- live updates ----------
// Every 2 s: ask for the change counter and redraw only when something changed.
// Every 10 s: redraw anyway, so "x min geleden" and "geen contact" stay correct.
let version = null, lastDraw = Date.now();
const seen = {};
setInterval(async () => {
  if (document.hidden) return;
  try {
    const v = (await api('version')).version;
    if (v === version && Date.now() - lastDraw < 10000) return;
    version = v; lastDraw = Date.now();
    for (const n of (await api('overview')).nodes) {        // pulse the nodes that sent something
      if (seen[n.id] && seen[n.id] !== n.lastSeen) ui.pulse.add(n.id);
      seen[n.id] = n.lastSeen;
    }
  } catch { }                                               // server down: render() shows the error
  render();
}, 2000);
render();

// ---------- LoRa debugging in the browser console (F12) ----------
// Filter on "LoRa". Type loraStats() for the counters of the module.
let debugSeq = 0;
window.addEventListener('load', render);
setInterval(async () => {
  if (!isMesh()) return;
  try {
    for (const entry of (await api('debug?after=' + debugSeq)).entries) {
      const { seq, at, what, ...info } = entry;
      debugSeq = seq;
      const short = Object.entries(info).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(' → ') : v}`).join(' · ');
      console.log('%s', `[LoRa ${new Date(at).toLocaleTimeString('nl-NL')}] ${what.toUpperCase()}  ${short}`, info);
    }
  } catch { }
}, 2000);
window.loraStats = async () => console.table(await api('debug/stats'));
