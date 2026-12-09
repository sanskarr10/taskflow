// Runs before first paint so a saved theme never flashes the wrong colours.
try {
  var saved = localStorage.getItem("theme");
  if (saved === "dark" || saved === "light") document.documentElement.dataset.theme = saved;
} catch (e) {
  /* storage unavailable: fall back to the system setting */
}
