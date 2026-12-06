// Runs in <head> before the first paint (no defer): applies the saved theme, so the page never flashes in the other
// style, and switches off the entrance animation after a reload we triggered ourselves ("noanim", see core.js).
// Also notes the view a project page opens on (its address says #manager, #me ...): until stations.js has shown it, the
// board is not painted, so a reload on another view never flashes the board first.
// A file of its own, not inline: the content security policy (main.py) allows scripts from /static only.
try {
  var t = localStorage.getItem("theme");
  if (t) document.documentElement.dataset.theme = t;
  if (sessionStorage.getItem("noanim")) {
    document.documentElement.classList.add("noanim");
    sessionStorage.removeItem("noanim");
  }
} catch (e) {}
try {
  var view = location.hash.slice(1);
  if (/^[a-z]{2,20}$/.test(view) && view !== "board") document.documentElement.dataset.view = view;
} catch (e) {}
