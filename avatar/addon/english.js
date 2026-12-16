// Shows the avatar engine's page in English. The engine writes its panel, buttons, tooltips and messages in
// Japanese; this script replaces those texts in the page as they appear, and changes nothing else: the engine's
// code, the names it works with (the `data-name` of an expression button) and the model stay as they are.
// The table comes from /hub/english.json: avatar/addon/english.json plus the character's own [english] texts.
(() => {
  const JP = /[぀-ヿ㐀-鿿]/;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE']);
  const ATTRS = ['title', 'placeholder', 'aria-label'];
  let table = { exact: {}, regex: [], prefix: [], parts: [] };

  function translate(text) {
    if (!JP.test(text)) return text;
    const core = text.trim();
    const lead = text.slice(0, text.indexOf(core)), tail = text.slice(text.indexOf(core) + core.length);
    let out = table.exact[core];
    if (out === undefined) {
      for (const [pattern, english] of table.regex) {
        const found = core.match(pattern);
        if (found) { out = english.replace(/\$(\d)/g, (_, i) => translate(found[+i] || '')); break; }
      }
    }
    if (out === undefined) for (const [start, english] of table.prefix) if (core.startsWith(start)) { out = english; break; }
    if (out === undefined && /\s/.test(core)) {   // words with spaces between them, each its own entry ("あ う")
      const words = core.split(/(\s+)/);
      if (words.every((w) => !JP.test(w) || table.exact[w] !== undefined)) out = words.map((w) => (table.exact[w] !== undefined ? table.exact[w] : w)).join('');
    }
    if (out === undefined) { out = core; for (const [ja, english] of table.parts) out = out.split(ja).join(english); }
    return lead + out + tail;
  }

  function fix(node) {
    if (node.nodeType === 3) {
      const before = node.nodeValue, after = translate(before);
      if (after !== before) node.nodeValue = after;
      return;
    }
    if (node.nodeType !== 1 || SKIP.has(node.tagName)) return;
    for (const name of ATTRS) {
      const value = node.getAttribute(name);
      if (value && JP.test(value)) { const after = translate(value); if (after !== value) node.setAttribute(name, after); }
    }
    for (const child of node.childNodes) fix(child);
  }

  function start() {
    fix(document.body);
    new MutationObserver((changes) => {
      for (const change of changes) {
        if (change.type === 'characterData') fix(change.target);
        else if (change.type === 'attributes') fix(change.target);
        else for (const added of change.addedNodes) fix(added);
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
  }

  const model = new URLSearchParams(location.search).get('model') || '';
  window.__hubEnglish = { translate, get table() { return table; }, set table(value) { table = value; } };
  if (typeof fetch === 'function' && /^https?:$/.test(location.protocol)) {
    fetch('/hub/english.json?model=' + encodeURIComponent(model), { cache: 'no-store' })
      .then((answer) => answer.json())
      .then((loaded) => {
        table = { exact: loaded.exact || {}, regex: (loaded.regex || []).map(([p, e]) => [new RegExp(p), e]), prefix: loaded.prefix || [], parts: loaded.parts || [] };
        if (document.body) start(); else addEventListener('DOMContentLoaded', start);
      })
      .catch(() => {});
  }
})();
