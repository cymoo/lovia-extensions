// The page's only way of making DOM: swap this module to draw with a
// framework (window.lovia.preact) without touching view.js's logic.

/** An element: `props` are its properties, `children` nodes or text (falsy ones skipped). */
export function h(tag, props, ...children) {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
  return el;
}

/** Add a stylesheet once, by id. */
export function style(id, css) {
  if (!document.getElementById(id)) document.head.append(h('style', { id, textContent: css }));
}
