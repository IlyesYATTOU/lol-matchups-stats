// Parties perso : envoie chaque .rofl en entier (enregistré en base) et affiche le tableau des scores du dernier.
(() => {
  const $ = id => document.getElementById(id);

  const log = text => {
    const line = document.createElement('p');
    line.textContent = text;
    $('cMsg').append(line);
    return line;
  };

  // Bloc « Rôle » : un seul duel affiché, choisi par l'équipe alliée et le rôle.
  $('cResult').addEventListener('click', e => {
    const button = e.target.closest('button[data-side], button[data-role]');
    if (!button) return;
    const block = button.closest('.roles-block');
    Object.assign(block.dataset, button.dataset);
    block.querySelectorAll('button[data-side], button[data-role]').forEach(b => {
      const kind = 'side' in b.dataset ? 'side' : 'role';
      b.setAttribute('aria-pressed', String(b.dataset[kind] === block.dataset[kind]));
    });
    block.querySelectorAll('.duel').forEach(d => {
      d.hidden = d.dataset.for !== `${block.dataset.side}-${block.dataset.role}`;
    });
  });

  $('cForm').addEventListener('submit', async e => {
    e.preventDefault();
    const files = [...$('cFile').files];
    if (!files.length) return;
    $('cBtn').disabled = true;
    $('cMsg').textContent = '';
    $('cResult').innerHTML = '';
    for (const file of files) {
      const line = log(`${file.name} : analyse en cours…`);
      const body = new FormData();
      body.append('file', file);
      try {
        const data = await (await fetch('/api/custom', { method: 'POST', body })).json();
        line.textContent = `${file.name} : ${data.message}`;
        if (data.ok) $('cResult').innerHTML = data.html;  // fragment rendu et échappé par le serveur
      } catch {
        line.textContent = `${file.name} : import impossible, le serveur a refusé le fichier ou ne répond pas.`;
      }
    }
    $('cBtn').disabled = false;
  });
})();
