// Runs before the page is drawn, so nothing jumps when the scripts arrive.
document.documentElement.classList.add("js");
// The real test is running and only the language or the colours changed: do not show its first question again.
try { if (location.pathname === "/live" && sessionStorage.getItem("owedlight.live")) document.documentElement.classList.add("again"); } catch { /* nothing is kept */ }
