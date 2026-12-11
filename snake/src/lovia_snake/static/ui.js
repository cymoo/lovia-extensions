// The one place the view builds its DOM: plain elements, which a canvas game
// needs no more than. Moving to `lovia.preact` (lovia 0.9.444+) would change
// only this file.

/**
 * An element: `h('p', { class: 'x', onClick: fn }, 'text', child)`.
 * @param {string} tag
 * @param {Record<string, unknown>} [props]
 * @param {...(Node | string | null | false)} children
 */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value == null || value === false) continue;
    if (key.startsWith('on')) el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === 'class') el.className = String(value);
    else el.setAttribute(key, value === true ? '' : String(value));
  }
  el.append(...children.filter((c) => c != null && c !== false));
  return el;
}
