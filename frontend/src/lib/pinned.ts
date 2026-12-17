/*
 * Pages whose boxes, search and filters stay on top while a list scrolls under them (`.pinned-top` in layout.css):
 * KPIs and the Overview.
 */

/** Scrolled down a list: a new choice shows its list from the start, just under the controls that stay on top */
export function listToStart(id: string): void {
  const list = document.getElementById(id);
  const top = list?.previousElementSibling;
  if (!list || !top) return;
  const strip = top.getBoundingClientRect();
  if (list.getBoundingClientRect().top >= strip.bottom) return;
  list.style.scrollMarginTop = `${strip.height + 8}px`; // the strip is taller when its controls wrap
  list.scrollIntoView({ block: "start" });
}
