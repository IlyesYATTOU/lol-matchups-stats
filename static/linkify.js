// Affiche un message en texte brut en rendant cliquables les adresses https:// (jamais d'innerHTML : le texte reste du texte).
window.setMessage = (el, text) => {
  el.replaceChildren();
  for (const part of String(text ?? '').split(/(https:\/\/[^\s)]+[^\s).,;])/)) {
    if (/^https:\/\//.test(part)) {
      const a = document.createElement('a');
      a.href = part; a.textContent = part; a.target = '_blank'; a.rel = 'noopener noreferrer';
      el.appendChild(a);
    } else if (part) {
      el.appendChild(document.createTextNode(part));
    }
  }
};
