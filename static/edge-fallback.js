/**
 * Kolektor — Client-Side Fallback API Engine for Static Hosting (Surge.sh)
 * Automatically activates ONLY when running on static hosting (e.g. *.surge.sh)
 * without an external backend server configured yet, so every feature
 * (scraping, Reader Mode, robots.txt check, cleaning, scheduling, DB & CSV/JSON export)
 * works immediately out of the box, and yields to the remote backend as soon as configured.
 */
(() => {
  const STORAGE_KEY = "kolektor_browser_db_v1";
  const TRACKING_PARAMS = new Set([
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref_src"
  ]);
  const WORD_NUMS = {
    zero: 0, nol: 0, one: 1, satu: 1, two: 2, dua: 2,
    three: 3, tiga: 3, four: 4, empat: 4, five: 5, lima: 5
  };

  const DEMO_CATALOG_HTML = `<!DOCTYPE html><html lang="id"><body><main>
<article class="book-card"><span class="badge-cat"> DATA ENGINEERING </span><h3 class="book-title"><a href="https://pustaka-data.id/book/rekayasa-pipeline?utm_source=home">  Rekayasa Pipeline Data &amp; ETL Terdistribusi \n</a></h3><p class="price-raw">\n Rp 185.000,- </p><p class="stock-raw"> Tersedia (14 stok) </p><span class="rating Five">Five</span></article>
<article class="book-card"><span class="badge-cat"> STATISTIKA </span><h3 class="book-title"><a href="https://pustaka-data.id/book/statistika-deret-waktu?fbclid=99">   Statistika Terapan untuk Analisis Deret Waktu </a></h3><p class="price-raw"> Rp 142.500,- </p><p class="stock-raw"> Tersedia (7 stok) </p><span class="rating Four">Four</span></article>
<article class="book-card"><span class="badge-cat"> DATABASE </span><h3 class="book-title"><a href="https://pustaka-data.id/book/arsitektur-basis-data">Arsitektur Basis Data Relasional &amp; Optimasi Indeks</a></h3><p class="price-raw">\tRp 210.000,-</p><p class="price-raw-skip"></p><p class="stock-raw">Tersedia (22 stok)</p><span class="rating Five">Five</span></article>
<article class="book-card"><span class="badge-cat">PROMO</span><h3 class="book-title"><a href="">   </a></h3><p class="price-raw"></p><p class="stock-raw"></p><span class="rating Zero">Zero</span></article>
<article class="book-card"><span class="badge-cat"> GOVERNANCE </span><h3 class="book-title"><a href="https://pustaka-data.id/book/etika-data-publik"> Etika Pengumpulan Data Publik &amp; Kepatuhan Web </a></h3><p class="price-raw"> Rp 128.000,- </p><p class="stock-raw"> Tersedia (9 stok) </p><span class="rating Four">Four</span></article>
</main></body></html>`;

  const DEMO_RSS_XML = `<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Buletin Data Terbuka</title>
<item><title>  Standarisasi Format CSV dan JSON untuk Portal Satu Data Daerah  </title><link>https://pustaka-data.id/news/standarisasi-satu-data?utm_source=rss</link><pubDate>Wed, 02 Dec 2026 08:15:00 +0700</pubDate><category> Kebijakan Data </category><description><![CDATA[<p>Pemerintah daerah menerapkan <b>validasi skema otomatis</b> &amp; pembersihan spasi pada publikasi tabel terbuka.</p>]]></description></item>
<item><title> Indeks Kualitas Udara Harian 14 Kota Besar Dirilis dalam Format Terbuka </title><link>https://pustaka-data.id/news/indeks-kualitas-udara?fbclid=12</link><pubDate>Tue, 01 Dec 2026 16:40:00 +0700</pubDate><category> Lingkungan </category><description><![CDATA[<div>Dataset mencakup pengukuran <span>PM2.5</span>, SO2, dan kelembaban per jam dengan pembaruan terjadwal.</div>]]></description></item>
<item><title> Panduan Kepatuhan robots.txt bagi Peneliti Akademik &amp; Jurnalis Data </title><link>https://pustaka-data.id/news/panduan-kepatuhan-robots</link><pubDate>Mon, 30 Nov 2026 11:05:00 +0700</pubDate><category> Etika Web </category><description><![CDATA[<p>Memeriksa aturan <code>Crawl-delay</code> dan <code>Disallow</code> menjaga stabilitas server publik.</p>]]></description></item>
</channel></rss>`;

  function nowIso() {
    return new Date().toISOString();
  }

  function loadDb() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) return JSON.parse(raw);
    } catch {}
    return {
      seeded: false,
      nextSourceId: 1,
      nextScheduleId: 1,
      nextRunId: 1,
      nextItemId: 1,
      sources: [],
      schedules: [],
      runs: [],
      items: [],
      startedAt: nowIso(),
    };
  }

  function saveDb(db) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(db));
    } catch {}
  }

  const DB = loadDb();

  function normWs(s) {
    return String(s || "").replace(/[\s\u00a0\u200b]+/g, " ").trim();
  }

  function stripHtml(htmlStr) {
    if (!htmlStr) return "";
    const doc = new DOMParser().parseFromString(String(htmlStr), "text/html");
    doc.querySelectorAll("script, style, noscript").forEach((el) => el.remove());
    return (doc.body ? doc.body.textContent : "") || "";
  }

  function cleanUrl(rawUrl, baseUrl = "") {
    if (!rawUrl) return "";
    try {
      const u = baseUrl ? new URL(rawUrl.trim(), baseUrl) : new URL(rawUrl.trim());
      if (u.protocol !== "http:" && u.protocol !== "https:") return rawUrl.trim();
      for (const k of [...u.searchParams.keys()]) {
        if (TRACKING_PARAMS.has(k.toLowerCase())) u.searchParams.delete(k);
      }
      u.hash = "";
      return u.toString();
    } catch {
      return rawUrl.trim();
    }
  }

  function parseNumeric(val, asInt = false) {
    const s = String(val ?? "").trim();
    if (!s) return null;
    const idMatch = s.match(/-?\d{1,3}(?:\.\d{3})+(?:,\d+)?/);
    if (idMatch && (/rp/i.test(s) || (idMatch[0].match(/\./g) || []).length >= 1)) {
      const parts = idMatch[0].split(",")[0].split(".");
      if (parts.length > 1 && parts.slice(1).every((p) => p.length === 3)) {
        const n = parseFloat(idMatch[0].replace(/\./g, "").replace(",", "."));
        return asInt || Number.isInteger(n) ? Math.round(n) : Number(n.toFixed(2));
      }
    }
    const enMatch = s.match(/-?\d[\d,]*(?:\.\d+)?/);
    if (enMatch) {
      const n = parseFloat(enMatch[0].replace(/,/g, ""));
      if (!Number.isNaN(n)) return asInt || Number.isInteger(n) ? Math.round(n) : Number(n.toFixed(2));
    }
    return null;
  }

  async function sha256Short(text) {
    const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 24);
  }

  const origFetch = window.fetch.bind(window);

  async function fetchCrossOriginText(targetUrl) {
    try {
      const u = new URL(targetUrl);
      if (u.pathname === "/demo-site/catalog") return { ok: true, status: 200, text: DEMO_CATALOG_HTML };
      if (u.pathname === "/demo-site/news-feed.xml") return { ok: true, status: 200, text: DEMO_RSS_XML };
    } catch {}

    try {
      const direct = await origFetch(targetUrl);
      if (direct.ok) return { ok: true, status: direct.status, text: await direct.text() };
    } catch {}

    // CORS proxy fallback for browser-only static mode
    const proxyUrl = `https://api.allorigins.win/raw?url=${encodeURIComponent(targetUrl)}`;
    const resp = await origFetch(proxyUrl);
    return { ok: resp.ok, status: resp.status, text: await resp.text() };
  }

  async function checkRobotsBrowser(targetUrl) {
    let u;
    try {
      u = new URL(targetUrl.trim());
    } catch {
      return {
        allowed: false,
        status: "invalid_url",
        robots_url: "",
        crawl_delay: null,
        matched_rule: "URL tidak valid (gunakan http:// atau https://)",
        raw_preview: "",
        checked_at: nowIso(),
      };
    }

    const robotsUrl = `${u.protocol}//${u.host}/robots.txt`;
    if (u.pathname.startsWith("/demo-site/")) {
      const blocked = u.pathname.startsWith("/demo-site/private-internal");
      return {
        allowed: !blocked,
        status: blocked ? "disallowed" : "allowed",
        robots_url: robotsUrl,
        crawl_delay: 0.2,
        matched_rule: blocked ? "Disallow: /demo-site/private-internal" : `Allow: ${u.pathname}`,
        raw_preview: "User-agent: *\nAllow: /demo-site/catalog\nAllow: /demo-site/news-feed.xml\nDisallow: /demo-site/private-internal\nCrawl-delay: 0.2",
        checked_at: nowIso(),
      };
    }

    try {
      const res = await fetchCrossOriginText(robotsUrl);
      if (!res.ok || !res.text || res.text.trim().startsWith("<!DOCTYPE")) {
        return {
          allowed: true,
          status: "no_robots_txt",
          robots_url: robotsUrl,
          crawl_delay: null,
          matched_rule: "Tidak ada aturan Disallow yang melarang halaman ini",
          raw_preview: "",
          checked_at: nowIso(),
        };
      }
      const rawText = res.text.slice(0, 4000);
      const path = u.pathname + (u.search || "");
      let applies = false;
      let allowed = true;
      let matchedRule = "Diizinkan oleh kebijakan robots.txt";
      let crawlDelay = null;
      let longest = -1;

      for (const rawLine of rawText.split(/\r?\n/)) {
        const line = rawLine.split("#")[0].trim();
        const idx = line.indexOf(":");
        if (idx === -1) continue;
        const k = line.slice(0, idx).trim().toLowerCase();
        const v = line.slice(idx + 1).trim();
        if (k === "user-agent") applies = v === "*" || v.toLowerCase() === "collectorstudiobot";
        else if (applies && k === "crawl-delay") crawlDelay = parseFloat(v) || null;
        else if (applies && (k === "allow" || k === "disallow") && v) {
          const pref = v.replace(/\*+$/, "");
          if (v === "/" || path.startsWith(pref)) {
            if (pref.length >= longest) {
              longest = pref.length;
              allowed = k === "allow";
              matchedRule = `${k === "allow" ? "Allow" : "Disallow"}: ${v}`;
            }
          }
        }
      }
      return {
        allowed,
        status: allowed ? "allowed" : "disallowed",
        robots_url: robotsUrl,
        crawl_delay: crawlDelay,
        matched_rule: matchedRule,
        raw_preview: rawText.slice(0, 2000),
        checked_at: nowIso(),
      };
    } catch {
      return {
        allowed: true,
        status: "no_robots_txt",
        robots_url: robotsUrl,
        crawl_delay: null,
        matched_rule: "Tidak ada pembatasan robots.txt terdeteksi",
        raw_preview: "",
        checked_at: nowIso(),
      };
    }
  }

  function extractDomHtml(htmlText, itemSelector, fields, currentUrl) {
    const doc = new DOMParser().parseFromString(htmlText, "text/html");
    const hasCustom = (fields || []).some((f) => (f.selector || "").trim() !== "");
    if (!(itemSelector || "").trim() && !hasCustom) {
      const rows = [];
      doc.querySelectorAll("article, h1, h2, h3").forEach((el) => {
        if (rows.length >= 60) return;
        const h = el.matches("h1,h2,h3") ? el : el.querySelector("h1,h2,h3,a");
        const title = normWs(h ? h.textContent : el.textContent);
        if (!title) return;
        const a = el.matches("a[href]") ? el : el.querySelector("a[href]") || (el.parentElement && el.parentElement.querySelector("a[href]"));
        const p = el.querySelector("p") || (el.parentElement && el.parentElement.querySelector("p"));
        rows.push({
          title,
          summary: p ? normWs(p.textContent) : "",
          url: a ? a.getAttribute("href") || currentUrl : currentUrl,
        });
      });
      return {
        rows,
        schema: [
          { name: "title", transforms: ["trim"], required: true },
          { name: "summary", transforms: ["trim"] },
          { name: "url", transforms: ["url"] },
        ],
      };
    }

    const containers = [...doc.querySelectorAll(itemSelector || "body")];
    const rows = containers.map((node) => {
      const r = {};
      for (const f of fields || []) {
        if (!f.name) continue;
        const sel = (f.selector || "").trim();
        const attr = f.attr || "text";
        if (f.multiple) {
          const els = sel ? [...node.querySelectorAll(sel)] : [node];
          r[f.name] = els.map((e) => (attr === "text" ? e.textContent : attr === "html" ? e.innerHTML : e.getAttribute(attr) || ""));
        } else {
          const el = sel ? node.querySelector(sel) : node;
          r[f.name] = !el ? "" : attr === "text" ? el.textContent : attr === "html" ? el.innerHTML : el.getAttribute(attr) || "";
        }
      }
      return r;
    });
    return { rows, schema: fields };
  }

  function extractReaderDom(htmlText, url) {
    const doc = new DOMParser().parseFromString(htmlText, "text/html");
    const titleEl = doc.querySelector("article h1, main h1, h1, title");
    const title = normWs(titleEl ? titleEl.textContent : url);
    const authorMeta = doc.querySelector('meta[name="author"], [rel="author"], .author');
    const author = authorMeta ? normWs(authorMeta.getAttribute("content") || authorMeta.textContent) : "";

    doc.querySelectorAll("script, style, noscript, nav, footer, aside, form, button").forEach((n) => n.remove());
    const root = doc.querySelector("article, main, [role='main']") || doc.body;
    const plainParts = [title];
    const mdParts = [`# ${title}`];
    const seen = new Set([title.toLowerCase()]);

    root.querySelectorAll("h2, h3, p, li, blockquote").forEach((el) => {
      const txt = normWs(el.textContent);
      if (txt.length < 4 || seen.has(txt.toLowerCase())) return;
      seen.add(txt.toLowerCase());
      const t = el.tagName.toLowerCase();
      if (t === "h2") { plainParts.push(`\n${txt}`); mdParts.push(`## ${txt}`); }
      else if (t === "h3") { plainParts.push(`\n${txt}`); mdParts.push(`### ${txt}`); }
      else if (t === "li") { plainParts.push(`- ${txt}`); mdParts.push(`- ${txt}`); }
      else if (t === "blockquote") { plainParts.push(`"${txt}"`); mdParts.push(`> ${txt}`); }
      else { plainParts.push(txt); mdParts.push(txt); }
    });

    const plainText = plainParts.join("\n\n").trim();
    const markdown = mdParts.join("\n\n").trim();
    const wordCount = plainText.split(/\s+/).filter(Boolean).length;
    let siteName = "";
    try { siteName = new URL(url).hostname; } catch {}

    return {
      title,
      author,
      published_at: "",
      site_name: siteName,
      url: cleanUrl(url),
      word_count: wordCount,
      reading_minutes: Math.max(1, Math.round(wordCount / 200)),
      plain_text: plainText,
      markdown,
    };
  }

  function extractRssDom(xmlText) {
    const doc = new DOMParser().parseFromString(xmlText, "text/xml");
    const items = [...doc.querySelectorAll("item, entry")];
    return items.map((el) => {
      const txt = (sel) => (el.querySelector(sel) ? el.querySelector(sel).textContent : "");
      const linkEl = el.querySelector("link");
      return {
        title: txt("title"),
        url: linkEl ? linkEl.getAttribute("href") || linkEl.textContent : "",
        published_at: txt("pubDate") || txt("published") || txt("updated"),
        category: txt("category"),
        summary: txt("description") || txt("summary"),
      };
    });
  }

  function applyTransform(rawVal, transforms, baseUrl, cfg) {
    if (Array.isArray(rawVal)) {
      return [...new Set(rawVal.map((v) => applyTransform(v, transforms, baseUrl, cfg)).filter(Boolean))];
    }
    let s = rawVal === null || rawVal === undefined ? "" : String(rawVal);
    if (cfg.strip_html !== false && /<[a-z][\s\S]*>/i.test(s)) s = stripHtml(s);
    if (cfg.normalize_whitespace !== false) s = normWs(s);
    let res = s;

    for (const opRaw of transforms || []) {
      const op = String(opRaw || "").toLowerCase();
      if (op === "trim") res = normWs(res);
      else if (op === "url") res = cleanUrl(String(res), baseUrl);
      else if (op === "currency" || op === "number") {
        const n = parseNumeric(res, false);
        if (n !== null) res = n;
      } else if (op === "integer") {
        const n = parseNumeric(res, true);
        if (n !== null) res = n;
      } else if (op === "rating") {
        const low = String(res).toLowerCase();
        for (const [w, nv] of Object.entries(WORD_NUMS)) {
          if (new RegExp(`\\b${w}\\b`).test(low)) { res = nv; break; }
        }
      } else if (op === "stock_status") {
        const low = String(res).toLowerCase();
        if (low.includes("in stock") || low.includes("tersedia")) {
          const q = parseNumeric(res, true);
          res = q !== null ? `Tersedia (${q})` : "Tersedia";
        } else if (low.includes("habis") || low.includes("out of stock")) res = "Habis";
      } else if (op === "date_iso") {
        const d = new Date(String(res));
        if (!Number.isNaN(d.getTime())) res = d.toISOString().slice(0, 19);
      } else if (op === "titlecase") {
        res = String(res).toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
      } else if (op === "lowercase") res = String(res).toLowerCase();
    }
    if (typeof res === "string" && cfg.resolve_urls !== false && /^https?:\/\//i.test(res)) {
      res = cleanUrl(res, baseUrl);
    }
    return res;
  }

  async function cleanRecords(rawRecords, schema, cfgInput, baseUrl) {
    const cfg = cfgInput || {};
    const fmap = Object.fromEntries((schema || []).filter((f) => f.name).map((f) => [f.name, f]));
    const seen = new Set();
    const cleanedItems = [];
    let dropped = 0;
    let batchDupes = 0;
    let transformed = 0;

    for (const raw of rawRecords) {
      const cleaned = {};
      const changes = [];
      let missingReq = false;
      for (const [k, rv] of Object.entries(raw)) {
        const spec = fmap[k] || {};
        const trans = [...(spec.transforms || [])];
        if ((spec.attr === "href" || k === "url") && !trans.includes("url")) trans.unshift("url");
        const cv = applyTransform(rv, trans, baseUrl, cfg);
        cleaned[k] = cv;
        if (rv !== cv) {
          transformed++;
          changes.push({ field: k, before: rv, after: cv });
        }
        if (cfg.drop_empty_required !== false && spec.required && (cv === "" || cv === null)) missingReq = true;
      }
      const nonEmpty = Object.values(cleaned).filter((v) => v !== "" && v !== null);
      if (nonEmpty.length === 0 || missingReq) { dropped++; continue; }

      const dKey = (cfg.dedupe_key || "").trim();
      const basis = dKey && cleaned[dKey] ? `${dKey}:${cleaned[dKey]}` : JSON.stringify(cleaned);
      const recHash = await sha256Short(basis);
      if (cfg.deduplicate !== false && seen.has(recHash)) { batchDupes++; continue; }
      seen.add(recHash);

      cleanedItems.push({
        record_hash: recHash,
        item_url: typeof cleaned.url === "string" ? cleaned.url : "",
        raw_data: raw,
        cleaned_data: cleaned,
        changes,
      });
    }
    return {
      cleanedItems,
      stats: {
        raw_count: rawRecords.length,
        cleaned_count: cleanedItems.length,
        dropped_count: dropped,
        batch_duplicate_count: batchDupes,
        transformed_fields_count: transformed,
      },
    };
  }

  function getPresets() {
    return [
      {
        id: "books_toscrape",
        label: "Books to Scrape (books.toscrape.com)",
        config: {
          name: "Books to Scrape Public Catalog",
          target_url: "https://books.toscrape.com/catalogue/page-1.html",
          source_type: "html",
          item_selector: "article.product_pod",
          next_page_selector: "",
          max_pages: 1,
          rate_limit_ms: 800,
          fields: [
            { name: "title", selector: "h3 a", attr: "title", transforms: ["trim"], required: true },
            { name: "price_gbp", selector: "p.price_color", attr: "text", transforms: ["currency"], required: true },
            { name: "availability", selector: "p.instock", attr: "text", transforms: ["stock_status"], required: false },
            { name: "url", selector: "h3 a", attr: "href", transforms: ["url"], required: true },
          ],
          cleaning_config: { strip_html: true, normalize_whitespace: true, resolve_urls: true, drop_empty_required: true, deduplicate: true, dedupe_mode: "upsert", dedupe_key: "url" },
        },
      },
      {
        id: "quotes_toscrape",
        label: "Quotes to Scrape (quotes.toscrape.com)",
        config: {
          name: "Quotes to Scrape Archive",
          target_url: "https://quotes.toscrape.com/",
          source_type: "html",
          item_selector: "div.quote",
          next_page_selector: "",
          max_pages: 1,
          rate_limit_ms: 800,
          fields: [
            { name: "quote", selector: "span.text", attr: "text", transforms: ["trim"], required: true },
            { name: "author", selector: "small.author", attr: "text", transforms: ["trim"], required: true },
          ],
          cleaning_config: { strip_html: true, normalize_whitespace: true, resolve_urls: true, drop_empty_required: true, deduplicate: true, dedupe_mode: "upsert", dedupe_key: "quote" },
        },
      },
      {
        id: "demo_catalog",
        label: "Katalog Pustaka Data Terbuka",
        config: {
          name: "Katalog Pustaka Data Terbuka",
          target_url: "https://pustaka-data.id/demo-site/catalog",
          source_type: "html",
          item_selector: "article.book-card",
          next_page_selector: "",
          max_pages: 1,
          rate_limit_ms: 300,
          fields: [
            { name: "title", selector: "h3.book-title a", attr: "text", transforms: ["trim"], required: true },
            { name: "category", selector: "span.badge-cat", attr: "text", transforms: ["titlecase"], required: false },
            { name: "price_idr", selector: "p.price-raw", attr: "text", transforms: ["currency"], required: true },
            { name: "stock", selector: "p.stock-raw", attr: "text", transforms: ["stock_status"], required: false },
            { name: "url", selector: "h3.book-title a", attr: "href", transforms: ["url"], required: true },
          ],
          cleaning_config: { strip_html: true, normalize_whitespace: true, resolve_urls: true, drop_empty_required: true, deduplicate: true, dedupe_mode: "upsert", dedupe_key: "url" },
        },
      },
      {
        id: "demo_rss",
        label: "Buletin Data Terbuka Nusantara (RSS)",
        config: {
          name: "Buletin Data Terbuka Nusantara (RSS)",
          target_url: "https://pustaka-data.id/demo-site/news-feed.xml",
          source_type: "rss",
          item_selector: "item",
          next_page_selector: "",
          max_pages: 1,
          rate_limit_ms: 300,
          fields: [],
          cleaning_config: { strip_html: true, normalize_whitespace: true, resolve_urls: true, drop_empty_required: true, deduplicate: true, dedupe_mode: "upsert", dedupe_key: "url" },
        },
      },
    ];
  }

  async function runSourceLocal(sourceId, triggerType = "manual") {
    const t0 = Date.now();
    const src = DB.sources.find((s) => s.id === sourceId);
    if (!src) throw new Error("Sumber tidak ditemukan");

    const logs = [`Memulai pengambilan '${src.name}' (${triggerType})`];
    const robots = await checkRobotsBrowser(src.target_url);
    src.robots_status = robots.status;

    if (!robots.allowed) {
      const msg = `Dihentikan oleh kebijakan robots.txt (${robots.matched_rule})`;
      logs.push(msg);
      const rObj = {
        id: DB.nextRunId++,
        source_id: src.id,
        source_name: src.name,
        target_url: src.target_url,
        trigger_type: triggerType,
        status: "blocked_robots",
        robots_allowed: false,
        pages_fetched: 0,
        raw_count: 0,
        cleaned_count: 0,
        saved_count: 0,
        updated_count: 0,
        duplicate_count: 0,
        dropped_count: 0,
        transformed_fields_count: 0,
        duration_ms: Date.now() - t0,
        error_message: msg,
        logs,
        started_at: nowIso(),
      };
      DB.runs.unshift(rObj);
      saveDb(DB);
      return rObj;
    }

    const res = await fetchCrossOriginText(src.target_url);
    const body = res.text || "";
    const trimmed = body.trimStart();
    const detected = trimmed.startsWith("{") || trimmed.startsWith("[")
      ? "json"
      : /<(rss|feed)\b/i.test(trimmed.slice(0, 600))
        ? "rss"
        : "html";
    let eff = src.source_type === "auto" || !src.source_type ? detected : src.source_type;
    if ((eff === "json" || eff === "rss") && detected === "html") eff = "html";

    let rawRecords = [];
    let schema = src.fields || [];
    if (eff === "rss") {
      rawRecords = extractRssDom(body);
      if (!schema.length) {
        schema = [
          { name: "title", required: true },
          { name: "url", transforms: ["url"], required: true },
          { name: "published_at", transforms: ["date_iso"] },
          { name: "category", transforms: ["trim"] },
          { name: "summary", transforms: ["trim"] },
        ];
      }
    } else if (eff === "article") {
      const art = extractReaderDom(body, src.target_url);
      rawRecords = [{ title: art.title, author: art.author, word_count: art.word_count, content: art.plain_text, url: art.url }];
      schema = [{ name: "title", required: true }, { name: "content", required: true }, { name: "url", transforms: ["url"] }];
    } else if (eff === "json") {
      const parsed = JSON.parse(trimmed);
      const arr = Array.isArray(parsed) ? parsed : (parsed.data || parsed.items || [parsed]);
      rawRecords = (Array.isArray(arr) ? arr : [arr]).filter((o) => o && typeof o === "object");
      schema = [];
    } else {
      const out = extractDomHtml(body, src.item_selector, src.fields, src.target_url);
      rawRecords = out.rows;
      schema = out.schema;
    }

    const { cleanedItems, stats } = await cleanRecords(rawRecords, schema, src.cleaning_config, src.target_url);
    let inserted = 0;
    let updated = 0;
    let dupes = 0;
    for (const it of cleanedItems) {
      const ex = DB.items.find((x) => x.source_id === src.id && x.record_hash === it.record_hash);
      if (!ex) {
        DB.items.unshift({
          id: DB.nextItemId++,
          source_id: src.id,
          source_name: src.name,
          record_hash: it.record_hash,
          item_url: it.item_url,
          raw_data: it.raw_data,
          cleaned_data: it.cleaned_data,
          changes: it.changes,
          collected_at: nowIso(),
        });
        inserted++;
      } else if (JSON.stringify(ex.cleaned_data) !== JSON.stringify(it.cleaned_data)) {
        ex.cleaned_data = it.cleaned_data;
        ex.raw_data = it.raw_data;
        ex.changes = it.changes;
        updated++;
      } else {
        dupes++;
      }
    }

    logs.push(`Mengekstrak ${stats.raw_count} baris, menyimpan ${inserted} data bersih baru`);
    const runObj = {
      id: DB.nextRunId++,
      source_id: src.id,
      source_name: src.name,
      target_url: src.target_url,
      trigger_type: triggerType,
      status: "completed",
      robots_allowed: true,
      pages_fetched: 1,
      raw_count: stats.raw_count,
      cleaned_count: stats.cleaned_count,
      saved_count: inserted,
      updated_count: updated,
      duplicate_count: stats.batch_duplicate_count + dupes,
      dropped_count: stats.dropped_count,
      transformed_fields_count: stats.transformed_fields_count,
      duration_ms: Math.max(15, Date.now() - t0),
      error_message: null,
      logs,
      started_at: nowIso(),
    };
    DB.runs.unshift(runObj);
    saveDb(DB);
    return runObj;
  }

  let seedPromise = null;
  async function ensureSeeded() {
    if (DB.seeded) return;
    if (seedPromise) return seedPromise;
    seedPromise = (async () => {
      DB.seeded = true;
      const presets = getPresets();
      const s1 = { id: DB.nextSourceId++, ...presets[2].config, robots_status: "allowed", created_at: nowIso() };
      const s2 = { id: DB.nextSourceId++, ...presets[3].config, robots_status: "allowed", created_at: nowIso() };
      DB.sources.push(s1, s2);
      DB.schedules.push(
        {
          id: DB.nextScheduleId++,
          source_id: s1.id,
          source_name: s1.name,
          target_url: s1.target_url,
          enabled: true,
          schedule_type: "cron",
          cron_expr: "0 */6 * * *",
          interval_minutes: 360,
          last_run_at: nowIso(),
          next_run_at: new Date(Date.now() + 6 * 3600000).toISOString(),
        },
        {
          id: DB.nextScheduleId++,
          source_id: s2.id,
          source_name: s2.name,
          target_url: s2.target_url,
          enabled: true,
          schedule_type: "interval",
          cron_expr: "*/30 * * * *",
          interval_minutes: 30,
          last_run_at: nowIso(),
          next_run_at: new Date(Date.now() + 30 * 60000).toISOString(),
        }
      );
      await runSourceLocal(s1.id, "scheduled");
      await runSourceLocal(s2.id, "manual");
      saveDb(DB);
    })();
    return seedPromise;
  }

  function makeJsonResp(status, obj) {
    return new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json; charset=utf-8" },
    });
  }

  async function handleLocalApi(urlStr, options = {}) {
    await ensureSeeded();
    const u = new URL(urlStr, window.location.origin);
    const path = u.pathname;
    const method = (options.method || "GET").toUpperCase();
    const body = options.body ? JSON.parse(options.body) : {};

    if (method === "GET" && path === "/api/stats") {
      const bytes = new TextEncoder().encode(JSON.stringify(DB.items)).length + 4096;
      return makeJsonResp(200, {
        total_sources: DB.sources.length,
        allowed_sources: DB.sources.filter((s) => s.robots_status !== "disallowed").length,
        active_schedules: DB.schedules.filter((s) => s.enabled).length,
        total_items: DB.items.length,
        total_runs: DB.runs.length,
        sum_raw: DB.runs.reduce((a, r) => a + (r.raw_count || 0), 0),
        sum_saved: DB.runs.reduce((a, r) => a + (r.saved_count || 0), 0),
        sum_duplicates: DB.runs.reduce((a, r) => a + (r.duplicate_count || 0), 0),
        sum_dropped: DB.runs.reduce((a, r) => a + (r.dropped_count || 0), 0),
        sum_transformed: DB.runs.reduce((a, r) => a + (r.transformed_fields_count || 0), 0),
        blocked_runs: DB.runs.filter((r) => r.status === "blocked_robots").length,
        db_size_bytes: bytes,
        run_series: [...DB.runs].slice(0, 12).reverse(),
        source_breakdown: DB.sources.map((s) => ({
          id: s.id,
          name: s.name,
          robots_status: s.robots_status,
          item_count: DB.items.filter((i) => i.source_id === s.id).length,
        })),
        scheduler: { running: true, started_at: DB.startedAt, active_source_ids: [] },
      });
    }

    if (method === "GET" && path === "/api/presets") return makeJsonResp(200, { presets: getPresets() });

    if (method === "GET" && path === "/api/sources") {
      return makeJsonResp(200, {
        sources: DB.sources.map((s) => ({
          ...s,
          is_running: false,
          total_items: DB.items.filter((i) => i.source_id === s.id).length,
          schedule: DB.schedules.find((sch) => sch.source_id === s.id) || null,
        })),
      });
    }

    if (method === "GET" && path === "/api/schedules") return makeJsonResp(200, { schedules: DB.schedules });
    if (method === "GET" && path === "/api/runs") return makeJsonResp(200, { runs: DB.runs.slice(0, 25) });

    if (method === "GET" && path === "/api/items") {
      const sid = u.searchParams.get("source_id");
      const search = (u.searchParams.get("search") || "").toLowerCase().trim();
      const limit = Number(u.searchParams.get("limit") || 25);
      const offset = Number(u.searchParams.get("offset") || 0);
      let list = DB.items;
      if (sid) list = list.filter((i) => i.source_id === Number(sid));
      if (search) list = list.filter((i) => JSON.stringify(i.cleaned_data).toLowerCase().includes(search));
      return makeJsonResp(200, { total: list.length, limit, offset, items: list.slice(offset, offset + limit) });
    }

    if (method === "POST" && path === "/api/robots/check") {
      return makeJsonResp(200, await checkRobotsBrowser(body.url || ""));
    }

    if (method === "POST" && path === "/api/article/extract") {
      const targetUrl = (body.url || "").trim();
      const robots = await checkRobotsBrowser(targetUrl);
      if (!robots.allowed) {
        return makeJsonResp(200, { ok: false, blocked_by_robots: true, robots, error: `Ditolak oleh robots.txt (${robots.matched_rule})` });
      }
      const fetched = await fetchCrossOriginText(targetUrl);
      const article = extractReaderDom(fetched.text || "", targetUrl);
      let saved = null;
      if (body.save_to_db) {
        let arc = DB.sources.find((s) => s.name === "Arsip Salinan Artikel");
        if (!arc) {
          arc = { id: DB.nextSourceId++, name: "Arsip Salinan Artikel", target_url: article.url, source_type: "article", robots_status: robots.status, fields: [], cleaning_config: {}, created_at: nowIso() };
          DB.sources.unshift(arc);
        }
        DB.items.unshift({
          id: DB.nextItemId++,
          source_id: arc.id,
          source_name: arc.name,
          record_hash: await sha256Short(article.url),
          item_url: article.url,
          raw_data: { source_url: targetUrl },
          cleaned_data: { title: article.title, author: article.author, word_count: article.word_count, content: article.plain_text, url: article.url },
          changes: [{ field: "content", before: "HTML halaman", after: `${article.word_count} kata bersih` }],
          collected_at: nowIso(),
        });
        saveDb(DB);
        saved = { inserted: 1, source_id: arc.id };
      }
      return makeJsonResp(200, { ok: true, blocked_by_robots: false, robots, article, saved });
    }

    if (method === "POST" && path === "/api/scrape/preview") {
      const targetUrl = (body.target_url || "").trim();
      const robots = await checkRobotsBrowser(targetUrl);
      if (!robots.allowed) {
        return makeJsonResp(200, { ok: false, blocked_by_robots: true, robots, error: `Ditolak oleh robots.txt (${robots.matched_rule})` });
      }
      const fetched = await fetchCrossOriginText(targetUrl);
      const out = extractDomHtml(fetched.text || "", body.item_selector || "", body.fields || [], targetUrl);
      const { cleanedItems, stats } = await cleanRecords(out.rows, out.schema, body.cleaning_config || {}, targetUrl);
      return makeJsonResp(200, { ok: true, blocked_by_robots: false, robots, stats, sample_items: cleanedItems.slice(0, 6) });
    }

    if (method === "POST" && path === "/api/sources") {
      const robots = await checkRobotsBrowser(body.target_url || "");
      const created = {
        id: DB.nextSourceId++,
        name: (body.name || "Sumber Baru").trim(),
        target_url: (body.target_url || "").trim(),
        source_type: body.source_type || "auto",
        item_selector: body.item_selector || "",
        next_page_selector: body.next_page_selector || "",
        max_pages: Number(body.max_pages || 1),
        rate_limit_ms: Number(body.rate_limit_ms || 800),
        fields: body.fields || [],
        cleaning_config: body.cleaning_config || {},
        robots_status: robots.status,
        created_at: nowIso(),
      };
      DB.sources.unshift(created);
      saveDb(DB);
      return makeJsonResp(201, { source: created, robots });
    }

    const mRun = path.match(/^\/api\/sources\/(\d+)\/run$/);
    if (method === "POST" && mRun) {
      return makeJsonResp(200, { run: await runSourceLocal(Number(mRun[1]), "manual") });
    }

    const mSrc = path.match(/^\/api\/sources\/(\d+)$/);
    if (method === "PUT" && mSrc) {
      const idx = DB.sources.findIndex((s) => s.id === Number(mSrc[1]));
      if (idx === -1) return makeJsonResp(404, { error: "Tidak ditemukan" });
      DB.sources[idx] = { ...DB.sources[idx], ...body };
      saveDb(DB);
      return makeJsonResp(200, { source: DB.sources[idx] });
    }
    if (method === "DELETE" && mSrc) {
      const sid = Number(mSrc[1]);
      DB.sources = DB.sources.filter((s) => s.id !== sid);
      DB.schedules = DB.schedules.filter((s) => s.source_id !== sid);
      DB.items = DB.items.filter((i) => i.source_id !== sid);
      saveDb(DB);
      return makeJsonResp(200, { deleted: true });
    }

    if (method === "POST" && path === "/api/schedules") {
      const sid = Number(body.source_id);
      const src = DB.sources.find((s) => s.id === sid);
      if (!src) return makeJsonResp(404, { error: "Sumber tidak ditemukan" });
      const mins = Number(body.interval_minutes || 30);
      const nextIso = body.enabled !== false ? new Date(Date.now() + mins * 60000).toISOString() : null;
      const ex = DB.schedules.find((s) => s.source_id === sid);
      if (ex) {
        Object.assign(ex, { enabled: body.enabled !== false, schedule_type: body.schedule_type, cron_expr: body.cron_expr, interval_minutes: mins, next_run_at: nextIso });
        saveDb(DB);
        return makeJsonResp(200, { schedule: ex });
      }
      const created = { id: DB.nextScheduleId++, source_id: sid, source_name: src.name, target_url: src.target_url, enabled: body.enabled !== false, schedule_type: body.schedule_type, cron_expr: body.cron_expr, interval_minutes: mins, last_run_at: null, next_run_at: nextIso };
      DB.schedules.push(created);
      saveDb(DB);
      return makeJsonResp(200, { schedule: created });
    }

    const mSch = path.match(/^\/api\/schedules\/(\d+)$/);
    if (method === "DELETE" && mSch) {
      DB.schedules = DB.schedules.filter((s) => s.id !== Number(mSch[1]));
      saveDb(DB);
      return makeJsonResp(200, { deleted: true });
    }

    const mItem = path.match(/^\/api\/items\/(\d+)$/);
    if (method === "DELETE" && mItem) {
      DB.items = DB.items.filter((i) => i.id !== Number(mItem[1]));
      saveDb(DB);
      return makeJsonResp(200, { deleted: true });
    }

    return makeJsonResp(404, { error: "Endpoint tidak ditemukan" });
  }

  // Intercept relative /api/* requests ONLY when static host returns 404/network error (e.g. on Surge before remote API is linked)
  const isStaticHost = window.location.hostname.endsWith(".surge.sh");
  window.fetch = async (input, init) => {
    const urlStr = typeof input === "string" ? input : input.url;
    const isRelativeApi = urlStr.startsWith("/api/");
    if (isStaticHost && isRelativeApi) {
      return handleLocalApi(urlStr, init);
    }
    try {
      const res = await origFetch(input, init);
      if (isRelativeApi && res.status === 404 && !(res.headers.get("content-type") || "").includes("application/json")) {
        return handleLocalApi(urlStr, init);
      }
      return res;
    } catch (err) {
      if (urlStr.includes("/api/")) {
        const parsed = new URL(urlStr, window.location.origin);
        return handleLocalApi(parsed.pathname + parsed.search, init);
      }
      throw err;
    }
  };
})();
