// Liste déroulante filtrable de champions avec icônes. Attend window.CHAMPS = [{id, name, icon}].
(() => {
  const CHAMPS = window.CHAMPS || [];
  const byId = Object.fromEntries(CHAMPS.map(c => [c.id, c]));
  const norm = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

  document.querySelectorAll('.combo').forEach(box => {
    const hidden = box.querySelector('input[type=hidden]');
    const input = box.querySelector('.combo-input');
    const list = document.createElement('ul');
    list.className = 'combo-list';
    list.hidden = true;
    box.appendChild(list);
    let items = [], idx = -1;

    const setIcon = c => { input.style.backgroundImage = c ? `url("${c.icon}")` : 'none'; };
    const choose = c => {
      hidden.value = c ? c.id : '';
      input.value = c ? c.name : '';
      setIcon(c);
      list.hidden = true;
    };
    const render = () => {
      const q = norm(input.value.trim());
      items = [null, ...CHAMPS.filter(c => norm(c.name).includes(q) || norm(c.id).includes(q))];
      if (q) items = items.slice(1);
      idx = items.length ? 0 : -1;
      list.innerHTML = '';
      items.forEach((c, i) => {
        const li = document.createElement('li');
        if (i === idx) li.className = 'active';
        if (c) { const img = document.createElement('img'); img.src = c.icon; img.alt = ''; img.loading = 'lazy'; li.append(img, c.name); }
        else li.textContent = '— tous —';
        li.addEventListener('mousedown', e => { e.preventDefault(); choose(c); });
        list.appendChild(li);
      });
      list.hidden = false;
    };
    const highlight = () => {
      [...list.children].forEach((li, i) => li.classList.toggle('active', i === idx));
      list.children[idx]?.scrollIntoView({ block: 'nearest' });
    };

    if (byId[hidden.value]) choose(byId[hidden.value]);
    input.addEventListener('focus', () => { input.select(); render(); });
    input.addEventListener('input', render);
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { e.preventDefault(); if (list.hidden) render(); idx = Math.min(idx + 1, items.length - 1); highlight(); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); idx = Math.max(idx - 1, 0); highlight(); }
      else if (e.key === 'Enter' && !list.hidden) { e.preventDefault(); if (idx >= 0) choose(items[idx]); }
      else if (e.key === 'Escape') { list.hidden = true; }
    });
    input.addEventListener('blur', () => {
      list.hidden = true;
      // Texte invalide ou vidé : on revient à la sélection courante (ou « tous »).
      const cur = byId[hidden.value];
      input.value = cur ? cur.name : '';
      setIcon(cur);
    });
  });
})();
