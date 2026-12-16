// Rofl2Macro : charge un replay (ou un identifiant de partie) puis anime les déplacements sur la carte.
(() => {
  const $ = id => document.getElementById(id);
  const MAP_SIZE = 14820;               // les coordonnées du jeu vont de 0 à ~14820 (y vers le haut)
  const TRAIL_MS = 3 * 60 * 1000;
  const EVENT_MS = 20 * 1000;
  const BASE = { 100: [560, 560], 200: [14260, 14260] };      // fontaines (coordonnées du jeu)
  const SLOT = [[0, 0], [420, 0], [0, 420], [420, 420], [210, 210]];  // décalage pour ne pas empiler les 5 icônes
  const TRAIL_STEP = 4000;
  const RECALL_COLOR = '#9be7ff';
  const TEAM_COLOR = { 100: '#4aa3ff', 200: '#ff6b6b' };
  const ROLE_ORDER = { TOP: 0, JUNGLE: 1, MIDDLE: 2, BOTTOM: 3, UTILITY: 4 };
  const ROLE_LABEL = { TOP: 'Top', JUNGLE: 'Jungle', MIDDLE: 'Mid', BOTTOM: 'ADC', UTILITY: 'Support' };
  const MONSTER_LETTER = { DRAGON: 'D', BARON_NASHOR: 'B', RIFTHERALD: 'H', HORDE: 'G', ATAKHAN: 'A' };
  const BUILDING_LETTER = { TOWER_BUILDING: 'T', INHIBITOR_BUILDING: 'I', NEXUS_BUILDING: 'N' };

  const canvas = $('mapCanvas'), ctx = canvas.getContext('2d');
  const W = canvas.width;
  let data = null, series = {}, goldSeries = {}, teamOf = {}, images = {}, mapImg = null, hidden = new Set();
  let recallsBy = {}, jumpsBy = {};
  let obj = null, killsCredit = [], ultsBy = {}, lastSec = -1, pipEls = {}, objEls = [];
  let t = 0, endT = 0, playing = false, last = 0;

  const px = x => x / MAP_SIZE * W;
  const py = y => (1 - y / MAP_SIZE) * W;
  const fmt = ms => { const s = Math.floor(ms / 1000); return String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0'); };

  // Interpolation linéaire entre points ; un point marqué `jump` est atteint par téléportation : on reste sur place
  // jusqu'à son instant, puis on y saute (rappel à la base).
  function interp(pts, time) {
    if (!pts || !pts.length) return null;
    if (time <= pts[0].t) return pts[0];
    for (let i = 1; i < pts.length; i++) {
      if (time <= pts[i].t) {
        const a = pts[i - 1], b = pts[i];
        if (b.jump) return { x: a.x, y: a.y };
        const k = (time - a.t) / (b.t - a.t || 1);
        return { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k };
      }
    }
    return pts[pts.length - 1];
  }
  const posAt = (pid, time) => interp(series[pid], time);

  function basePos(p) {
    const idx = data.players.filter(q => q.team === p.team).findIndex(q => q.id === p.id);
    const [dx, dy] = SLOT[idx] || [0, 0], sign = p.team === 100 ? 1 : -1;
    return [BASE[p.team][0] + sign * dx, BASE[p.team][1] + sign * dy];
  }

  // Insère les rappels estimés par le serveur : le joueur s'arrête là où il lance le rappel, puis apparaît à la base.
  function applyRecalls() {
    recallsBy = {}; jumpsBy = {};
    for (const r of data.recalls || []) (recallsBy[r.pid] ||= []).push(r);
    for (const p of data.players) {
      const original = series[p.id] || [];
      const [bx, by] = basePos(p);
      let nodes = original.slice();
      jumpsBy[p.id] = [];
      for (const r of (recallsBy[p.id] || [])) {
        const sp = interp(original, r.start);
        if (!sp) continue;
        nodes = nodes.filter(n => n.t < r.start || n.t > r.leave);
        nodes.push({ t: r.start, x: sp.x, y: sp.y }, { t: r.arrive, x: sp.x, y: sp.y },
                   { t: r.arrive + 1, x: bx, y: by, jump: true }, { t: r.leave, x: bx, y: by });
        nodes.sort((a, b) => a.t - b.t);
        jumpsBy[p.id].push(r.arrive + 1);
      }
      series[p.id] = nodes;
    }
  }

  const mmss = ms => fmt(Math.max(0, ms));
  const teamName = team => (team === 100 ? 'bleu' : 'rouge');
  const kgold = g => (g / 1000).toFixed(1) + 'k';

  function valueAt(pts, time) {
    if (!pts || !pts.length) return 0;
    if (time <= pts[0].t) return pts[0].v;
    for (let i = 1; i < pts.length; i++) {
      if (time <= pts[i].t) { const a = pts[i - 1], b = pts[i]; return a.v + (b.v - a.v) * ((time - a.t) / (b.t - a.t || 1)); }
    }
    return pts[pts.length - 1].v;
  }

  // Séquences d'objectifs (triées) et règles d'apparition reçues du serveur (en secondes).
  function prepareObjectives() {
    const mon = data.events.filter(e => e.type === 'monster')
      .map(e => ({ ...e, team: e.team || teamOf[e.killer] || 0 })).sort((a, b) => a.t - b.t);
    const isElder = e => e.sub === 'ELDER_DRAGON' || e.name === 'ELDER_DRAGON';
    obj = {
      dragons: mon.filter(e => e.name === 'DRAGON' && !isElder(e)),
      elders: mon.filter(isElder),
      heralds: mon.filter(e => e.name === 'RIFTHERALD'),
      barons: mon.filter(e => e.name === 'BARON_NASHOR'),
      grubs: mon.filter(e => e.name === 'HORDE'),
      towers: data.events.filter(e => e.type === 'building' && e.name === 'TOWER_BUILDING'),
    };
    killsCredit = data.events.filter(e => e.type === 'kill')
      .map(e => ({ t: e.t, team: e.killer ? teamOf[e.killer] : (teamOf[e.victim] === 100 ? 200 : 100) }));
  }

  function objectiveRows(time) {
    const R = data.rules, ms = v => v * 1000, rows = [];
    const untilOrPresent = (next, label) => time < next
      ? { text: `apparaît dans ${mmss(next - time)}`, cls: next - time < 30000 ? 'soon' : '' }
      : { text: `présent depuis ${mmss(time - next)}`, cls: 'up' };

    // Dragons : 4 dragons d'une même équipe = âme, plus de dragon élémentaire ensuite.
    const count = { 100: 0, 200: 0 };
    let soul = null, lastDragon = null;
    for (const k of obj.dragons) {
      if (k.t > time) break;
      count[k.team] = (count[k.team] || 0) + 1; lastDragon = k;
      if (!soul && count[k.team] >= 4) soul = k;
    }
    const dragonCount = `${count[100]} – ${count[200]}`;
    if (soul) rows.push({ label: 'Dragons', text: `âme ${teamName(soul.team)} (${dragonCount})`, cls: 'gone' });
    else rows.push({ label: 'Dragons', ...untilOrPresent(lastDragon ? lastDragon.t + ms(R.dragon.respawn) : ms(R.dragon.first)), count: dragonCount });
    if (soul) {
      const doneElders = obj.elders.filter(k => k.t <= time);
      const next = doneElders.length ? doneElders[doneElders.length - 1].t + ms(R.elder.respawn) : soul.t + ms(R.elder.after_soul);
      rows.push({ label: 'Dragon ancestral', ...untilOrPresent(next) });
    }

    const h = obj.heralds.find(k => k.t <= time);
    if (h) rows.push({ label: 'Héraut', text: `tué par ${teamName(h.team)} (${fmt(h.t)})`, cls: 'gone' });
    else if (time < ms(R.herald.spawn)) rows.push({ label: 'Héraut', text: `apparaît dans ${mmss(ms(R.herald.spawn) - time)}`, cls: ms(R.herald.spawn) - time < 30000 ? 'soon' : '' });
    else if (time < ms(R.herald.despawn)) rows.push({ label: 'Héraut', text: `présent, disparaît dans ${mmss(ms(R.herald.despawn) - time)}`, cls: 'up' });
    else rows.push({ label: 'Héraut', text: 'disparu', cls: 'gone' });

    const killed = obj.grubs.filter(k => k.t <= time).length;
    if (killed >= R.grubs.count) rows.push({ label: 'Larves', text: 'toutes tuées', cls: 'gone' });
    else if (time < ms(R.grubs.spawn)) rows.push({ label: 'Larves', text: `apparaissent dans ${mmss(ms(R.grubs.spawn) - time)}`, cls: ms(R.grubs.spawn) - time < 30000 ? 'soon' : '' });
    else if (time < ms(R.grubs.despawn)) rows.push({ label: 'Larves', text: `${killed}/${R.grubs.count} tuées, disparaissent dans ${mmss(ms(R.grubs.despawn) - time)}`, cls: 'up' });
    else rows.push({ label: 'Larves', text: `disparues (${killed}/${R.grubs.count} tuées)`, cls: 'gone' });

    const doneBarons = obj.barons.filter(k => k.t <= time);
    rows.push({ label: 'Baron', ...untilOrPresent(doneBarons.length ? doneBarons[doneBarons.length - 1].t + ms(R.baron.respawn) : ms(R.baron.spawn)) });
    return rows;
  }

  function buildHud() {
    const box = $('objectives');
    box.replaceChildren();
    const h = document.createElement('h3'); h.textContent = 'Objectifs';
    const dl = document.createElement('dl');
    objEls = [];
    for (let i = 0; i < 5; i++) { const dt = document.createElement('dt'), dd = document.createElement('dd'); dl.append(dt, dd); objEls.push([dt, dd]); }
    const note = document.createElement('p'); note.className = 'rules'; note.textContent = data.rules.label;
    box.append(h, dl, note);
    lastSec = -1;
  }

  function updateHud(force) {
    const sec = Math.floor(t / 1000);
    if (sec === lastSec && !force) return;
    lastSec = sec;
    $('hClock').textContent = fmt(t);
    const gold = { 100: 0, 200: 0 }, kills = { 100: 0, 200: 0 };
    for (const p of data.players) gold[p.team] += valueAt(goldSeries[p.id], t);
    for (const k of killsCredit) if (k.t <= t) kills[k.team]++;
    const towers = { 100: 0, 200: 0 };  // tours détruites PAR l'équipe : le champ team d'un bâtiment est le camp qui le perd
    for (const b of obj.towers) if (b.t <= t) towers[b.team === 100 ? 200 : 100]++;
    const dragons = { 100: 0, 200: 0 };
    for (const k of obj.dragons) if (k.t <= t) dragons[k.team] = (dragons[k.team] || 0) + 1;
    $('hBlueKills').textContent = kills[100]; $('hRedKills').textContent = kills[200];
    $('hBlueGold').textContent = kgold(gold[100]); $('hRedGold').textContent = kgold(gold[200]);
    $('hBlueExtra').textContent = `${towers[100]} tours · ${dragons[100]} dragons`;
    $('hRedExtra').textContent = `${towers[200]} tours · ${dragons[200]} dragons`;
    const diff = gold[100] - gold[200], el = $('hDiff');
    el.textContent = Math.abs(diff) < 50 ? "écart d'or : égalité" : `écart d'or : ${diff > 0 ? 'bleu' : 'rouge'} +${kgold(Math.abs(diff))}`;
    el.className = 'diff ' + (Math.abs(diff) < 50 ? '' : diff > 0 ? 'blue' : 'red');

    const rows = objectiveRows(t);
    objEls.forEach(([dt, dd], i) => {
      const r = rows[i];
      dt.hidden = dd.hidden = !r;
      if (!r) return;
      dt.textContent = r.label + (r.count ? ` (${r.count})` : '');
      dd.textContent = r.text; dd.className = r.cls || '';
    });
    for (const p of data.players) {
      const rank = (ultsBy[p.id] || []).filter(x => x <= t).length;
      if (pipEls[p.id]) pipEls[p.id].textContent = '●'.repeat(Math.min(rank, 3)) + '○'.repeat(Math.max(0, 3 - rank));
    }
  }

  function drawRecall(p, x, y, R) {
    const rc = recallsBy[p.id] || [];
    const channel = rc.find(r => t >= r.start && t < r.arrive);
    if (channel) {  // canalisation : anneau qui pulse + arc de progression (8 s)
      const pulse = (performance.now() % 900) / 900, progress = (t - channel.start) / (channel.arrive - channel.start);
      ctx.lineWidth = 3; ctx.strokeStyle = `rgba(155,231,255,${0.75 * (1 - pulse)})`;
      ctx.beginPath(); ctx.arc(x, y, R + 8 + pulse * 20, 0, Math.PI * 2); ctx.stroke();
      ctx.lineWidth = 5; ctx.strokeStyle = RECALL_COLOR;
      ctx.beginPath(); ctx.arc(x, y, R + 9, -Math.PI / 2, -Math.PI / 2 + progress * Math.PI * 2); ctx.stroke();
      return;
    }
    const arrived = rc.find(r => t >= r.arrive && t < r.arrive + 1500);  // arrivée à la base : éclat qui s'étend
    if (arrived) {
      const k = (t - arrived.arrive) / 1500;
      ctx.lineWidth = 4; ctx.strokeStyle = `rgba(155,231,255,${1 - k})`;
      ctx.beginPath(); ctx.arc(x, y, R + 4 + k * 34, 0, Math.PI * 2); ctx.stroke();
    }
  }

  function draw() {
    ctx.clearRect(0, 0, W, W);
    if (data) updateHud();
    if (mapImg && mapImg.complete && mapImg.naturalWidth) ctx.drawImage(mapImg, 0, 0, W, W);
    else { ctx.fillStyle = '#0b0f14'; ctx.fillRect(0, 0, W, W); }
    if (!data) return;

    if ($('mTrails').checked) {
      ctx.lineWidth = 3; ctx.lineJoin = 'round';
      for (const p of data.players) {
        if (hidden.has(p.id)) continue;
        const from = Math.max(0, t - TRAIL_MS), jumps = jumpsBy[p.id] || [];
        const start = posAt(p.id, from);
        if (!start) continue;
        ctx.strokeStyle = TEAM_COLOR[p.team] + '99';
        ctx.beginPath();
        ctx.moveTo(px(start.x), py(start.y));
        let prev = from;
        for (let ts = from + TRAIL_STEP; prev < t; ts += TRAIL_STEP) {
          const tt = Math.min(ts, t), q = posAt(p.id, tt);
          // pas de trait à travers la carte pour un rappel : on relève le crayon au moment de la téléportation
          if (jumps.some(j => j > prev && j <= tt)) ctx.moveTo(px(q.x), py(q.y)); else ctx.lineTo(px(q.x), py(q.y));
          prev = tt;
        }
        ctx.stroke();
      }
    }

    if ($('mEvents').checked) {
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (const ev of data.events) {
        const age = t - ev.t;
        if (age < 0 || age > EVENT_MS) continue;
        ctx.globalAlpha = 1 - age / EVENT_MS;
        const x = px(ev.x), y = py(ev.y);
        let label = '×', color = '#ff6b6b', size = 26;
        if (ev.type === 'monster') { label = MONSTER_LETTER[ev.name] || 'M'; color = '#c89b3c'; size = 34; }
        if (ev.type === 'building') { label = BUILDING_LETTER[ev.name] || 'B'; color = '#e6e6e6'; size = 30; }
        ctx.fillStyle = 'rgba(15,20,25,.75)';
        ctx.beginPath(); ctx.arc(x, y, size * .62, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = color; ctx.font = `700 ${size * .8}px system-ui, sans-serif`;
        ctx.fillText(label, x, y + 1);
      }
      ctx.globalAlpha = 1;
    }

    const R = 22;
    for (const p of data.players) {
      if (hidden.has(p.id)) continue;
      const cur = posAt(p.id, t);
      if (!cur) continue;
      const x = px(cur.x), y = py(cur.y);
      drawRecall(p, x, y, R);
      ctx.save();
      ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.closePath(); ctx.clip();
      const img = images[p.id];
      if (img && img.complete && img.naturalWidth) ctx.drawImage(img, x - R, y - R, R * 2, R * 2);
      else { ctx.fillStyle = TEAM_COLOR[p.team]; ctx.fillRect(x - R, y - R, R * 2, R * 2); }
      ctx.restore();
      ctx.lineWidth = 4; ctx.strokeStyle = TEAM_COLOR[p.team];
      ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.stroke();
    }
  }

  function setTime(v) {
    t = Math.max(0, Math.min(endT, v));
    $('mTime').value = t;
    $('mClock').textContent = fmt(t);
    draw();
  }

  function tick(now) {
    if (!playing) return;
    const dt = last ? now - last : 0;
    last = now;
    setTime(t + dt * Number($('mSpeed').value));
    if (t >= endT) { setPlaying(false); return; }
    requestAnimationFrame(tick);
  }

  function setPlaying(on) {
    playing = on;
    $('mPlay').textContent = on ? 'Pause' : 'Lecture';
    last = 0;
    if (on) { if (t >= endT) t = 0; requestAnimationFrame(tick); }
  }

  function buildRoster() {
    const box = $('roster');
    box.replaceChildren(); pipEls = {};
    for (const team of [100, 200]) {
      const h = document.createElement('h3');
      h.textContent = team === 100 ? 'Équipe bleue' : 'Équipe rouge';
      const ul = document.createElement('ul');
      const members = data.players.filter(p => p.team === team)
        .sort((a, b) => (ROLE_ORDER[a.position] ?? 9) - (ROLE_ORDER[b.position] ?? 9));
      for (const p of members) {
        const li = document.createElement('li');
        li.style.setProperty('--team', TEAM_COLOR[team]);
        li.title = 'Afficher / masquer ce joueur';
        if (p.icon) { const img = document.createElement('img'); img.src = p.icon; img.alt = ''; li.appendChild(img); }
        const who = document.createElement('span'); who.className = 'who';
        const name = document.createElement('span'); name.textContent = p.champion;
        const sub = document.createElement('small');
        sub.textContent = [ROLE_LABEL[p.position], p.name && (p.tag ? `${p.name}#${p.tag}` : p.name)].filter(Boolean).join(' · ');
        who.append(name, sub); li.appendChild(who);
        const pips = document.createElement('span'); pips.className = 'pips'; pips.title = "Rang d'ultime appris (pas sa disponibilité)";
        li.appendChild(pips); pipEls[p.id] = pips;
        li.addEventListener('click', () => { hidden.has(p.id) ? hidden.delete(p.id) : hidden.add(p.id); li.classList.toggle('off'); draw(); });
        ul.appendChild(li);
      }
      box.append(h, ul);
    }
  }

  function show(d) {
    data = d; hidden = new Set(); series = {}; goldSeries = {}; images = {}; teamOf = {}; ultsBy = {};
    for (const p of d.players) teamOf[p.id] = p.team;
    for (const f of d.frames) {
      for (const [pid, [x, y]] of Object.entries(f.p)) (series[pid] ||= []).push({ t: f.t, x, y });
      for (const [pid, g] of Object.entries(f.g || {})) (goldSeries[pid] ||= []).push({ t: f.t, v: g });
    }
    applyRecalls();
    for (const u of d.ults || []) (ultsBy[u.pid] ||= []).push(u.t);
    prepareObjectives();
    for (const p of d.players) if (p.icon) { const img = new Image(); img.onload = draw; img.src = p.icon; images[p.id] = img; }
    mapImg = null;
    if (d.map) { mapImg = new Image(); mapImg.onload = draw; mapImg.src = d.map; }
    endT = d.frames[d.frames.length - 1].t;
    $('mTime').max = endT;
    $('viewer').hidden = false;
    buildRoster();
    buildHud();
    setPlaying(false);
    setTime(0);
  }

  // ----- chargement -----
  const msg = (text, cls = '') => { $('mMsg').textContent = text; $('mMsg').className = 'note ' + cls; };

  $('mForm').addEventListener('submit', async e => {
    e.preventDefault();
    const file = $('mFile').files[0], manual = $('mMatchId').value.trim();
    if (!file && !manual) { msg('Choisis un fichier .rofl ou saisis un identifiant de partie.', 'err'); return; }
    const fd = new FormData();
    const CHUNK = 1024 * 1024;  // 1 Mo : le début contient l'en-tête, la fin les métadonnées des replays récents
    if (file) {
      fd.append('head', file.slice(0, CHUNK));
      if (file.size > CHUNK) fd.append('tail', file.slice(Math.max(CHUNK, file.size - CHUNK)));
      fd.append('filename', file.name);
    }
    fd.append('platform', $('mPlatform').value);
    fd.append('match_id', manual);
    $('mBtn').disabled = true;
    msg('Récupération de la partie chez Riot…');
    try {
      const r = await fetch('/api/macro', { method: 'POST', body: fd });
      const d = await r.json();
      if (!d.ok) {
        msg(d.message || 'Erreur.', 'err');
        if (d.need_match_id) $('mMatchId').focus();
      } else {
        show(d);
        const bits = [`${d.match_id} · patch ${d.patch} · ${fmt(d.duration * 1000)}`];
        if (d.source) bits.push(`identifiée via : ${d.source}`);
        msg(bits.join(' · ') + (d.check.ok ? '' : ' — ' + d.check.message), d.check.ok ? '' : 'err');
      }
    } catch (err) {
      msg('Erreur réseau : ' + err, 'err');
    }
    $('mBtn').disabled = false;
  });

  $('mPlay').addEventListener('click', () => setPlaying(!playing));
  $('mTime').addEventListener('input', e => setTime(Number(e.target.value)));
  $('mTrails').addEventListener('change', draw);
  $('mEvents').addEventListener('change', draw);
  document.addEventListener('keydown', e => {
    if (e.code === 'Space' && data && !['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(document.activeElement.tagName)) {
      e.preventDefault(); setPlaying(!playing);
    }
  });
  draw();
})();
