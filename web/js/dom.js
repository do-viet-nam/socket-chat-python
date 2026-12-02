import {
  UI
} from './state.js';
const $ = id => document.getElementById(id);
const icon = name => {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const u = document.createElementNS(s.namespaceURI, 'use');
  u.setAttribute('href', '#i-' + name);
  s.append(u);
  return s;
};
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

function toast(text) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(UI.toastTimer);
  UI.toastTimer = setTimeout(() => $('toast').hidden = true, 4200);
}

function avatar(node, name, group = false, online = false, extra = '') {
  const hash = [...name].reduce((a, c) => a + c.codePointAt(0), 0);
  node.className = 'avatar ' + (group ? 'group-avatar' : 'color-' + hash % 6) + (online ? ' online' : '') + (extra ? ' ' + extra : '');
  node.replaceChildren(group ? icon('people') : document.createTextNode(name.slice(0, 2).toUpperCase()));
}

function button(text, fn, cls = 'secondary-btn') {
  const b = el('button', cls, text);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
export {
  $,
  icon,
  el,
  toast,
  avatar,
  button
};
