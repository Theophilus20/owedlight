// Runs before the page is drawn, so nothing jumps when the scripts arrive.
document.documentElement.classList.add("js");
// The real test is running and only the language or the colours changed: do not show its first question again.
try { if (location.pathname === "/live" && sessionStorage.getItem("owedlight.live")) document.documentElement.classList.add("again"); } catch { /* nothing is kept */ }
// Someone can press a language or the light switch before the page has finished loading. live.js needs to know that.
addEventListener("click", (e) => { if (!(e.ctrlKey || e.metaKey || e.shiftKey) && e.target.closest?.('a[href^="/set?"]')) document.documentElement.dataset.moving = ""; }, true);
