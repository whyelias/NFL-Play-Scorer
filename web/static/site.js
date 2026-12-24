const root = document.documentElement;
const button = document.getElementById("theme");
button.hidden = false;
button.addEventListener("click", () => {
  const dark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("theme", root.dataset.theme); } catch {}
});

// On a phone the week strip scrolls sideways: start it at the week being shown.
const week = document.querySelector(".weeks [aria-current]");
if (week) {
  const strip = week.parentElement;
  strip.scrollLeft = week.offsetLeft - (strip.clientWidth - week.offsetWidth) / 2;
}
