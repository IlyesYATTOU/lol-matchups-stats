// Parties perso : envoie le début et la fin du .rofl (les stats sont en fin de fichier) et affiche le tableau des scores.
(() => {
  const $ = id => document.getElementById(id);
  const CHUNK = 1024 * 1024;

  $('cForm').addEventListener('submit', async e => {
    e.preventDefault();
    const file = $('cFile').files[0];
    if (!file) return;
    const body = new FormData();
    body.append('filename', file.name);
    body.append('head', file.slice(0, CHUNK), 'head');
    body.append('tail', file.slice(Math.max(0, file.size - CHUNK)), 'tail');
    $('cBtn').disabled = true;
    $('cResult').innerHTML = '';
    $('cMsg').textContent = 'Lecture du replay…';
    try {
      const data = await (await fetch('/api/custom', { method: 'POST', body })).json();
      $('cMsg').textContent = data.ok ? '' : data.message;
      if (data.ok) $('cResult').innerHTML = data.html;  // fragment rendu et échappé par le serveur
    } catch {
      $('cMsg').textContent = "Import impossible : le serveur n'a pas répondu.";
    } finally {
      $('cBtn').disabled = false;
    }
  });
})();
