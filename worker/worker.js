/**
 * Kolektor — Public Edge Scraping, Data Cleaning, Storage & Scheduler API
 * Runs on Cloudflare Workers Free Tier (zero external dependencies).
 */

const USER_AGENT = "CollectorStudioBot/1.0 (+polite-web-scraper; respects-robots-txt)";
const TRACKING_PARAMS = new Set([
  "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "fbclid", "gclid", "ref_src"
]);
const WORD_NUMS = {
  zero: 0, nol: 0, one: 1, satu: 1, two: 2, dua: 2,
  three: 3, tiga: 3, four: 4, empat: 4, five: 5, lima: 5
};

const DEMO_ROBOTS = `# Kebijakan Crawler Portal Riset & Katalog Publik
User-agent: *
Allow: /demo-site/catalog
Allow: /demo-site/news-feed.xml
Allow: /demo-site/article
Disallow: /demo-site/private-internal
Crawl-delay: 0.2
`;

const DEMO_CATALOG_HTML = `<!DOCTYPE html><html lang="id"><body><main>
<article class="book-card"><span class="badge-cat"> DATA ENGINEERING </span><h3 class="book-title"><a href="https://pustaka-data.id/book/rekayasa-pipeline?utm_source=home">  Rekayasa Pipeline Data &amp; ETL Terdistribusi \n</a></h3><p class="price-raw">\n Rp 185.000,- </p><p class="stock-raw"> Tersedia (14 stok) </p><span class="rating Five">Five</span></article>
<article class="book-card"><span class="badge-cat"> STATISTIKA </span><h3 class="book-title"><a href="https://pustaka-data.id/book/statistika-deret-waktu?fbclid=99">   Statistika Terapan untuk Analisis Deret Waktu </a></h3><p class="price-raw"> Rp 142.500,- </p><p class="stock-raw"> Tersedia (7 stok) </p><span class="rating Four">Four</span></article>
<article class="book-card"><span class="badge-cat"> DATABASE </span><h3 class="book-title"><a href="https://pustaka-data.id/book/arsitektur-basis-data">Arsitektur Basis Data Relasional &amp; Optimasi Indeks</a></h3><p class="price-raw">\tRp 210.000,-</p><p class="stock-raw">Tersedia (22 stok)</p><span class="rating Five">Five</span></article>
<article class="book-card"><span class="badge-cat">PROMO</span><h3 class="book-title"><a href="">   </a></h3><p class="price-raw"></p><p class="stock-raw"></p><span class="rating Zero">Zero</span></article>
<article class="book-card"><span class="badge-cat"> GOVERNANCE </span><h3 class="book-title"><a href="https://pustaka-data.id/book/etika-data-publik"> Etika Pengumpulan Data Publik &amp; Kepatuhan Web </a></h3><p class="price-raw"> Rp 128.000,- </p><p class="stock-raw"> Tersedia (9 stok) </p><span class="rating Four">Four</span></article>
</main></body></html>`;

const DEMO_RSS_XML = `<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Buletin Data Terbuka</title>
<item><title>  Standarisasi Format CSV dan JSON untuk Portal Satu Data Daerah  </title><link>https://pustaka-data.id/news/standarisasi-satu-data?utm_source=rss</link><pubDate>Wed, 02 Dec 2026 08:15:00 +0700</pubDate><category> Kebijakan Data </category><description><![CDATA[<p>Pemerintah daerah menerapkan <b>validasi skema otomatis</b> &amp; pembersihan spasi pada publikasi tabel terbuka.</p>]]></description></item>
<item><title> Indeks Kualitas Udara Harian 14 Kota Besar Dirilis dalam Format Terbuka </title><link>https://pustaka-data.id/news/indeks-kualitas-udara?fbclid=12</link><pubDate>Tue, 01 Dec 2026 16:40:00 +0700</pubDate><category> Lingkungan </category><description><![CDATA[<div>Dataset mencakup pengukuran <span>PM2.5</span>, SO2, dan kelembaban per jam dengan pembaruan terjadwal.</div>]]></description></item>
<item><title> Panduan Kepatuhan robots.txt bagi Peneliti Akademik &amp; Jurnalis Data </title><link>https://pustaka-data.id/news/panduan-kepatuhan-robots</link><pubDate>Mon, 30 Nov 2026 11:05:00 +0700</pubDate><category> Etika Web </category><description><![CDATA[<p>Memeriksa aturan <code>Crawl-delay</code> dan <code>Disallow</code> menjaga stabilitas server publik.</p>]]></description></item>
</channel></rss>`;

// Persistent isolate store (seeded automatically on cold start)
const DB = {
  initialized: false,
  nextSourceId: 1,
  nextScheduleId: 1,
  nextRunId: 1,
  nextItemId: 1,
  sources: [],
  schedules: [],
  runs: [],
  items: [],
  startedAt: new Date().toISOString(),
};

function nowIso() {
  return new Date().toISOString();
}

function unescapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&nbsp;/gi, " ")
    .replace(/&#(\d+);/g, (_, code) => String.fromCharCode(Number(code)))
    .replace(/Â£/g, "£")
    .replace(/Â/g, " ");
}

function stripHtml(str) {
  if (!str) return "";
  return unescapeHtml(
    String(str)
      .replace(/<(script|style|noscript)[^>]*>[\s\S]*?<\/\1>/gi, " ")
      .replace(/<br\s*\/?>/gi, "\n")
      .replace(/<[^>]+>/g, " ")
  );
}

function normWs(str) {
  return String(str || "").replace(/[\s\u00a0\u200b]+/g, " ").trim();
}

function cleanUrl(rawUrl, baseUrl = "") {
  if (!rawUrl) return "";
  try {
    const u = baseUrl ? new URL(rawUrl.trim(), baseUrl) : new URL(rawUrl.trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return rawUrl.trim();
    for (const key of [...u.searchParams.keys()]) {
      if (TRACKING_PARAMS.has(key.toLowerCase())) u.searchParams.delete(key);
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
  const data = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest("SHA-256", data);
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 24);
}

function isBlockedPrivateHost(urlStr) {
  try {
    const u = new URL(urlStr);
    if (u.pathname.startsWith("/demo-site/")) return false;
    const h = u.hostname.toLowerCase();
    if (
      h === "localhost" ||
      h === "0.0.0.0" ||
      h === "127.0.0.1" ||
      h === "[::1]" ||
      h.startsWith("10.") ||
      h.startsWith("192.168.") ||
      h.startsWith("169.254.") ||
      /^172\.(1[6-9]|2\d|3[0-1])\./.test(h)
    ) {
      return true;
    }
    return false;
  } catch {
    return true;
  }
}

async function checkRobots(targetUrl) {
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
  if (isBlockedPrivateHost(targetUrl)) {
    return {
      allowed: false,
      status: "disallowed",
      robots_url: "",
      crawl_delay: null,
      matched_rule: "Akses ke jaringan internal/lokal diblokir pada server publik",
      raw_preview: "",
      checked_at: nowIso(),
    };
  }

  const robotsUrl = `${u.protocol}//${u.host}/robots.txt`;
  let rawText = "";
  if (u.pathname.startsWith("/demo-site/")) {
    rawText = DEMO_ROBOTS;
  } else {
    try {
      const resp = await fetch(robotsUrl, { headers: { "User-Agent": USER_AGENT } });
      if (resp.status === 404 || resp.status === 410) {
        return {
          allowed: true,
          status: "no_robots_txt",
          robots_url: robotsUrl,
          crawl_delay: null,
          matched_rule: `HTTP ${resp.status} (Tidak ada robots.txt — diizinkan sesuai RFC 9309)`,
          raw_preview: "",
          checked_at: nowIso(),
        };
      }
      if (resp.status === 401 || resp.status === 403) {
        return {
          allowed: false,
          status: "disallowed",
          robots_url: robotsUrl,
          crawl_delay: null,
          matched_rule: `HTTP ${resp.status} pada robots.txt — akses dibatasi penuh`,
          raw_preview: "",
          checked_at: nowIso(),
        };
      }
      rawText = (await resp.text()).slice(0, 8000);
    } catch (err) {
      return {
        allowed: false,
        status: "unreachable",
        robots_url: robotsUrl,
        crawl_delay: null,
        matched_rule: `Gagal menghubungi server: ${err.message}`,
        raw_preview: "",
        checked_at: nowIso(),
      };
    }
  }

  const path = u.pathname + (u.search || "");
  let applies = false;
  let allowed = true;
  let matchedRule = "Diizinkan (tidak ada aturan Disallow yang melarang path ini)";
  let crawlDelay = null;
  let longestMatch = -1;

  for (const rawLine of rawText.split(/\r?\n/)) {
    const line = rawLine.split("#")[0].trim();
    const idx = line.indexOf(":");
    if (idx === -1) continue;
    const key = line.slice(0, idx).trim().toLowerCase();
    const val = line.slice(idx + 1).trim();
    if (key === "user-agent") {
      const ua = val.toLowerCase();
      applies = ua === "*" || ua === "collectorstudiobot";
    } else if (applies && key === "crawl-delay") {
      const n = parseFloat(val);
      if (!Number.isNaN(n)) crawlDelay = n;
    } else if (applies && (key === "disallow" || key === "allow") && val) {
      const prefix = val.replace(/\*+$/, "");
      if (val === "/" || path.startsWith(prefix)) {
        if (prefix.length >= longestMatch) {
          longestMatch = prefix.length;
          allowed = key === "allow";
          matchedRule = `${key === "allow" ? "Allow" : "Disallow"}: ${val}`;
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
}

async function fetchTargetBody(targetUrl, preferredType = "auto") {
  const u = new URL(targetUrl);
  if (u.pathname === "/demo-site/catalog") return { status: 200, ctype: "text/html", body: DEMO_CATALOG_HTML };
  if (u.pathname === "/demo-site/news-feed.xml") return { status: 200, ctype: "application/rss+xml", body: DEMO_RSS_XML };

  const accept =
    preferredType === "json"
      ? "application/json, text/plain;q=0.9, */*;q=0.8"
      : "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8";
  const resp = await fetch(targetUrl, {
    headers: { "User-Agent": USER_AGENT, Accept: accept },
    redirect: "follow",
  });
  const body = (await resp.text()).replace(/^\uFEFF/, "");
  return { status: resp.status, ctype: (resp.headers.get("content-type") || "").toLowerCase(), body };
}

function querySelectorSimple(fragmentHtml, selector, attr = "text", multiple = false) {
  const sel = (selector || "").trim();
  if (!sel) {
    if (attr === "href" || attr === "src") {
      const m = fragmentHtml.match(new RegExp(`${attr}\\s*=\\s*["']([^"']*)["']`, "i"));
      return m ? m[1] : "";
    }
    return stripHtml(fragmentHtml);
  }
  // Extract tag and optional class from last token e.g. "h3.book-title a" -> last token "a" or "p.price-raw"
  const parts = sel.split(/\s+/).filter((p) => p !== ">");
  const last = parts[parts.length - 1];
  const tagMatch = last.match(/^[a-zA-Z0-9]+/);
  const clsMatches = [...last.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((m) => m[1]);
  const tag = tagMatch ? tagMatch[0] : "[a-zA-Z0-9]+";

  const re = new RegExp(`<(${tag})(\\s[^>]*)?>([\\s\\S]*?)<\\/\\1>`, "gi");
  const hits = [];
  let m;
  while ((m = re.exec(fragmentHtml)) !== null) {
    const attrsStr = m[2] || "";
    const inner = m[3] || "";
    if (clsMatches.length > 0) {
      const clsAttr = (attrsStr.match(/class\s*=\s*["']([^"']*)["']/i) || [])[1] || "";
      const clsSet = new Set(clsAttr.split(/\s+/));
      if (!clsMatches.every((c) => clsSet.has(c))) continue;
    }
    let val = "";
    if (attr === "text") val = unescapeHtml(inner.replace(/<[^>]+>/g, " "));
    else if (attr === "html") val = inner;
    else {
      const am = attrsStr.match(new RegExp(`${attr}\\s*=\\s*["']([^"']*)["']`, "i"));
      val = am ? unescapeHtml(am[1]) : "";
    }
    hits.push(val);
    if (!multiple) break;
  }
  return multiple ? hits : hits[0] ?? "";
}

function extractBlocksBySelector(htmlText, itemSelector) {
  const sel = (itemSelector || "").trim();
  if (!sel) return [];
  const parts = sel.split(/\s+/);
  const last = parts[parts.length - 1];
  const tag = (last.match(/^[a-zA-Z0-9]+/) || ["div"])[0];
  const clsMatches = [...last.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((m) => m[1]);
  const re = new RegExp(`<(${tag})(\\s[^>]*)?>([\\s\\S]*?)<\\/\\1>`, "gi");
  const blocks = [];
  let m;
  while ((m = re.exec(htmlText)) !== null) {
    const attrsStr = m[2] || "";
    if (clsMatches.length > 0) {
      const clsAttr = (attrsStr.match(/class\s*=\s*["']([^"']*)["']/i) || [])[1] || "";
      const clsSet = new Set(clsAttr.split(/\s+/));
      if (!clsMatches.every((c) => clsSet.has(c))) continue;
    }
    blocks.push(m[0]);
  }
  return blocks;
}

function autoExtractHtml(htmlText, currentUrl) {
  const cleanBody = htmlText.replace(/<(script|style|nav|footer|aside)[^>]*>[\s\S]*?<\/\1>/gi, " ");
  const records = [];
  const headingRe = /<(h1|h2|h3)(\s[^>]*)?>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = headingRe.exec(cleanBody)) !== null && records.length < 60) {
    const inner = m[3];
    const title = normWs(stripHtml(inner));
    if (!title) continue;
    const linkMatch = inner.match(/href\s*=\s*["']([^"']*)["']/i);
    const afterSlice = cleanBody.slice(m.index + m[0].length, m.index + m[0].length + 600);
    const pMatch = afterSlice.match(/<p(\s[^>]*)?>([\s\S]*?)<\/p>/i);
    records.push({
      title,
      summary: pMatch ? normWs(stripHtml(pMatch[2])) : "",
      url: linkMatch ? linkMatch[1] : currentUrl,
    });
  }
  if (records.length === 0) {
    const titleM = htmlText.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
    const pM = cleanBody.match(/<p[^>]*>([\s\S]*?)<\/p>/i);
    if (titleM || pM) {
      records.push({
        title: titleM ? normWs(stripHtml(titleM[1])) : currentUrl,
        summary: pM ? normWs(stripHtml(pM[1])) : "",
        url: currentUrl,
      });
    }
  }
  return records;
}

function extractArticleReader(htmlText, url) {
  const titleTag = (htmlText.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i) || htmlText.match(/<title[^>]*>([\s\S]*?)<\/title>/i) || [])[1] || url;
  const authorMeta = (htmlText.match(/<meta[^>]+name=["']author["'][^>]+content=["']([^"']+)["']/i) || [])[1] || "";
  const cleanedDom = htmlText.replace(/<(script|style|noscript|nav|footer|aside|form)[^>]*>[\s\S]*?<\/\1>/gi, " ");
  const mainSlice = (cleanedDom.match(/<article[^>]*>([\s\S]*?)<\/article>/i) || cleanedDom.match(/<main[^>]*>([\s\S]*?)<\/main>/i) || [null, cleanedDom])[1];

  const blockRe = /<(h2|h3|p|li|blockquote)(\s[^>]*)?>([\s\S]*?)<\/\1>/gi;
  const plainParts = [normWs(stripHtml(titleTag))];
  const mdParts = [`# ${normWs(stripHtml(titleTag))}`];
  const seen = new Set([plainParts[0].toLowerCase()]);
  let m;
  let pCount = 0;

  while ((m = blockRe.exec(mainSlice)) !== null) {
    const tag = m[1].toLowerCase();
    const txt = normWs(stripHtml(m[3]));
    if (txt.length < 4 || seen.has(txt.toLowerCase())) continue;
    seen.add(txt.toLowerCase());
    if (tag === "h2") {
      plainParts.push(`\n${txt}`);
      mdParts.push(`## ${txt}`);
    } else if (tag === "h3") {
      plainParts.push(`\n${txt}`);
      mdParts.push(`### ${txt}`);
    } else if (tag === "li") {
      plainParts.push(`- ${txt}`);
      mdParts.push(`- ${txt}`);
    } else if (tag === "blockquote") {
      plainParts.push(`"${txt}"`);
      mdParts.push(`> ${txt}`);
    } else {
      plainParts.push(txt);
      mdParts.push(txt);
      pCount++;
    }
  }

  const plainText = plainParts.join("\n\n").trim();
  const markdown = mdParts.join("\n\n").trim();
  const wordCount = plainText.split(/\s+/).filter(Boolean).length;
  let siteName = "";
  try { siteName = new URL(url).hostname; } catch {}

  return {
    title: normWs(stripHtml(titleTag)),
    author: normWs(authorMeta),
    published_at: "",
    site_name: siteName,
    url: cleanUrl(url),
    word_count: wordCount,
    reading_minutes: Math.max(1, Math.round(wordCount / 200)),
    paragraph_count: pCount,
    plain_text: plainText,
    markdown,
  };
}

function extractRss(xmlText) {
  const items = [];
  const re = /<(item|entry)(\s[^>]*)?>([\s\S]*?)<\/\1>/gi;
  let m;
  while ((m = re.exec(xmlText)) !== null) {
    const block = m[3];
    const getTag = (t) => {
      const tm = block.match(new RegExp(`<${t}[^>]*><!\\[CDATA\\[([\\s\\S]*?)\\]\\]><\\/${t}>|<${t}[^>]*>([\\s\\S]*?)<\\/${t}>`, "i"));
      return tm ? (tm[1] ?? tm[2] ?? "") : "";
    };
    const hrefAttr = (block.match(/<link[^>]+href=["']([^"']+)["']/i) || [])[1];
    items.push({
      title: getTag("title"),
      url: hrefAttr || getTag("link"),
      published_at: getTag("pubDate") || getTag("published") || getTag("updated"),
      category: getTag("category"),
      summary: getTag("description") || getTag("summary"),
    });
  }
  return items;
}

function applyFieldTransform(rawVal, transforms, baseUrl, cfg) {
  if (Array.isArray(rawVal)) {
    return [...new Set(rawVal.map((v) => applyFieldTransform(v, transforms, baseUrl, cfg)).filter(Boolean))];
  }
  let s = rawVal === null || rawVal === undefined ? "" : String(rawVal);
  if (cfg.strip_html !== false) s = stripHtml(s);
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
      } else if (low.includes("habis") || low.includes("out of stock")) {
        res = "Habis";
      }
    } else if (op === "date_iso") {
      const d = new Date(String(res));
      if (!Number.isNaN(d.getTime())) res = d.toISOString().slice(0, 19);
    } else if (op === "titlecase") {
      res = String(res).toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());
    } else if (op === "lowercase") {
      res = String(res).toLowerCase();
    }
  }
  if (typeof res === "string" && cfg.resolve_urls !== false && /^https?:\/\//i.test(res)) {
    res = cleanUrl(res, baseUrl);
  }
  return res;
}

async function runCleaning(rawRecords, fieldsSchema, cleaningConfig, baseUrl) {
  const cfg = cleaningConfig || {};
  const fmap = Object.fromEntries((fieldsSchema || []).filter((f) => f.name).map((f) => [f.name, f]));
  const seenHashes = new Set();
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
      const cv = applyFieldTransform(rv, trans, baseUrl, cfg);
      cleaned[k] = cv;
      if (rv !== cv) {
        transformed++;
        changes.push({ field: k, before: rv, after: cv });
      }
      if (cfg.drop_empty_required !== false && spec.required && (cv === "" || cv === null || (Array.isArray(cv) && cv.length === 0))) {
        missingReq = true;
      }
    }

    const nonEmpty = Object.values(cleaned).filter((v) => v !== "" && v !== null && (!Array.isArray(v) || v.length > 0));
    if (nonEmpty.length === 0 || missingReq) {
      dropped++;
      continue;
    }

    const dKey = (cfg.dedupe_key || "").trim();
    const basis = dKey && cleaned[dKey] ? `${dKey}:${cleaned[dKey]}` : JSON.stringify(cleaned);
    const recHash = await sha256Short(basis);
    if (cfg.deduplicate !== false && seenHashes.has(recHash)) {
      batchDupes++;
      continue;
    }
    seenHashes.add(recHash);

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

async function extractSmart(body, ctype, requestedType, itemSelector, fields, currentUrl) {
  const sample = (body || "").trimStart();
  const low = sample.slice(0, 800).toLowerCase();
  const detected = sample.startsWith("{") || sample.startsWith("[")
    ? "json"
    : low.includes("<rss") || low.includes("<feed")
      ? "rss"
      : "html";

  let eff = requestedType === "auto" || !requestedType ? detected : requestedType;
  let notice = null;
  if ((requestedType === "json" || requestedType === "rss") && detected === "html") {
    eff = "html";
    notice = `URL mengembalikan halaman web HTML; sistem otomatis beralih ke ekstraksi HTML.`;
  }

  if (eff === "article") {
    const art = extractArticleReader(body, currentUrl);
    return {
      rawRecords: [{ title: art.title, author: art.author, word_count: art.word_count, content: art.plain_text, url: art.url }],
      effFields: [{ name: "title", required: true }, { name: "content", required: true }, { name: "url", transforms: ["url"] }],
      notice,
    };
  }
  if (eff === "rss") {
    return {
      rawRecords: extractRss(body),
      effFields: fields && fields.length ? fields : [
        { name: "title", required: true },
        { name: "url", transforms: ["url"], required: true },
        { name: "published_at", transforms: ["date_iso"] },
        { name: "category", transforms: ["trim"] },
        { name: "summary", transforms: ["trim"] },
      ],
      notice,
    };
  }
  if (eff === "json") {
    const parsed = JSON.parse(sample);
    const arr = Array.isArray(parsed) ? parsed : (parsed.data || parsed.items || parsed.results || [parsed]);
    const rows = (Array.isArray(arr) ? arr : [arr]).filter((o) => o && typeof o === "object").map((o) => {
      const flat = {};
      for (const [k, v] of Object.entries(o)) {
        if (typeof v !== "object" || v === null) flat[k] = v ?? "";
      }
      return flat;
    });
    return { rawRecords: rows, effFields: [], notice };
  }

  // HTML
  const hasCustomSel = (fields || []).some((f) => (f.selector || "").trim() !== "");
  if (!notice && (itemSelector || "").trim() && hasCustomSel) {
    const blocks = extractBlocksBySelector(body, itemSelector);
    const rows = blocks.map((blk) => {
      const r = {};
      for (const f of fields) {
        if (!f.name) continue;
        r[f.name] = querySelectorSimple(blk, f.selector, f.attr || "text", Boolean(f.multiple));
      }
      return r;
    });
    return { rawRecords: rows, effFields: fields, notice };
  }

  const autoRows = autoExtractHtml(body, currentUrl);
  return {
    rawRecords: autoRows,
    effFields: [
      { name: "title", transforms: ["trim"], required: true },
      { name: "summary", transforms: ["trim"] },
      { name: "url", transforms: ["url"] },
    ],
    notice,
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
          { name: "title", selector: "a", attr: "title", transforms: ["trim"], required: true },
          { name: "price_gbp", selector: "p.price_color", attr: "text", transforms: ["currency"], required: true },
          { name: "availability", selector: "p.instock", attr: "text", transforms: ["stock_status"], required: false },
          { name: "url", selector: "a", attr: "href", transforms: ["url"], required: true },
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
          { name: "title", selector: "a", attr: "text", transforms: ["trim"], required: true },
          { name: "category", selector: "span.badge-cat", attr: "text", transforms: ["titlecase"], required: false },
          { name: "price_idr", selector: "p.price-raw", attr: "text", transforms: ["currency"], required: true },
          { name: "stock", selector: "p.stock-raw", attr: "text", transforms: ["stock_status"], required: false },
          { name: "url", selector: "a", attr: "href", transforms: ["url"], required: true },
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

async function executeRun(sourceId, triggerType = "manual") {
  const t0 = Date.now();
  const src = DB.sources.find((s) => s.id === sourceId);
  if (!src) throw new Error("Sumber tidak ditemukan");

  const logs = [`Memulai pengambilan '${src.name}' (${triggerType})`];
  const robots = await checkRobots(src.target_url);
  src.robots_status = robots.status;
  src.robots_crawl_delay = robots.crawl_delay;
  src.robots_checked_at = robots.checked_at;

  if (!robots.allowed) {
    const msg = `Dihentikan oleh kebijakan robots.txt (${robots.matched_rule})`;
    logs.push(msg);
    const runObj = {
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
    DB.runs.unshift(runObj);
    return runObj;
  }

  try {
    logs.push(`Izin robots.txt terverifikasi: ${robots.matched_rule}`);
    const fetched = await fetchTargetBody(src.target_url, src.source_type);
    if (fetched.status >= 400) throw new Error(`HTTP ${fetched.status} dari server target`);

    const { rawRecords, effFields, notice } = await extractSmart(
      fetched.body,
      fetched.ctype,
      src.source_type,
      src.item_selector,
      src.fields,
      src.target_url
    );
    if (notice) logs.push(notice);
    logs.push(`Mengekstrak ${rawRecords.length} baris mentah`);

    const { cleanedItems, stats } = await runCleaning(rawRecords, effFields, src.cleaning_config, src.target_url);

    let inserted = 0;
    let updated = 0;
    let dbDupes = 0;
    for (const it of cleanedItems) {
      const existing = DB.items.find((x) => x.source_id === src.id && x.record_hash === it.record_hash);
      if (!existing) {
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
      } else if (JSON.stringify(existing.cleaned_data) !== JSON.stringify(it.cleaned_data)) {
        existing.cleaned_data = it.cleaned_data;
        existing.raw_data = it.raw_data;
        existing.changes = it.changes;
        updated++;
      } else {
        dbDupes++;
      }
    }

    logs.push(`Pembersihan selesai: ${stats.cleaned_count} valid, ${stats.dropped_count} dibuang, ${inserted} baru disimpan`);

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
      duplicate_count: stats.batch_duplicate_count + dbDupes,
      dropped_count: stats.dropped_count,
      transformed_fields_count: stats.transformed_fields_count,
      duration_ms: Math.max(12, Date.now() - t0),
      error_message: null,
      logs,
      started_at: nowIso(),
    };
    DB.runs.unshift(runObj);
    return runObj;
  } catch (err) {
    logs.push(`Gagal: ${err.message}`);
    const runObj = {
      id: DB.nextRunId++,
      source_id: src.id,
      source_name: src.name,
      target_url: src.target_url,
      trigger_type: triggerType,
      status: "failed",
      robots_allowed: true,
      pages_fetched: 0,
      raw_count: 0,
      cleaned_count: 0,
      saved_count: 0,
      updated_count: 0,
      duplicate_count: 0,
      dropped_count: 0,
      transformed_fields_count: 0,
      duration_ms: Date.now() - t0,
      error_message: err.message,
      logs,
      started_at: nowIso(),
    };
    DB.runs.unshift(runObj);
    return runObj;
  }
}

async function ensureSeeded() {
  if (DB.initialized) {
    // Trigger any due schedules lazily
    const now = Date.now();
    for (const sch of DB.schedules) {
      if (sch.enabled && sch.next_run_at && Date.parse(sch.next_run_at) <= now) {
        sch.last_run_at = nowIso();
        sch.next_run_at = new Date(now + (sch.interval_minutes || 30) * 60000).toISOString();
        await executeRun(sch.source_id, "scheduled");
      }
    }
    return;
  }
  DB.initialized = true;
  const presets = getPresets();
  const s1Cfg = presets[2].config;
  const s2Cfg = presets[3].config;

  const s1 = { id: DB.nextSourceId++, ...s1Cfg, robots_status: "allowed", created_at: nowIso() };
  const s2 = { id: DB.nextSourceId++, ...s2Cfg, robots_status: "allowed", created_at: nowIso() };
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
      next_run_at: new Date(Date.now() + 6 * 3600 * 1000).toISOString(),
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
      next_run_at: new Date(Date.now() + 30 * 60 * 1000).toISOString(),
    }
  );

  await executeRun(s1.id, "scheduled");
  await executeRun(s2.id, "manual");
}

function jsonResp(status, data) {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type, Authorization",
      "Access-Control-Expose-Headers": "Content-Disposition",
      "Cache-Control": "no-store",
    },
  });
}

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
          "Access-Control-Allow-Headers": "Content-Type, Authorization",
          "Access-Control-Max-Age": "86400",
        },
      });
    }

    await ensureSeeded();
    const url = new URL(request.url);
    const path = url.pathname;
    const method = request.method;

    if (path === "/" || path === "/api/health") {
      return jsonResp(200, { ok: true, status: "healthy", service: "Kolektor Edge API" });
    }

    if (method === "GET" && path === "/api/stats") {
      const dbBytes = new TextEncoder().encode(JSON.stringify(DB.items)).length + 8192;
      return jsonResp(200, {
        total_sources: DB.sources.length,
        allowed_sources: DB.sources.filter((s) => s.robots_status === "allowed" || s.robots_status === "no_robots_txt").length,
        active_schedules: DB.schedules.filter((s) => s.enabled).length,
        total_items: DB.items.length,
        total_runs: DB.runs.length,
        sum_raw: DB.runs.reduce((a, r) => a + (r.raw_count || 0), 0),
        sum_saved: DB.runs.reduce((a, r) => a + (r.saved_count || 0) + (r.updated_count || 0), 0),
        sum_duplicates: DB.runs.reduce((a, r) => a + (r.duplicate_count || 0), 0),
        sum_dropped: DB.runs.reduce((a, r) => a + (r.dropped_count || 0), 0),
        sum_transformed: DB.runs.reduce((a, r) => a + (r.transformed_fields_count || 0), 0),
        blocked_runs: DB.runs.filter((r) => r.status === "blocked_robots").length,
        db_size_bytes: dbBytes,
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

    if (method === "GET" && path === "/api/presets") {
      return jsonResp(200, { presets: getPresets() });
    }

    if (method === "GET" && path === "/api/sources") {
      const hydrated = DB.sources.map((s) => ({
        ...s,
        is_running: false,
        total_items: DB.items.filter((i) => i.source_id === s.id).length,
        schedule: DB.schedules.find((sch) => sch.source_id === s.id) || null,
      }));
      return jsonResp(200, { sources: hydrated });
    }

    if (method === "GET" && path === "/api/schedules") {
      return jsonResp(200, { schedules: DB.schedules });
    }

    if (method === "GET" && path === "/api/runs") {
      const limit = Number(url.searchParams.get("limit") || 20);
      return jsonResp(200, { runs: DB.runs.slice(0, limit) });
    }

    if (method === "GET" && path === "/api/items") {
      const sid = url.searchParams.get("source_id");
      const search = (url.searchParams.get("search") || "").toLowerCase().trim();
      const limit = Math.min(200, Number(url.searchParams.get("limit") || 25));
      const offset = Math.max(0, Number(url.searchParams.get("offset") || 0));

      let filtered = DB.items;
      if (sid) filtered = filtered.filter((i) => i.source_id === Number(sid));
      if (search) {
        filtered = filtered.filter(
          (i) => JSON.stringify(i.cleaned_data).toLowerCase().includes(search) || (i.item_url || "").toLowerCase().includes(search)
        );
      }
      return jsonResp(200, {
        total: filtered.length,
        limit,
        offset,
        items: filtered.slice(offset, offset + limit),
      });
    }

    if (method === "GET" && path === "/api/export") {
      const fmt = (url.searchParams.get("format") || "csv").toLowerCase();
      const sid = url.searchParams.get("source_id");
      let items = DB.items;
      if (sid) items = items.filter((i) => i.source_id === Number(sid));

      if (fmt === "json") {
        const out = items.map((it) => ({ id: it.id, source: it.source_name, collected_at: it.collected_at, ...it.cleaned_data }));
        return new Response(JSON.stringify(out, null, 2), {
          headers: {
            "Content-Type": "application/json; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
            "Content-Disposition": 'attachment; filename="dataset.json"',
          },
        });
      }
      if (fmt === "jsonl") {
        const lines = items.map((it) => JSON.stringify({ id: it.id, source: it.source_name, collected_at: it.collected_at, ...it.cleaned_data })).join("\n");
        return new Response(lines + "\n", {
          headers: {
            "Content-Type": "application/x-ndjson; charset=utf-8",
            "Access-Control-Allow-Origin": "*",
            "Content-Disposition": 'attachment; filename="dataset.jsonl"',
          },
        });
      }
      const cols = ["id", "source", "collected_at", "item_url"];
      for (const it of items) {
        for (const k of Object.keys(it.cleaned_data || {})) {
          if (!cols.includes(k)) cols.push(k);
        }
      }
      const escCsv = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
      const csvRows = [cols.join(",")];
      for (const it of items) {
        const row = cols.map((c) => {
          if (c === "id") return escCsv(it.id);
          if (c === "source") return escCsv(it.source_name);
          if (c === "collected_at") return escCsv(it.collected_at);
          if (c === "item_url") return escCsv(it.item_url);
          return escCsv(it.cleaned_data[c] ?? "");
        });
        csvRows.push(row.join(","));
      }
      return new Response(csvRows.join("\n"), {
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Access-Control-Allow-Origin": "*",
          "Content-Disposition": 'attachment; filename="dataset.csv"',
        },
      });
    }

    let bodyPayload = {};
    if (method === "POST" || method === "PUT") {
      const txt = await request.text();
      if (txt.trim()) {
        try { bodyPayload = JSON.parse(txt); } catch { return jsonResp(400, { error: "Payload JSON tidak valid" }); }
      }
    }

    if (method === "POST" && path === "/api/robots/check") {
      const info = await checkRobots(bodyPayload.url || "");
      return jsonResp(200, info);
    }

    if (method === "POST" && path === "/api/article/extract") {
      const targetUrl = (bodyPayload.url || "").trim();
      const robots = await checkRobots(targetUrl);
      if (!robots.allowed) {
        return jsonResp(200, { ok: false, blocked_by_robots: true, robots, error: `Ditolak oleh robots.txt (${robots.matched_rule})` });
      }
      try {
        const fetched = await fetchTargetBody(targetUrl, "html");
        if (fetched.status >= 400) return jsonResp(200, { ok: false, robots, error: `HTTP ${fetched.status} dari server target` });
        const article = extractArticleReader(fetched.body, targetUrl);
        let saved = null;
        if (bodyPayload.save_to_db) {
          let arc = DB.sources.find((s) => s.name === "Arsip Salinan Artikel");
          if (!arc) {
            arc = { id: DB.nextSourceId++, name: "Arsip Salinan Artikel", target_url: article.url, source_type: "article", robots_status: robots.status, fields: [], cleaning_config: {}, created_at: nowIso() };
            DB.sources.unshift(arc);
          }
          const recHash = await sha256Short(article.url);
          DB.items.unshift({
            id: DB.nextItemId++,
            source_id: arc.id,
            source_name: arc.name,
            record_hash: recHash,
            item_url: article.url,
            raw_data: { source_url: targetUrl, html_length: fetched.body.length },
            cleaned_data: { title: article.title, author: article.author, word_count: article.word_count, content: article.plain_text, url: article.url },
            changes: [{ field: "content", before: `${fetched.body.length} karakter HTML`, after: `${article.word_count} kata bersih` }],
            collected_at: nowIso(),
          });
          saved = { inserted: 1, source_id: arc.id };
        }
        return jsonResp(200, { ok: true, blocked_by_robots: false, robots, article, saved });
      } catch (err) {
        return jsonResp(400, { ok: false, error: err.message });
      }
    }

    if (method === "POST" && path === "/api/scrape/preview") {
      const targetUrl = (bodyPayload.target_url || "").trim();
      const robots = await checkRobots(targetUrl);
      if (!robots.allowed) {
        return jsonResp(200, { ok: false, blocked_by_robots: true, robots, error: `Ditolak oleh robots.txt (${robots.matched_rule})` });
      }
      try {
        const fetched = await fetchTargetBody(targetUrl, bodyPayload.source_type || "auto");
        if (fetched.status >= 400) return jsonResp(200, { ok: false, robots, error: `HTTP ${fetched.status} saat membuka halaman` });
        const { rawRecords, effFields, notice } = await extractSmart(
          fetched.body,
          fetched.ctype,
          bodyPayload.source_type || "auto",
          bodyPayload.item_selector || "",
          bodyPayload.fields || [],
          targetUrl
        );
        const { cleanedItems, stats } = await runCleaning(rawRecords, effFields, bodyPayload.cleaning_config || {}, targetUrl);
        return jsonResp(200, { ok: true, blocked_by_robots: false, robots, notice, stats, sample_items: cleanedItems.slice(0, 8) });
      } catch (err) {
        return jsonResp(400, { ok: false, error: err.message });
      }
    }

    if (method === "POST" && path === "/api/sources") {
      const robots = await checkRobots(bodyPayload.target_url || "");
      const created = {
        id: DB.nextSourceId++,
        name: (bodyPayload.name || "Sumber Baru").trim(),
        target_url: (bodyPayload.target_url || "").trim(),
        source_type: bodyPayload.source_type || "auto",
        item_selector: bodyPayload.item_selector || "",
        next_page_selector: bodyPayload.next_page_selector || "",
        max_pages: Number(bodyPayload.max_pages || 1),
        rate_limit_ms: Number(bodyPayload.rate_limit_ms || 800),
        fields: bodyPayload.fields || [],
        cleaning_config: bodyPayload.cleaning_config || {},
        robots_status: robots.status,
        robots_crawl_delay: robots.crawl_delay,
        created_at: nowIso(),
      };
      DB.sources.unshift(created);
      return jsonResp(201, { source: created, robots });
    }

    const mRun = path.match(/^\/api\/sources\/(\d+)\/run$/);
    if (method === "POST" && mRun) {
      const runRecord = await executeRun(Number(mRun[1]), "manual");
      return jsonResp(200, { run: runRecord });
    }

    const mSrc = path.match(/^\/api\/sources\/(\d+)$/);
    if (method === "PUT" && mSrc) {
      const idx = DB.sources.findIndex((s) => s.id === Number(mSrc[1]));
      if (idx === -1) return jsonResp(404, { error: "Sumber tidak ditemukan" });
      DB.sources[idx] = { ...DB.sources[idx], ...bodyPayload };
      return jsonResp(200, { source: DB.sources[idx] });
    }
    if (method === "DELETE" && mSrc) {
      const sid = Number(mSrc[1]);
      DB.sources = DB.sources.filter((s) => s.id !== sid);
      DB.schedules = DB.schedules.filter((s) => s.source_id !== sid);
      DB.items = DB.items.filter((i) => i.source_id !== sid);
      return jsonResp(200, { deleted: true });
    }

    if (method === "POST" && path === "/api/schedules") {
      const sid = Number(bodyPayload.source_id);
      const src = DB.sources.find((s) => s.id === sid);
      if (!src) return jsonResp(404, { error: "Sumber tidak ditemukan" });
      const mins = Number(bodyPayload.interval_minutes || 30);
      const nextIso = bodyPayload.enabled !== false ? new Date(Date.now() + mins * 60000).toISOString() : null;
      const existing = DB.schedules.find((s) => s.source_id === sid);
      if (existing) {
        Object.assign(existing, {
          enabled: bodyPayload.enabled !== false,
          schedule_type: bodyPayload.schedule_type || "interval",
          cron_expr: bodyPayload.cron_expr || "0 */6 * * *",
          interval_minutes: mins,
          next_run_at: nextIso,
        });
        return jsonResp(200, { schedule: existing });
      }
      const created = {
        id: DB.nextScheduleId++,
        source_id: sid,
        source_name: src.name,
        target_url: src.target_url,
        enabled: bodyPayload.enabled !== false,
        schedule_type: bodyPayload.schedule_type || "interval",
        cron_expr: bodyPayload.cron_expr || "0 */6 * * *",
        interval_minutes: mins,
        last_run_at: null,
        next_run_at: nextIso,
      };
      DB.schedules.push(created);
      return jsonResp(200, { schedule: created });
    }

    const mSch = path.match(/^\/api\/schedules\/(\d+)$/);
    if (method === "DELETE" && mSch) {
      DB.schedules = DB.schedules.filter((s) => s.id !== Number(mSch[1]));
      return jsonResp(200, { deleted: true });
    }

    const mItem = path.match(/^\/api\/items\/(\d+)$/);
    if (method === "DELETE" && mItem) {
      DB.items = DB.items.filter((i) => i.id !== Number(mItem[1]));
      return jsonResp(200, { deleted: true });
    }

    return jsonResp(404, { error: "Endpoint tidak ditemukan" });
  },
};
