// Bouton « Clé API » de la navbar + popup de saisie : état de la clé, remplacement sans rien effacer, « oublier » (POST).
(() => {
  const $ = id => document.getElementById(id);
  const overlay = $('keyOverlay'), input = $('keyInput'), msg = $('keyMsg'), submit = $('keyBtn');
  const nav = $('navKeyBtn'), locked = overlay.dataset.locked === '1';
  const LABEL = { ok: 'Clé valide', expired: 'Clé expirée', missing: 'Aucune clé', unknown: 'Clé non vérifiée' };

  function setState(state) {
    const label = LABEL[state] || LABEL.unknown;
    nav.dataset.state = state; $('navKeyLabel').textContent = label;
    $('keyState').dataset.state = state; $('keyState').textContent = label;
    $('keyForget').hidden = state === 'missing';
  }
  async function refresh() {
    try { setState((await (await fetch('/api/key/status')).json()).state); } catch { setState('unknown'); }
  }

  function setMsg(text, cls = '') { msg.className = 'msg ' + cls; setMessage(msg, text); }
  function open() { overlay.hidden = false; input.focus(); }
  function close() {
    if (locked) return;  // la page a besoin d'une clé valide
    overlay.hidden = true; input.value = ''; input.type = 'password'; $('keyEye').textContent = 'Voir'; setMsg('');
  }

  nav.addEventListener('click', open);
  if ($('keyClose')) $('keyClose').addEventListener('click', close);
  overlay.addEventListener('mousedown', e => { if (e.target === overlay) close(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !overlay.hidden) close(); });
  $('keyEye').addEventListener('click', () => {
    input.type = input.type === 'password' ? 'text' : 'password';
    $('keyEye').textContent = input.type === 'password' ? 'Voir' : 'Cacher';
    input.focus();
  });
  if (msg.dataset.initial) setMessage(msg, msg.dataset.initial);  // ex. clé expirée, avec son lien

  $('keyForget').addEventListener('click', async () => {
    if (!confirm("Oublier la clé enregistrée ? Elle sera retirée du fichier .env et la collecte en cours sera arrêtée.")) return;
    try { await fetch('/logout', { method: 'POST' }); } catch { /* la page se recharge de toute façon */ }
    location.reload();
  });

  $('keyForm').addEventListener('submit', async e => {
    e.preventDefault();
    submit.disabled = true;
    setMsg('Vérification auprès de Riot…');
    try {
      const r = await fetch('/api/key', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ key: input.value.trim() }) });
      const data = await r.json();
      if (data.ok) { setMsg(data.message, 'ok'); setState('ok'); location.reload(); return; }
      setMsg(data.message, 'err');
    } catch (err) {
      setMsg('Erreur réseau : ' + err, 'err');
    }
    submit.disabled = false;
  });

  refresh();
})();
