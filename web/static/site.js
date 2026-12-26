const root = document.documentElement;
const button = document.getElementById("theme");
button.hidden = false;
function switchTheme() {
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("theme", root.dataset.theme); } catch {}
}
const calm = matchMedia("(prefers-reduced-motion: reduce)");
button.addEventListener("click", () => {
  if (!document.startViewTransition || calm.matches) return switchTheme();
  root.classList.add("switching");
  // A second press during the fade cuts the first one short, which is fine.
  document.startViewTransition(switchTheme).ready.catch(() => {});
});

// Links within the page scroll there smoothly. Arriving from another page still jumps straight to the spot.
document.addEventListener("click", (event) => {
  if (event.target.closest('a[href^="#"]')) root.classList.add("gliding");
});

// On a phone the week strip scrolls sideways: start it at the week being shown.
const week = document.querySelector(".weeks [aria-current]");
if (week) {
  const strip = week.parentElement;
  strip.scrollLeft = week.offsetLeft - (strip.clientWidth - week.offsetWidth) / 2;
}
