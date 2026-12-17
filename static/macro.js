// Rofl2Macro : charge un replay (ou un identifiant de partie) puis anime les déplacements sur la carte.
(() => {
  const $ = id => document.getElementById(id);
  const BOUNDS = { x0: -120, x1: 14870, y0: -120, y1: 14980 };  // limites de la Faille en coordonnées de jeu (y vers le haut)
  const TRAIL_MS = 3 * 60 * 1000;
  const EVENT_MS = 20 * 1000;
  const BASE = { 100: [560, 560], 200: [14260, 14260] };      // fontaines (coordonnées du jeu)
  const SLOT = [[0, 0], [420, 0], [0, 420], [420, 420], [210, 210]];  // décalage pour ne pas empiler les 5 icônes
  const RECALL_COLOR = '#9be7ff';
  const TP_COLOR = '#b36bff';
  const WALK_SPEED = 450, WALK_DETOUR = 1.15;  // u/s : vitesse de marche généreuse (bottes) ; le trajet réel contourne les murs
  const TP_AFTERGLOW_MS = 6000;  // le cercle violet reste visible un moment après l'arrivée
  const MAX_ZOOM = 8;
  // Cadrages prédéfinis : [x du centre, y du centre (coordonnées du jeu), zoom]
  const FOCUS = { all: [7400, 7400, 1], top: [3700, 11200, 2], mid: [7400, 7400, 2.2], bot: [11300, 3800, 2], dragon: [9866, 4414, 4], baron: [5007, 10471, 4] };
  const PITS = { dragon: [9866, 4414], baron: [5007, 10471] };  // fosse du Dragon (bas-droite), du Baron / Héraut / larves (haut-gauche)
  let pitRows = { dragon: [], baron: [] };
  const INHIB_RESPAWN = 5 * 60 * 1000;
  // Structures de l'équipe bleue ; la rouge s'en déduit par symétrie (la carte est quasi symétrique, ~50 unités d'écart),
  // puis chaque structure détruite est recalée sur la position exacte de l'événement de la timeline.
  const BLUE_STRUCTS = [
    ['tower', 981, 10441], ['tower', 1512, 6699], ['tower', 1169, 4287],   // haut : extérieure, intérieure, inhibiteur
    ['tower', 5846, 6396], ['tower', 5048, 4812], ['tower', 3651, 3696],   // milieu
    ['tower', 10504, 1029], ['tower', 6919, 1483], ['tower', 4281, 1253],  // bas
    ['tower', 1748, 2270], ['tower', 2177, 1807],                          // tourelles du nexus
    ['inhib', 1171, 3571], ['inhib', 3203, 3208], ['inhib', 3452, 1236],
    ['nexus', 1551, 1515],
  ];
  const TEAM_COLOR = { 100: '#4aa3ff', 200: '#ff6b6b' };
  const ROLE_ORDER = { TOP: 0, JUNGLE: 1, MIDDLE: 2, BOTTOM: 3, UTILITY: 4 };
  const ROLE_LABEL = { TOP: 'Top', JUNGLE: 'Jungle', MIDDLE: 'Mid', BOTTOM: 'ADC', UTILITY: 'Support' };
  const MONSTER_LETTER = { DRAGON: 'D', BARON_NASHOR: 'B', RIFTHERALD: 'H', HORDE: 'G', ATAKHAN: 'A' };
  const BUILDING_LETTER = { TOWER_BUILDING: 'T', INHIBITOR_BUILDING: 'I', NEXUS_BUILDING: 'N' };

  const canvas = $('mapCanvas'), ctx = canvas.getContext('2d');
  const W = canvas.width;
  let data = null, series = {}, goldSeries = {}, teamOf = {}, images = {}, mapImg = null, hidden = new Set();
  let recallsBy = {}, jumpsBy = {}, deathsBy = {}, structures = [], tpBy = {};
  let csSeries = {}, trailOff = new Set(), rows = {}, killsBy = {}, deathsAt = {}, assistsBy = {}, levelSeries = {}, invBy = {};
  const TRINKETS = [3340, 3363, 3364];  // balise camouflée (ward), altération divinatoire (balise bleue), brouilleur oraculaire (deward)
  const TRINKET_KIND = { 3340: ['ward', 'Ward'], 3364: ['sweeper', 'Deward'], 3363: ['farsight', 'Balise bleue'] };
  const CONTROL_WARD = 2055;  // balise de contrôle (rose)
  const SMITE = 11, PET_NAME = { scorchclaw: 'Scorchclaw', gustwalker: 'Gustwalker', mosstomper: 'Mosstomper' };
  let nav = null, navPromise = null, iconImgs = {}, pairs = [], smiteBy = {};
  let view = { s: 1, ox: 0, oy: 0 };  // zoom : échelle et décalage (pixels du canvas)
  let obj = null, killsCredit = [], lastSec = -1;
  let t = 0, endT = 0, playing = false, last = 0;

  // Les tailles dessinées restent constantes à l'écran : seul l'emplacement suit le zoom.
  const px = x => (x - BOUNDS.x0) / (BOUNDS.x1 - BOUNDS.x0) * W * view.s + view.ox;
  const py = y => (1 - (y - BOUNDS.y0) / (BOUNDS.y1 - BOUNDS.y0)) * W * view.s + view.oy;

  function clampView() {
    view.s = Math.max(1, Math.min(MAX_ZOOM, view.s));
    view.ox = Math.max(W - W * view.s, Math.min(0, view.ox));
    view.oy = Math.max(W - W * view.s, Math.min(0, view.oy));
  }
  // Zoom d'un facteur autour d'un point de l'écran (pixels du canvas) : le point visé ne bouge pas.
  function zoomAt(factor, sx, sy) {
    const s = Math.max(1, Math.min(MAX_ZOOM, view.s * factor)), k = s / view.s;
    view.ox = sx - (sx - view.ox) * k; view.oy = sy - (sy - view.oy) * k; view.s = s;
    clampView(); draw();
  }
  function focusOn(wx, wy, s) {
    const cx = (wx - BOUNDS.x0) / (BOUNDS.x1 - BOUNDS.x0) * W, cy = (1 - (wy - BOUNDS.y0) / (BOUNDS.y1 - BOUNDS.y0)) * W;
    view.s = s; view.ox = W / 2 - cx * s; view.oy = W / 2 - cy * s;
    clampView(); draw();
  }
  const canvasPoint = e => { const r = canvas.getBoundingClientRect(); return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * W / r.height]; };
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

  // ----- murs : navgrid du jeu (cellules de 50 unités ; static/sr_nav.json, voir tools/build_navgrid.py) -----
  const CLEAR_R = 30;       // demi-largeur testée autour d'un segment pour le dire « libre »
  const NEAR_WALL = 0.8;    // surcoût d'une cellule collée à un mur : les trajets longent moins les murs
  const MAX_EXPANDED = 90000;

  function loadNav() {
    navPromise ||= fetch(canvas.dataset.nav || '/static/sr_nav.json').then(r => r.json()).then(j => {
      if (!j || !j.rows || !j.rows.length) return null;
      const { nx, ny, cell } = j, n = nx * ny, wall = new Uint8Array(n), near = new Uint8Array(n);
      j.rows.forEach((row, cj) => {
        for (let ci = 0; ci < nx; ci++) {
          const c = row.charCodeAt(ci) - 48;
          if (c & 1) wall[cj * nx + ci] = 1;
        }
      });
      for (let cj = 1; cj < ny - 1; cj++) for (let ci = 1; ci < nx - 1; ci++) {
        const k = cj * nx + ci;
        if (wall[k]) continue;
        for (let d = -1; d <= 1 && !near[k]; d++) for (let e = -1; e <= 1; e++) if (wall[k + d * nx + e]) { near[k] = 1; break; }
      }
      nav = { nx, ny, cell, x0: j.x0, y0: j.y0, wall, near, stamp: new Int32Array(n), done: new Int32Array(n), g: new Float32Array(n), from: new Int32Array(n), gen: 0 };
      return nav;
    }).catch(() => null);
    return navPromise;
  }

  const cellIdx = (x, y) => [Math.floor((x - nav.x0) / nav.cell), Math.floor((y - nav.y0) / nav.cell)];
  const cellCenter = (i, j) => [nav.x0 + (i + 0.5) * nav.cell, nav.y0 + (j + 0.5) * nav.cell];
  function isWall(x, y) {
    const [i, j] = cellIdx(x, y);
    return i < 0 || j < 0 || i >= nav.nx || j >= nav.ny || nav.wall[j * nav.nx + i] === 1;
  }
  // Segment sans mur : points tous les 20 unités, plus un point de chaque côté (largeur d'un champion).
  function clear(ax, ay, bx, by) {
    const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy);
    if (len < 1) return true;
    const ux = dx / len, uy = dy / len, n = Math.ceil(len / 20);
    for (let k = 1; k < n; k++) {
      const x = ax + dx * k / n, y = ay + dy * k / n;
      if (isWall(x, y) || isWall(x - uy * CLEAR_R, y + ux * CLEAR_R) || isWall(x + uy * CLEAR_R, y - ux * CLEAR_R)) return false;
    }
    return true;
  }
  // Cellule praticable la plus proche (un point de la timeline peut tomber dans un mur à 50 unités près).
  function snap(x, y) {
    const [ci, cj] = cellIdx(x, y);
    let best = null, bestD = Infinity;
    for (let r = 0; r <= 8 && !best; r++) {
      for (let j = cj - r; j <= cj + r; j++) for (let i = ci - r; i <= ci + r; i++) {
        if (Math.max(Math.abs(i - ci), Math.abs(j - cj)) !== r || i < 0 || j < 0 || i >= nav.nx || j >= nav.ny || nav.wall[j * nav.nx + i]) continue;
        const [cx, cy] = cellCenter(i, j), d = Math.hypot(cx - x, cy - y);
        if (d < bestD) { best = [i, j]; bestD = d; }
      }
    }
    return best;
  }

  function astar(si, sj, gi, gj) {
    const { nx, ny, wall, near, stamp, done, g, from } = nav, gen = ++nav.gen;
    const hk = [], hv = [];  // tas binaire (clé, cellule)
    const push = (key, v) => {
      let i = hk.length; hk.push(key); hv.push(v);
      while (i > 0) { const p = (i - 1) >> 1; if (hk[p] <= key) break; hk[i] = hk[p]; hv[i] = hv[p]; i = p; }
      hk[i] = key; hv[i] = v;
    };
    const pop = () => {
      const top = hv[0], key = hk.pop(), v = hv.pop(), n = hk.length;
      if (n) {
        let i = 0;
        for (;;) {
          let c = 2 * i + 1; if (c >= n) break;
          if (c + 1 < n && hk[c + 1] < hk[c]) c++;
          if (hk[c] >= key) break;
          hk[i] = hk[c]; hv[i] = hv[c]; i = c;
        }
        hk[i] = key; hv[i] = v;
      }
      return top;
    };
    const h = (i, j) => { const dx = Math.abs(i - gi), dy = Math.abs(j - gj); return Math.max(dx, dy) + 0.4142 * Math.min(dx, dy); };
    const start = sj * nx + si, goal = gj * nx + gi;
    stamp[start] = gen; g[start] = 0; from[start] = -1; push(h(si, sj), start);
    let expanded = 0;
    while (hk.length) {
      const cur = pop();
      if (done[cur] === gen) continue;
      done[cur] = gen;
      if (cur === goal) {
        const cells = [];
        for (let c = cur; c !== -1; c = from[c]) cells.push(c);
        return cells.reverse();
      }
      if (++expanded > MAX_EXPANDED) return null;
      const ci = cur % nx, cj = (cur / nx) | 0;
      for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
        if (!di && !dj) continue;
        const i = ci + di, j = cj + dj;
        if (i < 0 || j < 0 || i >= nx || j >= ny) continue;
        const k = j * nx + i;
        if (wall[k] || (di && dj && (wall[cj * nx + i] || wall[j * nx + ci]))) continue;  // pas de coupe à travers un coin de mur
        const ng = g[cur] + (di && dj ? 1.4142 : 1) * (1 + (near[k] ? NEAR_WALL : 0));
        if (stamp[k] !== gen || ng < g[k]) { stamp[k] = gen; g[k] = ng; from[k] = cur; push(ng + h(i, j), k); }
      }
    }
    return null;
  }

  // Plus court chemin qui contourne les murs, lissé ; null = ligne droite (déjà libre, trop court ou introuvable).
  function routeBetween(ax, ay, bx, by) {
    if (!nav || Math.hypot(bx - ax, by - ay) < 150 || clear(ax, ay, bx, by)) return null;
    const s = snap(ax, ay), e = snap(bx, by);
    if (!s || !e) return null;
    const cells = astar(s[0], s[1], e[0], e[1]);
    if (!cells) return null;
    const pts = [[ax, ay], ...cells.map(c => cellCenter(c % nav.nx, (c / nav.nx) | 0)), [bx, by]];
    const out = [pts[0]];
    let i = 0;
    while (i < pts.length - 1) {
      let j = i + 1;
      while (j + 1 < pts.length && clear(pts[i][0], pts[i][1], pts[j + 1][0], pts[j + 1][1])) j++;
      out.push(pts[j]); i = j;
    }
    return out;
  }

  // Entre deux points connus, le joueur suit ce chemin à vitesse constante (jamais à travers un mur).
  // Les téléportations (rappel, mort, TP) ne sont pas touchées : elles sautent d'un point à l'autre.
  function applyRoutes() {
    if (!nav) return;
    for (const p of data.players) {
      const nodes = series[p.id];
      if (!nodes || !nodes.length) continue;
      const out = [nodes[0]];
      for (let k = 1; k < nodes.length; k++) {
        const a = nodes[k - 1], b = nodes[k];
        const r = b.jump ? null : routeBetween(a.x, a.y, b.x, b.y);
        if (r && r.length > 2) {
          const cum = [0];
          for (let m = 1; m < r.length; m++) cum.push(cum[m - 1] + Math.hypot(r[m][0] - r[m - 1][0], r[m][1] - r[m - 1][1]));
          for (let m = 1; m < r.length - 1; m++) out.push({ t: a.t + (b.t - a.t) * cum[m] / cum[cum.length - 1], x: r[m][0], y: r[m][1] });
        }
        out.push(b);
      }
      series[p.id] = out;
    }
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
      for (const r0 of (recallsBy[p.id] || [])) {
        const sp = interp(original, r0.start);
        if (!sp) continue;
        // Départ de la base : ~4 s après le dernier achat, mais si la position connue suivante est trop loin pour être
        // atteinte à pied depuis ce moment, le joueur est parti plus tôt (jamais avant son dernier achat, qui est certain).
        const r = { ...r0 }, nxt = original.find(n => n.t > r0.leave);
        if (nxt) {
          const walkMs = Math.hypot(nxt.x - bx, nxt.y - by) * WALK_DETOUR / WALK_SPEED * 1000;
          r.leave = Math.round(Math.max((r0.last_buy ?? r0.leave - 4000) + 500, Math.min(r0.leave, nxt.t - walkMs)));
        }
        recallsBy[p.id][recallsBy[p.id].indexOf(r0)] = r;
        nodes = nodes.filter(n => n.t < r.start || n.t > r.leave);
        nodes.push({ t: r.start, x: sp.x, y: sp.y }, { t: r.arrive, x: sp.x, y: sp.y },
                   { t: r.arrive + 1, x: bx, y: by, jump: true }, { t: r.leave, x: bx, y: by });
        nodes.sort((a, b) => a.t - b.t);
        jumpsBy[p.id].push(r.arrive + 1);
      }
      series[p.id] = nodes;
    }
  }

  // Téléportations devinées par le serveur : le joueur reste sur place pendant la canalisation puis apparaît à destination
  // (même principe que le rappel : pas de trait à travers la carte).
  function applyTeleports() {
    tpBy = {};
    for (const tp of data.teleports || []) {
      (tpBy[tp.pid] ||= []).push(tp);
      const nodes = series[tp.pid];
      if (!nodes) continue;
      nodes.push({ t: tp.land, x: tp.to[0], y: tp.to[1], jump: true });
      nodes.sort((a, b) => a.t - b.t);
      (jumpsBy[tp.pid] ||= []).push(tp.land);
    }
  }

  function loadIcons() {
    iconImgs = {};
    for (const [key, url] of Object.entries(data.icons || {})) { const img = new Image(); img.onload = draw; img.src = url; iconImgs[key] = img; }
  }
  const iconReady = key => { const i = iconImgs[key]; return i && i.complete && i.naturalWidth ? i : null; };
  // Icône d'un objectif tué : le dragon prend l'icône de son élément.
  function monsterIcon(e) {
    if (e.name === 'DRAGON') return e.sub === 'ELDER_DRAGON' ? 'elder' : iconImgs[e.sub] ? e.sub : 'dragon';
    return { BARON_NASHOR: 'baron', RIFTHERALD: 'herald', HORDE: 'grubs', ATAKHAN: 'atakhan' }[e.name] || null;
  }

  function buildStructures() {
    structures = [];
    for (const [kind, x, y] of BLUE_STRUCTS) {
      structures.push({ team: 100, kind, x, y, downAt: null });
      structures.push({ team: 200, kind, x: 14850 - x, y: 14900 - y, downAt: null });
    }
    for (const e of data.events.filter(e => e.type === 'building').sort((a, b) => a.t - b.t)) {
      const kind = e.name === 'INHIBITOR_BUILDING' ? 'inhib' : e.name === 'TOWER_BUILDING' ? 'tower' : null;
      if (!kind) continue;
      let best = null, bestD = 2500;  // e.team = camp qui perd le bâtiment
      for (const st of structures) {
        if (st.team !== e.team || st.kind !== kind || st.downAt !== null) continue;
        const dist = Math.hypot(st.x - e.x, st.y - e.y);
        if (dist < bestD) { best = st; bestD = dist; }
      }
      if (best) { best.x = e.x; best.y = e.y; best.downAt = e.t; }
    }
  }

  // Mort : le joueur reste à l'endroit de sa mort jusqu'à t_mort, puis son icône passe à la base (grisée) jusqu'à la
  // réapparition estimée ; il repart ensuite de la base. Pas de trait à travers la carte.
  function applyDeaths() {
    deathsBy = {};
    for (const d of data.deaths || []) (deathsBy[d.pid] ||= []).push(d);
    for (const p of data.players) {
      const list = deathsBy[p.id] || [];
      if (!list.length) continue;
      const [bx, by] = basePos(p);
      let nodes = series[p.id] || [];
      for (const d of list) {
        // Réapparition : formule estimée ; si la position connue suivante est trop loin pour être atteinte à pied depuis ce
        // moment, le joueur est revenu plus tôt (jamais en dessous de 60 % du temps estimé).
        const nxt = nodes.find(n => n.t > d.respawn && !n.jump);
        if (nxt) {
          const walkMs = Math.hypot(nxt.x - bx, nxt.y - by) * WALK_DETOUR / WALK_SPEED * 1000;
          d.respawn = Math.round(Math.max(d.t + 0.6 * (d.respawn - d.t), Math.min(d.respawn, nxt.t - walkMs)));
        }
        nodes = nodes.filter(n => n.t < d.t || n.t > d.respawn);  // la position de l'événement de mort est plus précise qu'une frame voisine
        nodes.push({ t: d.t, x: d.x, y: d.y }, { t: d.t + 1, x: bx, y: by, jump: true }, { t: d.respawn, x: bx, y: by });
        nodes.sort((a, b) => a.t - b.t);
        (jumpsBy[p.id] ||= []).push(d.t + 1);
      }
      series[p.id] = nodes;
    }
  }

  // Combats : le tueur et les assistants sont à portée de la victime au moment du kill, dont la position est exacte. On ajoute ce
  // point au trajet s'il est plausible (< 1500 u de la position estimée, vitesse raisonnable avec les points voisins) : la
  // position est meilleure pendant les combats qu'une simple interpolation entre deux minutes. Reste une estimation (portée des sorts).
  function routedLength(ax, ay, bx, by) {
    const r = nav ? routeBetween(ax, ay, bx, by) : null;
    if (!r || r.length < 2) return Math.hypot(bx - ax, by - ay);
    let len = 0;
    for (let m = 1; m < r.length; m++) len += Math.hypot(r[m][0] - r[m - 1][0], r[m][1] - r[m - 1][1]);
    return len;
  }
  const FIGHT_RADIUS = 1500, FIGHT_MAX_SPEED = 550;  // u/s, sur la longueur du trajet routé autour des murs
  function applyFights() {
    for (const e of data.events) {
      if (e.type !== 'kill') continue;
      for (const pid of [e.killer, ...(e.assists || [])]) {
        const nodes = series[pid];
        if (!pid || !nodes) continue;
        if ((deathsBy[pid] || []).some(d => e.t >= d.t - 1000 && e.t < d.respawn)) continue;
        if ((recallsBy[pid] || []).some(r => e.t >= r.start - 1000 && e.t <= r.leave)) continue;
        const cur = interp(nodes, e.t);
        if (!cur || Math.hypot(cur.x - e.x, cur.y - e.y) > FIGHT_RADIUS) continue;
        let i = nodes.findIndex(n => n.t >= e.t);
        if (i <= 0) continue;
        const prev = nodes[i - 1], next = nodes[i];
        if (next.jump || prev.jump || next.t === e.t) continue;
        const sp = (n) => routedLength(n.x, n.y, e.x, e.y) / (Math.abs(n.t - e.t) / 1000 || 1);
        if (sp(prev) > FIGHT_MAX_SPEED || sp(next) > FIGHT_MAX_SPEED) continue;
        nodes.splice(i, 0, { t: e.t, x: e.x, y: e.y });
      }
    }
  }

  // Notifications : kills (tueur, assistants en petit, épée, victime), tourelles / inhibiteurs détruits et monstres épiques tués
  // (qui, quoi). Elles restent FEED_SECONDS secondes en temps réel : la durée suit la vitesse de lecture.
  const FEED_SECONDS = 9, FEED_MAX = 7;
  const LANE = { TOP_LANE: 'top', MID_LANE: 'mid', BOT_LANE: 'bot' };
  const TURRET = { OUTER_TURRET: 'T1', INNER_TURRET: 'T2', BASE_TURRET: 'T3', NEXUS_TURRET: 'Nexus' };
  const MONSTER = { BARON_NASHOR: 'Baron', RIFTHERALD: 'Héraut', HORDE: 'Larves du Vide', ATAKHAN: 'Atakhan' };
  const DRAGON = { FIRE_DRAGON: 'infernal', WATER_DRAGON: 'des océans', EARTH_DRAGON: 'des montagnes', AIR_DRAGON: 'des nuages',
    HEXTECH_DRAGON: 'Hextech', CHEMTECH_DRAGON: 'Chimtech', ELDER_DRAGON: 'ancestral' };
  let feedKey = '', feedRows = new Map(), feedEvents = [];

  function feedIcon(pid, cls) {
    const p = data.players.find(q => q.id === pid), box = el('span', `fk ${cls} ${pid ? 't' + teamOf[pid] : 'none'}`);
    if (!pid || !p) { box.textContent = '⌂'; box.title = 'Tourelle, sbire ou monstre'; return box; }
    box.title = p.champion;
    if (p.icon) { const img = el('img'); img.src = p.icon; img.alt = p.champion; box.appendChild(img); } else box.textContent = p.champion.slice(0, 2);
    return box;
  }
  // Ce qui a été détruit / tué : { icon (URL), team (camp de l'objet), label }
  function feedTarget(e) {
    const icons = data.icons || {};
    if (e.type === 'building') {
      const inhib = e.name === 'INHIBITOR_BUILDING', lane = LANE[e.lane] || '';
      return { url: icons[(inhib ? 'inhib_' : 'tower_') + e.team], team: e.team,
               label: inhib ? `Inhibiteur ${lane}`.trim() : `Tourelle ${TURRET[e.tower] || ''} ${lane}`.replace(/\s+/g, ' ').trim() };
    }
    const key = monsterIcon(e), name = e.name === 'DRAGON' ? `Dragon ${DRAGON[e.sub] || ''}`.trim() : MONSTER[e.name] || e.name;
    return { url: key ? icons[key] : null, team: 0, label: name };
  }
  function feedRow(e) {
    const row = el('div', 'kf'), assists = el('span', 'fa');
    for (const a of e.assists || []) assists.appendChild(feedIcon(a, 'sm'));
    const sword = (data.icons || {}).kills ? Object.assign(el('img', 'sw'), { src: data.icons.kills, alt: 'a détruit / tué' }) : el('span', 'sw', '⚔');
    if (e.type === 'kill') { row.append(feedIcon(e.killer, 'lg'), assists, sword, feedIcon(e.victim, 'lg')); return row; }
    const tg = feedTarget(e), pic = el('span', `fk lg obj ${tg.team ? 't' + tg.team : 'none'}`);
    if (tg.url) { const img = el('img'); img.src = tg.url; img.alt = tg.label; pic.appendChild(img); } else pic.textContent = '•';
    row.classList.add('obj');
    row.append(feedIcon(e.killer, 'lg'), assists, sword, pic, el('span', 'fl', tg.label + (tg.team ? (e.name === 'INHIBITOR_BUILDING' ? ' détruit' : ' détruite') : '')));
    return row;
  }
  function updateFeed() {
    const box = $('killFeed');
    if (!data || !$('mFeed').checked) { if (feedKey) { box.replaceChildren(); feedKey = ''; feedRows.clear(); } return; }
    const life = FEED_SECONDS * 1000 * Math.max(1, Number($('mSpeed').value) || 1);
    const recent = feedEvents.filter(e => e.t <= t && t < e.t + life).slice(-FEED_MAX);
    const key = recent.map(e => `${e.t}:${e.type}:${e.victim || e.name || ''}`).join(',');
    if (key === feedKey) return;
    feedKey = key;
    const next = new Map(recent.map(e => { const k = `${e.t}:${e.type}:${e.victim || e.name}:${e.x}`; return [k, feedRows.get(k) || feedRow(e)]; }));
    feedRows = next;   // les notifications déjà affichées sont conservées (pas d'animation relancée)
    box.replaceChildren(...next.values());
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
    feedEvents = data.events.filter(e => e.type === 'kill' || (e.type === 'building' && ['TOWER_BUILDING', 'INHIBITOR_BUILDING'].includes(e.name))
      || (e.type === 'monster' && (MONSTER[e.name] || e.name === 'DRAGON'))).sort((a, b) => a.t - b.t); feedKey = ''; feedRows = new Map();
    killsCredit = data.events.filter(e => e.type === 'kill')
      .map(e => ({ t: e.t, team: e.killer ? teamOf[e.killer] : (teamOf[e.victim] === 100 ? 200 : 100) }));
  }

  // Lignes d'objectifs à l'instant `time` : { pit, label, map (texte court), cls }. Affichées directement sur la carte.
  function objectiveRows(time) {
    const R = data.rules, ms = v => v * 1000, rows = [];
    const soon = left => (left < 30000 ? 'soon' : '');
    const untilOrPresent = (pit, label, next, icon, iconUp = icon) => time < next
      ? { pit, label, icon, map: mmss(next - time), cls: soon(next - time) }
      : { pit, label, icon: iconUp, map: '', cls: 'up' };  // objectif présent : l'icône seule

    // Dragons : 4 dragons d'une même équipe = âme, plus de dragon élémentaire ensuite.
    const count = { 100: 0, 200: 0 };
    let soul = null, lastDragon = null;
    for (const k of obj.dragons) {
      if (k.t > time) break;
      count[k.team] = (count[k.team] || 0) + 1; lastDragon = k;
      if (!soul && count[k.team] >= 4) soul = k;
    }
    if (soul) {
      const doneElders = obj.elders.filter(k => k.t <= time);
      const next = doneElders.length ? doneElders[doneElders.length - 1].t + ms(R.elder.respawn) : soul.t + ms(R.elder.after_soul);
      rows.push(untilOrPresent('dragon', 'Ancestral', next, 'elder'));
    } else {
      // le prochain dragon, en attente de réapparition comme présent, est de l'élément de la prochaine mise à mort
      // (connue grâce à la timeline complète) ; icône générique s'il n'est jamais tué avant la fin de la partie
      const upcoming = obj.dragons.find(k => k.t > time);
      const icon = upcoming && iconImgs[upcoming.sub] ? upcoming.sub : 'dragon';
      rows.push(untilOrPresent('dragon', 'Dragon', lastDragon ? lastDragon.t + ms(R.dragon.respawn) : ms(R.dragon.first), icon));
    }

    if (!obj.heralds.some(k => k.t <= time)) {
      if (time < ms(R.herald.spawn)) rows.push({ pit: 'baron', label: 'Héraut', icon: 'herald', map: mmss(ms(R.herald.spawn) - time), cls: soon(ms(R.herald.spawn) - time) });
      else if (time < ms(R.herald.despawn)) rows.push({ pit: 'baron', label: 'Héraut', icon: 'herald', map: mmss(ms(R.herald.despawn) - time), cls: 'up' });
    }

    const killed = obj.grubs.filter(k => k.t <= time).length;
    if (killed < R.grubs.count) {
      if (time < ms(R.grubs.spawn)) rows.push({ pit: 'baron', label: 'Larves', icon: 'grubs', map: mmss(ms(R.grubs.spawn) - time), cls: soon(ms(R.grubs.spawn) - time) });
      else if (time < ms(R.grubs.despawn)) rows.push({ pit: 'baron', label: 'Larves', icon: 'grubs', map: `${killed}/${R.grubs.count} · ${mmss(ms(R.grubs.despawn) - time)}`, cls: 'up' });
    }

    const doneBarons = obj.barons.filter(k => k.t <= time);
    rows.push(untilOrPresent('baron', 'Baron', doneBarons.length ? doneBarons[doneBarons.length - 1].t + ms(R.baron.respawn) : ms(R.baron.spawn), 'baron'));
    return rows;
  }

  // Pastilles de timer posées sur les fosses, empilées vers le haut.
  function drawObjectiveTimers() {
    const COLORS = { up: '#5cd17a', soon: '#c89b3c', '': '#e6e6e6' };
    ctx.font = '600 21px system-ui, sans-serif'; ctx.textBaseline = 'middle';
    for (const [pit, [wx, wy]] of Object.entries(PITS)) {
      const x = px(wx), y = py(wy), rows = pitRows[pit] || [];
      ctx.lineWidth = 3; ctx.strokeStyle = 'rgba(230,230,230,.35)';
      ctx.beginPath(); ctx.arc(x, y, 12, 0, Math.PI * 2); ctx.stroke();
      rows.forEach((r, i) => {
        const icon = iconReady(r.icon), label = icon ? '' : `${r.label}  `, value = r.map;
        const iconW = icon ? 30 : 0;  // icône du jeu, sinon le nom en texte
        const w1 = iconW || ctx.measureText(label).width, w2 = value ? ctx.measureText(value).width : 0, pad = 8, w = w1 + w2 + pad * 2 + (icon && value ? 4 : 0), h = icon ? 36 : 30;
        const cx = Math.max(w / 2 + 4, Math.min(W - w / 2 - 4, x)), cy = y - 34 - i * (h + 5);
        ctx.fillStyle = 'rgba(15,20,25,.85)'; ctx.strokeStyle = 'rgba(159,176,195,.4)'; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.roundRect(cx - w / 2, cy - h / 2, w, h, 7); ctx.fill(); ctx.stroke();
        ctx.textAlign = 'left';
        if (icon) ctx.drawImage(icon, cx - w / 2 + pad, cy - 15, 30, 30);
        else { ctx.fillStyle = '#9fb0c3'; ctx.fillText(label, cx - w / 2 + pad, cy + 1); }
        ctx.fillStyle = COLORS[r.cls] || COLORS['']; ctx.fillText(value, cx - w / 2 + pad + w1 + (icon ? 4 : 0), cy + 1);
      });
    }
  }

  function buildHud() {
    $('rulesNote').textContent = 'Timers des objectifs affichés sur la carte. ' + data.rules.label + '.';
    for (const img of $('hud').querySelectorAll('img[data-ic]')) {  // icônes officielles ; masquées si absentes
      const url = (data.icons || {})[img.dataset.ic];
      img.hidden = !url;
      if (url) img.src = url;
    }
    const coin = (data.icons || {}).coin;
    for (const c of $('hud').querySelectorAll('.coin')) c.style.backgroundImage = coin ? `url(${coin})` : 'none';
    for (const id of ['hBlueDrakes', 'hRedDrakes']) delete $(id).dataset.key;
    lastSec = -1;
  }

  // Dragons pris par l'équipe, dans l'ordre, chacun avec l'icône de son élément ; bordure dorée dès l'âme (4 dragons).
  function renderDrakes(box, team) {
    const taken = [...obj.dragons, ...obj.elders].filter(k => k.team === team && k.t <= t).sort((a, b) => a.t - b.t);
    const key = taken.map(k => k.sub || k.name).join(',');
    if (box.dataset.key === key) return;
    box.dataset.key = key;
    box.replaceChildren();
    for (const k of taken) {
      const elder = k.sub === 'ELDER_DRAGON' || k.name === 'ELDER_DRAGON';
      const icons = data.icons || {}, url = icons[elder ? 'elder' : (icons[k.sub] ? k.sub : 'dragon')];
      if (!url) continue;
      const img = document.createElement('img'); img.src = url; img.alt = ''; img.title = `${fmt(k.t)}`;
      box.appendChild(img);
    }
    box.classList.toggle('soul', taken.filter(k => !(k.sub === 'ELDER_DRAGON' || k.name === 'ELDER_DRAGON')).length >= 4);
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
    const upTo = list => { const c = { 100: 0, 200: 0 }; for (const k of list) if (k.t <= t) c[k.team] = (c[k.team] || 0) + 1; return c; };
    const grubs = upTo(obj.grubs), heralds = upTo(obj.heralds), barons = upTo(obj.barons);
    const counters = { Kills: kills, Towers: towers, Grubs: grubs, Heralds: heralds, Barons: barons };
    for (const [side, team] of [['Blue', 100], ['Red', 200]]) {
      for (const [name, c] of Object.entries(counters)) {
        const b = $(`h${side}${name}`); b.textContent = c[team] || 0;
        if (name !== 'Kills') b.parentElement.classList.toggle('zero', !c[team]);  // objectif pas encore pris : grisé
      }
      renderDrakes($(`h${side}Drakes`), team);
      $(`h${side}Gold`).textContent = kgold(gold[team]);
    }
    // or : l'équipe en avance est mise en évidence et le signe pointe vers elle (bleu > rouge, ou bleu < rouge)
    const diff = gold[100] - gold[200], even = Math.abs(diff) < 50, lead = even ? '' : diff > 0 ? 'blue' : 'red';
    $('hBlueGoldBox').classList.toggle('lead', lead === 'blue'); $('hRedGoldBox').classList.toggle('lead', lead === 'red');
    $('hSign').textContent = even ? '=' : diff > 0 ? '>' : '<';
    $('hSign').className = 'sign ' + lead;
    const el = $('hDiff');
    el.textContent = even ? 'égalité' : `${diff > 0 ? 'bleu' : 'rouge'} +${kgold(Math.abs(diff))}`;
    el.className = 'diff ' + lead;

    pitRows = { dragon: [], baron: [] };
    for (const r of objectiveRows(t)) pitRows[r.pit].push(r);
    updateRoster();
  }

  // Dernier état connu à l'instant `time` dans une liste triée [{t, ...}] (null avant le premier).
  function lastBefore(list, time) {
    let found = null;
    for (const e of list || []) { if (e.t > time) break; found = e; }
    return found;
  }

  // Panneau des joueurs : niveau, KDA, objets, balise, Smite à l'instant courant (une fois par seconde de jeu),
  // puis, entre chaque duel de rôle, les deux golds avec > < ou =.
  function updateRoster() {
    for (const p of data.players) {
      const row = rows[p.id];
      if (!row) continue;
      const k = (killsBy[p.id] || []).filter(x => x <= t).length, d = (deathsAt[p.id] || []).filter(x => x <= t).length;
      const a = (assistsBy[p.id] || []).filter(x => x <= t).length;
      row.kda.textContent = `${k}/${d}/${a}`;
      row.cs.textContent = Math.round(valueAt(csSeries[p.id], t));  // farm à la minute près, interpolé
      // mort : icône grisée avec le décompte de réapparition (estimé), comme sur la carte
      const dead = (deathsBy[p.id] || []).find(x => t >= x.t && t < x.respawn);
      row.card.classList.toggle('dead', !!dead);
      row.rs.textContent = dead ? Math.ceil((dead.respawn - t) / 1000) : '';
      const lv = lastBefore(levelSeries[p.id], t);
      row.lv.textContent = lv ? lv.v : 1;
      const snap = lastBefore(invBy[p.id], t), ids = snap ? snap.items : [];
      const key = ids.join(',');
      if (key !== row.itemKey) {
        row.itemKey = key;
        renderItems(row.items, ids.filter(id => !TRINKETS.includes(id) && id !== CONTROL_WARD));
        renderTrinket(row, ids.filter(id => TRINKETS.includes(id)).pop(), ids.filter(id => id === CONTROL_WARD).length);
      }
      // Smite : devient primordial (icône aux couleurs du familier) quand le familier de jungle est consommé
      const up = smiteBy[p.id], primal = up && t >= up.t;
      if (row.smite && row.smitePrimal !== !!primal) {
        row.smitePrimal = !!primal;
        const url = primal && (data.icons || {})['smite_' + up.pet];
        if (url) row.smite.src = url; else row.smite.src = row.smiteBase;
        row.smite.title = primal ? `Smite primordial (${PET_NAME[up.pet] || 'familier'}, à ${fmt(up.t)}) : le familier de jungle est arrivé à son évolution finale`
          : row.smiteName;
      }
    }
    for (const pr of pairs) {
      if (!pr.b || !pr.r) continue;
      const gb = valueAt(goldSeries[pr.b.id], t), gr = valueAt(goldSeries[pr.r.id], t), diff = gb - gr;
      const even = Math.abs(diff) < 50, lead = even ? '' : diff > 0 ? 'blue' : 'red';
      pr.gB.textContent = kgold(gb); pr.gR.textContent = kgold(gr);
      pr.gB.classList.toggle('lead', lead === 'blue'); pr.gR.classList.toggle('lead', lead === 'red');
      pr.sign.textContent = even ? '=' : diff > 0 ? '>' : '<';
      pr.sign.className = 'sign ' + lead;
      pr.mid.title = `Or : ${Math.round(gb).toLocaleString('fr-FR')} contre ${Math.round(gr).toLocaleString('fr-FR')}`;
    }
  }

  // Objets identiques regroupés (potions...) ; au moins 6 emplacements pour garder une hauteur stable.
  function renderItems(box, ids) {
    const counts = new Map();
    for (const id of ids) counts.set(id, (counts.get(id) || 0) + 1);
    box.replaceChildren();
    for (const [id, n] of counts) {
      const info = (data.items || {})[id] || {}, slot = document.createElement('span');
      slot.className = 'slot'; slot.title = info.name || `Objet ${id}`;
      if (info.icon) { const img = document.createElement('img'); img.src = info.icon; img.alt = info.name || ''; slot.appendChild(img); }
      if (n > 1) { const c = document.createElement('i'); c.textContent = n; slot.appendChild(c); }
      box.appendChild(slot);
    }
    for (let i = counts.size; i < 6; i++) { const e = document.createElement('span'); e.className = 'slot empty'; box.appendChild(e); }
  }

  // Emplacement de balise : ward, deward ou balise bleue (bordure et nom selon le type) ; les balises de contrôle (roses)
  // du joueur sont comptées dans une pastille dessus.
  function renderTrinket(row, id, pink) {
    const info = id ? (data.items || {})[id] || {} : null, kind = id ? TRINKET_KIND[id] : null;
    row.trinket.className = 'slot trinket' + (id ? ' ' + (kind ? kind[0] : '') : ' empty');
    row.trinket.title = (kind ? kind[1] : id ? (info.name || `Objet ${id}`) : 'Pas de balise') +
      (pink ? ` · ${pink} balise${pink > 1 ? 's' : ''} de contrôle` : '');
    const kids = [];
    if (info && info.icon) { const img = document.createElement('img'); img.src = info.icon; img.alt = info.name || ''; kids.push(img); }
    row.pink.textContent = pink; row.pink.hidden = !pink;
    kids.push(row.pink);
    row.trinket.replaceChildren(...kids);
  }

  function drawStructures() {
    for (const st of structures) {
      const x = px(st.x), y = py(st.y), color = TEAM_COLOR[st.team];
      const down = st.downAt !== null && t >= st.downAt && (st.kind === 'tower' || t < st.downAt + INHIB_RESPAWN);
      if (st.kind === 'nexus') {
        ctx.lineWidth = 5; ctx.strokeStyle = color; ctx.beginPath(); ctx.arc(x, y, 14, 0, Math.PI * 2); ctx.stroke();
      } else if (st.kind === 'tower') {
        ctx.beginPath(); ctx.arc(x, y, down ? 6 : 8, 0, Math.PI * 2);
        if (down) { ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(159,176,195,.45)'; ctx.stroke(); }
        else { ctx.fillStyle = color; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = '#0f1419'; ctx.stroke(); }
      } else {  // inhibiteur : losange, creux tant qu'il est détruit (réapparition après 5 min)
        ctx.beginPath(); ctx.moveTo(x, y - 10); ctx.lineTo(x + 10, y); ctx.lineTo(x, y + 10); ctx.lineTo(x - 10, y); ctx.closePath();
        if (down) { ctx.lineWidth = 2; ctx.strokeStyle = 'rgba(159,176,195,.55)'; ctx.stroke(); }
        else { ctx.fillStyle = color; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = '#0f1419'; ctx.stroke(); }
      }
    }
  }

  // Croix à l'endroit de la mort (tant que le joueur attend sa réapparition), avec la mini-icône du champion.
  function drawDeathMarker(p, d) {
    const x = px(d.x), y = py(d.y), r = 11;
    for (const [w, c] of [[9, 'rgba(15,20,25,.9)'], [5, TEAM_COLOR[p.team]]]) {
      ctx.lineWidth = w; ctx.strokeStyle = c; ctx.lineCap = 'round';
      ctx.beginPath(); ctx.moveTo(x - r, y - r); ctx.lineTo(x + r, y + r); ctx.moveTo(x + r, y - r); ctx.lineTo(x - r, y + r); ctx.stroke();
    }
    ctx.lineCap = 'butt';
    const img = images[p.id];
    if (img && img.complete && img.naturalWidth) {
      ctx.save(); ctx.beginPath(); ctx.arc(x, y - 30, 11, 0, Math.PI * 2); ctx.clip();
      ctx.drawImage(img, x - 11, y - 41, 22, 22); ctx.restore();
      ctx.lineWidth = 3; ctx.strokeStyle = TEAM_COLOR[p.team]; ctx.beginPath(); ctx.arc(x, y - 30, 11, 0, Math.PI * 2); ctx.stroke();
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

  // Canalisation : anneau violet qui pulse + arc de progression. Arrivée : disque et cercle violets, trait pointillé depuis l'origine.
  function drawTeleport(p, x, y, R) {
    const list = tpBy[p.id] || [];
    const channel = list.find(r => t >= r.start && t < r.land);
    if (channel) {
      const pulse = (performance.now() % 900) / 900, progress = (t - channel.start) / (channel.land - channel.start);
      ctx.lineWidth = 3; ctx.strokeStyle = `rgba(179,107,255,${0.8 * (1 - pulse)})`;
      ctx.beginPath(); ctx.arc(x, y, R + 8 + pulse * 22, 0, Math.PI * 2); ctx.stroke();
      ctx.lineWidth = 5; ctx.strokeStyle = TP_COLOR;
      ctx.beginPath(); ctx.arc(x, y, R + 9, -Math.PI / 2, -Math.PI / 2 + progress * Math.PI * 2); ctx.stroke();
      return;
    }
    const done = list.find(r => t >= r.land && t < r.land + TP_AFTERGLOW_MS);
    if (!done) return;
    const age = t - done.land, k = age / TP_AFTERGLOW_MS, grow = Math.min(age / 1200, 1);
    const from = posAt(p.id, done.start);
    if (from && age < 2500) {
      ctx.setLineDash([8, 8]); ctx.lineWidth = 2.5; ctx.strokeStyle = `rgba(179,107,255,${0.7 * (1 - age / 2500)})`;
      ctx.beginPath(); ctx.moveTo(px(from.x), py(from.y)); ctx.lineTo(x, y); ctx.stroke(); ctx.setLineDash([]);
    }
    ctx.fillStyle = `rgba(179,107,255,${0.35 * (1 - k)})`;
    ctx.beginPath(); ctx.arc(x, y, R + 6 + grow * 30, 0, Math.PI * 2); ctx.fill();
    ctx.lineWidth = 4; ctx.strokeStyle = `rgba(179,107,255,${1 - k})`;
    ctx.beginPath(); ctx.arc(x, y, R + 6 + grow * 30, 0, Math.PI * 2); ctx.stroke();
  }

  function draw() {
    ctx.clearRect(0, 0, W, W);
    if (data) { updateHud(); updateFeed(); }
    if (mapImg && mapImg.complete && mapImg.naturalWidth) ctx.drawImage(mapImg, view.ox, view.oy, W * view.s, W * view.s);
    else { ctx.fillStyle = '#0b0f14'; ctx.fillRect(0, 0, W, W); }
    if (!data) return;

    if ($('mStructs').checked) drawStructures();

    {
      ctx.lineWidth = 3; ctx.lineJoin = 'round';
      for (const p of data.players) {
        if (hidden.has(p.id) || trailOff.has(p.id)) continue;  // traînée coupée pour ce joueur
        const from = Math.max(0, t - TRAIL_MS), start = posAt(p.id, from), cur = posAt(p.id, t);
        if (!start) continue;
        ctx.strokeStyle = TEAM_COLOR[p.team] + '99';
        ctx.beginPath();
        ctx.moveTo(px(start.x), py(start.y));
        // on suit les points du trajet eux-mêmes (pas d'échantillonnage : un coin de mur ne serait pas coupé) ;
        // le crayon est levé aux téléportations (rappel, mort, TP)
        for (const n of series[p.id]) {
          if (n.t <= from) continue;
          if (n.t >= t) break;
          if (n.jump) ctx.moveTo(px(n.x), py(n.y)); else ctx.lineTo(px(n.x), py(n.y));
        }
        ctx.lineTo(px(cur.x), py(cur.y));
        ctx.stroke();
      }
    }

    if ($('mEvents').checked) drawObjectiveTimers();

    if ($('mEvents').checked) {
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (const ev of data.events) {
        const age = t - ev.t;
        if (age < 0 || age > EVENT_MS) continue;
        ctx.globalAlpha = 1 - age / EVENT_MS;
        const x = px(ev.x), y = py(ev.y);
        if (ev.type === 'kill') continue;  // remplacé par la croix de mort du joueur
        let label = '', color = '#ff6b6b', size = 26;
        if (ev.type === 'monster') {
          const icon = iconReady(monsterIcon(ev));
          if (icon) {  // icône du jeu sur un fond sombre
            ctx.fillStyle = 'rgba(15,20,25,.8)'; ctx.beginPath(); ctx.arc(x, y, 25, 0, Math.PI * 2); ctx.fill();
            ctx.drawImage(icon, x - 22, y - 22, 44, 44);
            continue;
          }
          label = MONSTER_LETTER[ev.name] || 'M'; color = '#c89b3c'; size = 34;
        }
        if (ev.type === 'building') { label = BUILDING_LETTER[ev.name] || 'B'; color = '#e6e6e6'; size = 30; }
        ctx.fillStyle = 'rgba(15,20,25,.75)';
        ctx.beginPath(); ctx.arc(x, y, size * .62, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = color; ctx.font = `700 ${size * .8}px system-ui, sans-serif`;
        ctx.fillText(label, x, y + 1);
      }
      ctx.globalAlpha = 1;
    }

    for (const p of data.players) {
      if (hidden.has(p.id)) continue;
      const d = (deathsBy[p.id] || []).find(x => t >= x.t && t < x.respawn);
      if (d) drawDeathMarker(p, d);
    }

    const R = 22;
    for (const p of data.players) {
      if (hidden.has(p.id)) continue;
      const cur = posAt(p.id, t);
      if (!cur) continue;
      const x = px(cur.x), y = py(cur.y);
      const dead = (deathsBy[p.id] || []).find(d => t >= d.t && t < d.respawn);
      if (!dead) { drawRecall(p, x, y, R); drawTeleport(p, x, y, R); }
      ctx.globalAlpha = dead ? 0.45 : 1;
      ctx.save();
      ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.closePath(); ctx.clip();
      const img = images[p.id];
      if (img && img.complete && img.naturalWidth) ctx.drawImage(img, x - R, y - R, R * 2, R * 2);
      else { ctx.fillStyle = TEAM_COLOR[p.team]; ctx.fillRect(x - R, y - R, R * 2, R * 2); }
      ctx.restore();
      ctx.lineWidth = 4; ctx.strokeStyle = TEAM_COLOR[p.team];
      ctx.beginPath(); ctx.arc(x, y, R, 0, Math.PI * 2); ctx.stroke();
      ctx.globalAlpha = 1;
      if (dead) {  // secondes avant la réapparition (estimée)
        ctx.fillStyle = '#e6e6e6'; ctx.font = '700 20px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.strokeStyle = 'rgba(15,20,25,.9)'; ctx.lineWidth = 4;
        const label = String(Math.ceil((dead.respawn - t) / 1000));
        ctx.strokeText(label, x, y); ctx.fillText(label, x, y);
      }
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

  function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; }

  // Boutons de traînée et case générale (cochée seulement si tous les joueurs ont leur traînée).
  function syncTrails() {
    for (const p of data.players) if (rows[p.id]) rows[p.id].trail.classList.toggle('on', !trailOff.has(p.id));
    $('mTrails').checked = trailOff.size === 0;
  }

  // Rang solo/duo ACTUEL du joueur (pas celui qu'il avait pendant la partie) : pastille colorée à côté du champion.
  const TIER = { IRON: ['Fer', 'I'], BRONZE: ['Bronze', 'B'], SILVER: ['Argent', 'S'], GOLD: ['Or', 'G'], PLATINUM: ['Platine', 'P'], EMERALD: ['Émeraude', 'E'],
    DIAMOND: ['Diamant', 'D'], MASTER: ['Maître', 'M'], GRANDMASTER: ['Grand maître', 'GM'], CHALLENGER: ['Challenger', 'C'] };
  const DIV = { I: 1, II: 2, III: 3, IV: 4 };
  function rankBadge(r) {
    if (!r) return null;
    const b = el('small', 'rk');
    if (!r.tier || !TIER[r.tier]) { b.textContent = '—'; b.classList.add('unranked'); b.title = 'Non classé en solo/duo'; return b; }
    const apex = ['MASTER', 'GRANDMASTER', 'CHALLENGER'].includes(r.tier);
    b.classList.add('t-' + r.tier.toLowerCase());
    b.textContent = TIER[r.tier][1] + (apex ? '' : DIV[r.division] || '') + ` ${r.lp} LP`;
    const games = r.wins + r.losses;
    b.title = `${TIER[r.tier][0]}${apex ? '' : ' ' + r.division}, ${r.lp} LP · solo/duo actuel` + (games ? ` · ${r.wins}V ${r.losses}D (${Math.round(100 * r.wins / games)} %)` : '');
    return b;
  }

  function playerCard(p, team) {
    const card = el('div', 'pl ' + (team === 100 ? 'blue' : 'red'));
    card.style.setProperty('--team', TEAM_COLOR[team]);
    // ligne du haut : icône (clic = afficher / masquer), nom, sorts d'invocateur, KDA
    const top = el('div', 'pl-top');
    const ico = el('button', 'pl-ico'); ico.type = 'button'; ico.title = 'Afficher / masquer ce joueur sur la carte';
    if (p.icon) { const img = el('img'); img.src = p.icon; img.alt = p.champion; ico.appendChild(img); }
    const lv = el('span', 'lv', '1'); ico.appendChild(lv);
    const who = el('span', 'who');
    const nm = el('span', 'nm', p.champion), rk = rankBadge(p.rank);
    who.append(rk ? (nm.append(rk), nm) : nm, el('small', '', p.name && (p.tag ? `${p.name}#${p.tag}` : p.name)));
    const spells = el('span', 'pl-spells');
    let smite = null, smiteBase = '', smiteName = '';
    for (const sp of p.spells || []) {
      if (!sp.icon) continue;
      const img = el('img'); img.src = sp.icon; img.alt = sp.name; img.title = sp.name + (sp.id === 12 ? ' (TP : détecté sur la carte)' : ''); spells.appendChild(img);
      if (sp.id === SMITE) { smite = img; smiteBase = sp.icon; smiteName = sp.name; }
    }
    const kda = el('span', 'kda', '0/0/0'); kda.title = 'Kills / morts / assistances';
    const cs = el('span', 'cs', '0'); cs.title = 'Farm : sbires + monstres de la jungle (à la minute près)';
    const rs = el('span', 'rs'); rs.title = 'Réapparition estimée dans (secondes)'; ico.appendChild(rs);
    const stats = el('span', 'pl-stats'); stats.append(kda, cs);
    top.append(ico, who, spells, stats);
    // ligne du bas : objets, emplacement de balise (avec le score de vision), traînée
    const bot = el('div', 'pl-bot');
    const items = el('span', 'pl-items');
    const trinket = el('span', 'slot trinket empty'), pink = el('i', 'pink', '0');
    pink.hidden = true; trinket.appendChild(pink);
    const trail = el('button', 'pl-trail', '〰'); trail.type = 'button'; trail.title = 'Afficher / masquer la traînée de ce joueur';
    bot.append(items, trinket, trail);
    card.append(top, bot);
    ico.addEventListener('click', () => { hidden.has(p.id) ? hidden.delete(p.id) : hidden.add(p.id); card.classList.toggle('off'); draw(); });
    trail.addEventListener('click', () => { trailOff.has(p.id) ? trailOff.delete(p.id) : trailOff.add(p.id); syncTrails(); draw(); });
    rows[p.id] = { card, kda, cs, rs, lv, items, trinket, pink, trail, smite, smiteBase, smiteName, smitePrimal: false, itemKey: null };
    return card;
  }

  // Un duel par rôle : le joueur de l'équipe bleue face à celui de l'équipe rouge, golds et signe au milieu.
  function buildRoster() {
    const box = $('roster');
    box.replaceChildren(); rows = {}; pairs = [];
    const team = id => data.players.filter(p => p.team === id)
      .sort((a, b) => (ROLE_ORDER[a.position] ?? 9) - (ROLE_ORDER[b.position] ?? 9));
    const blue = team(100), red = team(200);
    const head = el('div', 'duel duel-head');
    head.append(el('h3', 'blue', 'Équipe bleue'), el('span'), el('h3', 'red', 'Équipe rouge'));
    box.appendChild(head);
    for (let i = 0; i < Math.max(blue.length, red.length); i++) {
      const b = blue[i], r = red[i], duel = el('div', 'duel');
      const mid = el('div', 'duel-mid'), gB = el('b', 'g'), sign = el('span', 'sign'), gR = el('b', 'g');
      const line = el('div', 'duel-gold'); line.append(gB, sign, gR);
      const pos = (b || r).position, roleIcon = (data.icons || {})['role_' + pos];
      let tag;
      if (roleIcon) { tag = el('img', 'role'); tag.src = roleIcon; tag.alt = ROLE_LABEL[pos] || ''; } else tag = el('small', 'role', ROLE_LABEL[pos] || '');
      tag.title = ROLE_LABEL[pos] || '';
      mid.append(tag, line);
      duel.append(b ? playerCard(b, 100) : el('div'), mid, r ? playerCard(r, 200) : el('div'));
      pairs.push({ b, r, gB, gR, sign, mid });
      box.appendChild(duel);
    }
  }

  async function show(d) {
    await loadNav();  // murs ; sans eux (fichier absent), les trajets restent en ligne droite
    data = d; hidden = new Set(); trailOff = new Set(d.players.map(p => p.id));  // aucune traînée par défaut
    series = {}; goldSeries = {}; images = {}; teamOf = {};
    killsBy = {}; deathsAt = {}; assistsBy = {}; levelSeries = {}; csSeries = {}; invBy = {}; smiteBy = {}; view = { s: 1, ox: 0, oy: 0 };
    for (const p of d.players) teamOf[p.id] = p.team;
    for (const f of d.frames) {
      for (const [pid, [x, y]] of Object.entries(f.p)) (series[pid] ||= []).push({ t: f.t, x, y });
      for (const [pid, g] of Object.entries(f.g || {})) (goldSeries[pid] ||= []).push({ t: f.t, v: g });
      for (const [pid, v] of Object.entries(f.lv || {})) (levelSeries[pid] ||= []).push({ t: f.t, v });
      for (const [pid, v] of Object.entries(f.cs || {})) (csSeries[pid] ||= []).push({ t: f.t, v });
    }
    for (const [pid, snaps] of Object.entries(d.inventories || {})) invBy[pid] = snaps.map(([ts, items]) => ({ t: ts, items }));
    for (const e of d.events) {  // KDA : kills du tueur, morts de la victime, assistances (exécution : pas de tueur)
      if (e.type !== 'kill') continue;
      if (e.killer) (killsBy[e.killer] ||= []).push(e.t);
      if (e.victim) (deathsAt[e.victim] ||= []).push(e.t);
      for (const a of e.assists || []) (assistsBy[a] ||= []).push(e.t);    }
    applyRecalls();
    applyDeaths();
    applyFights();
    applyTeleports();
    applyRoutes();
    buildStructures();
    loadIcons();
    for (const s of d.smites || []) smiteBy[s.pid] = s;
    prepareObjectives();
    for (const p of d.players) if (p.icon) { const img = new Image(); img.onload = draw; img.src = p.icon; images[p.id] = img; }
    mapImg = null;
    if (d.map) { mapImg = new Image(); mapImg.onload = draw; mapImg.src = d.map; }
    endT = d.frames[d.frames.length - 1].t;
    $('mTime').max = endT;
    $('viewer').hidden = false;
    buildRoster();
    syncTrails();
    buildHud();
    setPlaying(false);
    setTime(0);
  }

  // ----- chargement -----
  const msg = (text, cls = '') => { setMessage($('mMsg'), text); $('mMsg').className = 'note ' + cls; };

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
        await show(d);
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
  $('mTrails').addEventListener('change', () => {  // toutes les traînées ou aucune
    if (!data) return;
    trailOff = $('mTrails').checked ? new Set() : new Set(data.players.map(p => p.id));
    syncTrails(); draw();
  });
  // Zoom : molette (autour du curseur), glisser pour déplacer, double-clic pour réinitialiser, boutons de cadrage.
  canvas.addEventListener('wheel', e => {
    if (!data) return;
    e.preventDefault();
    const [sx, sy] = canvasPoint(e);
    zoomAt(e.deltaY < 0 ? 1.25 : 0.8, sx, sy);
  }, { passive: false });
  let drag = null;
  canvas.addEventListener('pointerdown', e => {
    if (!data || view.s === 1) return;
    drag = { x: e.clientX, y: e.clientY }; canvas.setPointerCapture(e.pointerId); canvas.classList.add('grabbing');
  });
  canvas.addEventListener('pointermove', e => {
    if (!drag) return;
    const k = W / canvas.getBoundingClientRect().width;
    view.ox += (e.clientX - drag.x) * k; view.oy += (e.clientY - drag.y) * k;
    drag = { x: e.clientX, y: e.clientY };
    clampView(); draw();
  });
  const endDrag = () => { drag = null; canvas.classList.remove('grabbing'); };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('dblclick', () => { if (data) focusOn(...FOCUS.all); });
  for (const b of document.querySelectorAll('[data-focus]')) b.addEventListener('click', () => focusOn(...FOCUS[b.dataset.focus]));
  $('mZoomIn').addEventListener('click', () => zoomAt(1.5, W / 2, W / 2));
  $('mZoomOut').addEventListener('click', () => zoomAt(1 / 1.5, W / 2, W / 2));
  $('mEvents').addEventListener('change', draw);
  $('mStructs').addEventListener('change', draw);
  $('mFeed').addEventListener('change', draw);
  document.addEventListener('keydown', e => {
    if (e.code === 'Space' && data && !['INPUT', 'SELECT', 'TEXTAREA', 'BUTTON'].includes(document.activeElement.tagName)) {
      e.preventDefault(); setPlaying(!playing);
    }
  });
  draw();
})();
