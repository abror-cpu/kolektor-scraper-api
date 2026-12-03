// Otomatis memakai server lokal saat dibuka di localhost,
// dan memakai backend Cloudflare Workers + D1 SQLite saat dibuka di publik (Surge.sh).
window.KOLEKTOR_API_BASE =
  window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost"
    ? ""
    : "https://kolektor-scraper-api.abror-kolektor.workers.dev";
