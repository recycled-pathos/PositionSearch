/* Sync color-scheme before CSS paint to prevent flash when inverted mode is enabled. */
try {
  if (localStorage.getItem("kunsttech-invert") === "1") {
    var meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) meta.content = "dark";
    document.documentElement.dataset.theme = "dark";
  }
} catch (_) {
  /* Ignore storage access errors (e.g., private browsing / blocked storage). */
}
