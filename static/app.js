(() => {
  const VALID_VIEWS = new Set(["overview", "reader", "sources", "schedules", "database", "robots"]);

  const SOURCE_TYPE_LABELS = {
    auto: "Otomatis",
    article: "Artikel",
    html: "HTML",
    rss: "RSS XML",
    json: "JSON API",
  };

  const state = {
    mode: "landing",
    activeView: "overview",
    stats: null,
    sources: [],
    schedules: [],
    runs: [],
    presets: [],
    dbItems: [],
    dbTotal: 0,
    dbLimit: 25,
    dbOffset: 0,
    selectedRunId: null,
    selectedItemId: null,
    readerArticle: null,
    readerFormat: "plain",
  };

  const numFmt = new Intl.NumberFormat("id-ID");

  function fmtNum(n) {
    return numFmt.format(Number(n || 0));
  }

  function fmtBytes(bytes) {
    const b = Number(bytes || 0);
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / (1024 * 1024)).toFixed(2)} MB`;
  }

  function fmtDate(iso) {
    if (!iso) return "-";
    try {
      const d = new Date(iso);
      return d.toLocaleString("id-ID", {
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
    } catch {
      return iso;
    }
  }

  function esc(val) {
    const str = val === null || val === undefined ? "" : String(val);
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  let toastTimer = null;
  function showToast(msg, isError = false) {
    const el = document.getElementById("toastBanner");
    if (!el) return;
    el.textContent = msg;
    el.className = isError ? "toast-banner is-error" : "toast-banner";
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.hidden = true;
    }, 4200);
  }

  function resolveInitialApiBase() {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = (params.get("api") || "").trim().replace(/\/+$/, "");
    if (fromQuery) {
      try {
        localStorage.setItem("kolektor_api_base", fromQuery);
      } catch {}
      return fromQuery;
    }
    const fromConfig = String(window.KOLEKTOR_API_BASE || "").trim().replace(/\/+$/, "");
    if (fromConfig) return fromConfig;
    try {
      const saved = (localStorage.getItem("kolektor_api_base") || "").trim().replace(/\/+$/, "");
      if (saved) return saved;
    } catch {}
    return "";
  }

  let apiBaseUrl = resolveInitialApiBase();

  function buildApiUrl(path) {
    if (/^https?:\/\//i.test(path)) return path;
    return apiBaseUrl ? `${apiBaseUrl}${path}` : path;
  }

  async function api(path, options = {}) {
    const opts = {
      headers: { "Content-Type": "application/json" },
      ...options,
    };
    let res;
    try {
      res = await fetch(buildApiUrl(path), opts);
    } catch {
      throw new Error("Server backend belum terhubung atau sedang aktif kembali");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Permintaan gagal (HTTP ${res.status})`);
    }
    return data;
  }

  // =========================================================================
  // LANDING <-> CONSOLE MODE & VIEW ROUTING
  // =========================================================================
  function enterLanding() {
    state.mode = "landing";
    document.body.classList.remove("mode-console");
    document.body.classList.add("mode-landing");
    if (window.location.hash && window.location.hash !== "#top" && window.location.hash !== "#pipeline-showcase") {
      history.replaceState(null, "", window.location.pathname);
    }
    window.scrollTo({ top: 0, behavior: "instant" });
    refreshOverview();
  }

  function openConsole(viewName = "overview") {
    const targetView = VALID_VIEWS.has(viewName) ? viewName : "overview";
    state.mode = "console";
    document.body.classList.remove("mode-landing");
    document.body.classList.add("mode-console");
    switchView(targetView, true);
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function switchView(viewName, updateHash = true) {
    const v = VALID_VIEWS.has(viewName) ? viewName : "overview";
    state.activeView = v;
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.view === v);
    });
    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("is-visible", sec.id === `view-${v}`);
    });
    if (updateHash && state.mode === "console") {
      history.replaceState(null, "", `#${v}`);
    }
    if (v === "overview") refreshOverview();
    if (v === "sources") refreshSources();
    if (v === "schedules") refreshSchedules();
    if (v === "database") refreshDbItems();
  }

  function syncInitialRouteFromHash() {
    const rawHash = (window.location.hash || "").replace(/^#/, "").trim();
    if (rawHash === "console") {
      openConsole("overview");
    } else if (VALID_VIEWS.has(rawHash)) {
      openConsole(rawHash);
    } else {
      state.mode = "landing";
      document.body.classList.add("mode-landing");
      refreshOverview();
    }
  }

  function initHeroMediaAndScroll() {
    const topbar = document.getElementById("landingTopbar");
    if (topbar) {
      const onScroll = () => {
        topbar.classList.toggle("is-scrolled", window.scrollY > 36);
      };
      window.addEventListener("scroll", onScroll, { passive: true });
      onScroll();
    }
  }

  // =========================================================================
  // STATUS BADGES
  // =========================================================================
  function robotsBadgeHtml(status) {
    if (status === "allowed" || status === "no_robots_txt") {
      return `<span class="status-badge badge-ok"><span class="status-dot is-ok"></span>Diizinkan</span>`;
    }
    if (status === "disallowed") {
      return `<span class="status-badge badge-err"><span class="status-dot is-err"></span>Diblokir robots.txt</span>`;
    }
    return `<span class="status-badge badge-neutral">Belum dicek</span>`;
  }

  function runStatusBadge(status) {
    if (status === "completed") {
      return `<span class="status-badge badge-ok">Selesai</span>`;
    }
    if (status === "blocked_robots") {
      return `<span class="status-badge badge-err">Ditolak kebijakan</span>`;
    }
    if (status === "running") {
      return `<span class="status-badge badge-warn">Berjalan</span>`;
    }
    return `<span class="status-badge badge-err">Gagal</span>`;
  }

  // =========================================================================
  // OVERVIEW & 296PX SINGLE-ACCENT PRECISION CHART
  // =========================================================================
  function renderRunsChart(series) {
    const container = document.getElementById("runsChartContainer");
    if (!series || series.length === 0) {
      container.innerHTML = `<p class="mono-muted">Belum ada data eksekusi untuk ditampilkan</p>`;
      return;
    }

    const w = 760;
    const h = 296;
    const padL = 44;
    const padR = 20;
    const padT = 20;
    const padB = 38;
    const innerW = w - padL - padR;
    const innerH = h - padT - padB;

    const maxVal = Math.max(
      5,
      ...series.map((r) => Math.max(r.raw_count || 0, (r.saved_count || 0) + (r.updated_count || 0)))
    );

    const gridSteps = 4;
    let gridSvg = "";
    for (let i = 0; i <= gridSteps; i++) {
      const val = Math.round((maxVal / gridSteps) * i);
      const y = padT + innerH - (i / gridSteps) * innerH;
      gridSvg += `
        <line x1="${padL}" y1="${y.toFixed(1)}" x2="${w - padR}" y2="${y.toFixed(1)}" stroke="rgba(237,237,237,0.06)" stroke-width="1"/>
        <text x="${padL - 10}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#85858b" font-family="JetBrains Mono, monospace" font-size="11">${val}</text>
      `;
    }

    const slotW = innerW / series.length;
    const barW = Math.min(18, Math.max(8, Math.floor(slotW * 0.28)));

    let barsSvg = "";
    series.forEach((r, idx) => {
      const cx = padL + idx * slotW + slotW / 2;
      const rawVal = r.raw_count || 0;
      const validVal =
        r.status === "completed"
          ? Math.max((r.saved_count || 0) + (r.updated_count || 0), Math.max(0, rawVal - (r.dropped_count || 0)))
          : 0;

      const rawH = (rawVal / maxVal) * innerH;
      const validH = (Math.min(maxVal, validVal) / maxVal) * innerH;

      const yRaw = padT + innerH - rawH;
      const yValid = padT + innerH - validH;

      barsSvg += `
        <g>
          <title>Eksekusi #${r.id} (${esc(r.source_name)}) — Mentah: ${rawVal}, Valid bersih: ${validVal}</title>
          <rect x="${(cx - barW - 2).toFixed(1)}" y="${yRaw.toFixed(1)}" width="${barW}" height="${Math.max(2, rawH).toFixed(1)}" rx="3" fill="#3a3a3f"/>
          <rect x="${(cx + 2).toFixed(1)}" y="${yValid.toFixed(1)}" width="${barW}" height="${Math.max(2, validH).toFixed(1)}" rx="3" fill="#2dd4bf"/>
          <text x="${cx.toFixed(1)}" y="${h - 12}" text-anchor="middle" fill="#85858b" font-family="JetBrains Mono, monospace" font-size="11">#${r.id}</text>
        </g>
      `;
    });

    container.innerHTML = `
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="296" role="img" aria-label="Grafik perbandingan baris mentah dan hasil bersih">
        ${gridSvg}
        ${barsSvg}
      </svg>
    `;
  }

  function renderSourceBreakdown(list) {
    const el = document.getElementById("sourceBreakdownList");
    if (!list || list.length === 0) {
      el.innerHTML = `<p class="mono-muted">Belum ada sumber terdaftar</p>`;
      return;
    }
    const maxCount = Math.max(1, ...list.map((x) => x.item_count || 0));
    el.innerHTML = list
      .map((item, idx) => {
        const pct = Math.round(((item.item_count || 0) / maxCount) * 100);
        const fillCls = idx === 0 ? "rank-bar-fill" : "rank-bar-fill is-muted";
        return `
          <div class="rank-row">
            <div class="rank-row-top">
              <span class="rank-name">${esc(item.name)}</span>
              <span class="rank-count">${fmtNum(item.item_count)}</span>
            </div>
            <div class="rank-bar-track">
              <div class="${fillCls}" style="width: ${pct}%"></div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  function renderRunsTable(runs) {
    const tbody = document.getElementById("runsTableBody");
    if (!runs || runs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="9" class="mono-muted">Belum ada eksekusi tercatat</td></tr>`;
      return;
    }
    tbody.innerHTML = runs
      .map((r) => {
        const saved = (r.saved_count || 0) + (r.updated_count || 0);
        const filtered = (r.dropped_count || 0) + (r.duplicate_count || 0);
        const trig = r.trigger_type === "scheduled" ? "Terjadwal" : "Manual";
        const selCls = state.selectedRunId === r.id ? "clickable-row is-selected" : "clickable-row";
        return `
          <tr class="${selCls}" data-run-id="${r.id}" tabindex="0">
            <td class="mono-muted">#${r.id}</td>
            <td>${esc(r.source_name)}</td>
            <td><span class="mono-tag">${trig}</span></td>
            <td>${runStatusBadge(r.status)}</td>
            <td class="num-col">${fmtNum(r.raw_count)}</td>
            <td class="num-col">${fmtNum(saved)}</td>
            <td class="num-col">${fmtNum(filtered)}</td>
            <td class="num-col">${fmtNum(r.duration_ms)} ms</td>
            <td class="mono-muted">${fmtDate(r.started_at)}</td>
          </tr>
        `;
      })
      .join("");

    const openLog = (id) => {
      const run = state.runs.find((x) => x.id === id);
      if (!run) return;
      state.selectedRunId = id;
      tbody.querySelectorAll("tr[data-run-id]").forEach((row) => {
        row.classList.toggle("is-selected", Number(row.dataset.runId) === id);
      });
      document.getElementById("runLogTitle").textContent = `Log eksekusi #${run.id} — ${run.source_name}`;
      document.getElementById("runLogContent").textContent = (run.logs || []).join("\n") || "Tidak ada catatan log";
      document.getElementById("runLogDrawer").hidden = false;
    };

    tbody.querySelectorAll("tr[data-run-id]").forEach((tr) => {
      const id = Number(tr.dataset.runId);
      tr.addEventListener("click", () => openLog(id));
      tr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          openLog(id);
        }
      });
    });
  }

  function renderHeroLivePreview(items, stats) {
    const listEl = document.getElementById("heroLiveItemsList");
    const rawPre = document.getElementById("heroRawSnippetPre");
    const footMeta = document.getElementById("heroPipelineFootMeta");
    if (!listEl || !rawPre || !footMeta) return;

    footMeta.textContent = `${fmtNum(stats.total_items)} baris bersih tersimpan · ${fmtNum(stats.active_schedules)} jadwal aktif`;

    if (!items || items.length === 0) {
      listEl.innerHTML = `<div class="hero-clean-item"><span class="mono-muted">Belum ada data tersimpan di database</span></div>`;
      rawPre.textContent = "Masukkan URL halaman web di atas untuk mengekstrak data pertama Anda";
      return;
    }

    listEl.innerHTML = items
      .slice(0, 3)
      .map((it) => {
        const cd = it.cleaned_data || {};
        const mainText = cd.title || cd.quote || cd.heading || Object.values(cd)[0] || it.source_name;
        const shortTitle = String(mainText).length > 68 ? String(mainText).slice(0, 68) + "…" : String(mainText);
        const secondaryVal =
          cd.price_idr !== undefined
            ? `Rp ${fmtNum(cd.price_idr)}`
            : cd.category || cd.author || it.source_name;
        return `
          <div class="hero-clean-item">
            <div class="hero-clean-title">${esc(shortTitle)}</div>
            <div class="hero-clean-meta">
              <span>${esc(secondaryVal)}</span>
              <span>${fmtNum((it.changes || []).length)} dibersihkan</span>
            </div>
          </div>
        `;
      })
      .join("");

    rawPre.textContent = JSON.stringify(items[0].raw_data || {}, null, 2);
  }

  async function refreshOverview() {
    try {
      const [stats, runsData, sourcesData, latestItems] = await Promise.all([
        api("/api/stats"),
        api("/api/runs?limit=15"),
        api("/api/sources"),
        api("/api/items?limit=3&offset=0"),
      ]);
      state.stats = stats;
      state.runs = runsData.runs || [];
      state.sources = sourcesData.sources || [];

      // Update Hero Telemetry & Live Workbench
      const elHeroItems = document.getElementById("heroStatItems");
      if (elHeroItems) {
        elHeroItems.textContent = fmtNum(stats.total_items);
        document.getElementById("heroStatSources").textContent = fmtNum(stats.allowed_sources);
        document.getElementById("heroStatCleaned").textContent = fmtNum(stats.sum_transformed);
        document.getElementById("heroStatSchedules").textContent = fmtNum(stats.active_schedules);
      }
      renderHeroLivePreview(latestItems.items || [], stats);

      // Update Sidebar & Console Stat Cards
      document.getElementById("navCountSources").textContent = fmtNum(stats.total_sources);
      document.getElementById("navCountSchedules").textContent = fmtNum(stats.active_schedules);
      document.getElementById("navCountItems").textContent = fmtNum(stats.total_items);
      document.getElementById("dbSizeFooter").textContent = `SQLite ${fmtBytes(stats.db_size_bytes)}`;

      const schedOk = stats.scheduler && stats.scheduler.running;
      document.getElementById("schedulerDot").className = schedOk ? "status-dot is-live" : "status-dot is-err";
      document.getElementById("schedulerStateLabel").textContent = schedOk ? "Penjadwal aktif" : "Penjadwal berhenti";

      document.getElementById("statTotalItems").textContent = fmtNum(stats.total_items);
      document.getElementById("statDbInfo").textContent = `Ukuran berkas ${fmtBytes(stats.db_size_bytes)}`;
      document.getElementById("statAllowedSources").textContent = `${fmtNum(stats.allowed_sources)} / ${fmtNum(stats.total_sources)}`;
      document.getElementById("statBlockedMeta").textContent = `${fmtNum(stats.blocked_runs)} percobaan diblokir kebijakan`;
      document.getElementById("statTransformed").textContent = fmtNum(stats.sum_transformed);
      document.getElementById("statDroppedMeta").textContent = `${fmtNum(stats.sum_dropped + stats.sum_duplicates)} baris korup atau duplikat disaring`;
      document.getElementById("statSchedules").textContent = fmtNum(stats.active_schedules);
      document.getElementById("statRunsTotal").textContent = `${fmtNum(stats.total_runs)} total eksekusi tercatat`;

      renderRunsChart(stats.run_series || []);
      renderSourceBreakdown(stats.source_breakdown || []);
      renderRunsTable(state.runs);
      syncSourceDropdowns();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // =========================================================================
  // SOURCES MANAGEMENT
  // =========================================================================
  function syncSourceDropdowns() {
    const schSel = document.getElementById("schSourceSelect");
    const dbSel = document.getElementById("dbSourceFilter");
    const prevDbVal = dbSel.value;

    schSel.innerHTML = state.sources
      .map((s) => `<option value="${s.id}">${esc(s.name)} (${esc(s.target_url)})</option>`)
      .join("");

    dbSel.innerHTML =
      `<option value="">Semua sumber data</option>` +
      state.sources.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    dbSel.value = prevDbVal;
  }

  async function refreshSources() {
    try {
      const [srcRes, presetRes] = await Promise.all([api("/api/sources"), api("/api/presets")]);
      state.sources = srcRes.sources || [];
      state.presets = presetRes.presets || [];
      document.getElementById("navCountSources").textContent = fmtNum(state.sources.length);

      const presetSel = document.getElementById("presetSelect");
      presetSel.innerHTML =
        `<option value="">Pilih template siap pakai</option>` +
        state.presets.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join("");

      const tbody = document.getElementById("sourcesTableBody");
      if (state.sources.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="mono-muted">Belum ada sumber terdaftar</td></tr>`;
        return;
      }

      tbody.innerHTML = state.sources
        .map((s) => {
          const schText = s.schedule
            ? s.schedule.enabled
              ? s.schedule.schedule_type === "cron"
                ? `Cron ${s.schedule.cron_expr}`
                : `Setiap ${s.schedule.interval_minutes} mnt`
              : "Dijeda"
            : "Manual";
          const fmtLabel = SOURCE_TYPE_LABELS[s.source_type] || s.source_type;
          return `
            <tr>
              <td>
                <div><strong>${esc(s.name)}</strong></div>
                <div class="mono-muted">${esc(s.target_url)}</div>
              </td>
              <td><span class="mono-tag">${esc(fmtLabel)}</span></td>
              <td>${robotsBadgeHtml(s.robots_status)}</td>
              <td class="mono-muted">${esc(schText)}</td>
              <td class="num-col">${fmtNum(s.total_items)}</td>
              <td class="actions-col">
                <div class="row-actions">
                  <button type="button" class="btn btn-primary btn-sm" data-run-src="${s.id}">${s.is_running ? "Berjalan" : "Jalankan"}</button>
                  <button type="button" class="btn btn-secondary btn-sm" data-edit-src="${s.id}">Edit</button>
                  <button type="button" class="btn btn-danger btn-sm" data-del-src="${s.id}">Hapus</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("");

      tbody.querySelectorAll("[data-run-src]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = Number(btn.dataset.runSrc);
          btn.disabled = true;
          btn.textContent = "Memproses";
          try {
            const res = await api(`/api/sources/${id}/run`, { method: "POST", body: "{}" });
            const r = res.run;
            if (r.status === "blocked_robots") {
              showToast(`Diblokir kebijakan robots.txt: ${r.error_message}`, true);
            } else if (r.status === "failed") {
              showToast(`Eksekusi gagal: ${r.error_message}`, true);
            } else {
              showToast(
                `Selesai: ${r.raw_count} diekstrak, ${r.saved_count} baru disimpan, ${r.duplicate_count + r.dropped_count} disaring`
              );
            }
            await refreshSources();
            await refreshOverview();
          } catch (err) {
            showToast(err.message, true);
          } finally {
            btn.disabled = false;
            btn.textContent = "Jalankan";
          }
        });
      });

      tbody.querySelectorAll("[data-edit-src]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const src = state.sources.find((x) => x.id === Number(btn.dataset.editSrc));
          if (src) populateSourceEditor(src);
        });
      });

      tbody.querySelectorAll("[data-del-src]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = Number(btn.dataset.delSrc);
          if (!window.confirm("Hapus sumber ini beserta seluruh riwayat dan datanya?")) return;
          try {
            await api(`/api/sources/${id}`, { method: "DELETE" });
            showToast("Sumber berhasil dihapus");
            refreshSources();
            refreshOverview();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });

      syncSourceDropdowns();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function createFieldRowHtml(field = {}) {
    const f = {
      name: field.name || "",
      selector: field.selector || "",
      attr: field.attr || "text",
      transforms: Array.isArray(field.transforms) ? field.transforms[0] || "trim" : field.transforms || "trim",
      required: Boolean(field.required),
      multiple: Boolean(field.multiple),
    };
    return `
      <tr class="field-schema-row">
        <td><input type="text" class="input-control input-sm mono-input f-name" placeholder="Nama kolom" value="${esc(f.name)}"></td>
        <td><input type="text" class="input-control input-sm mono-input f-sel" placeholder="Otomatis" value="${esc(f.selector)}"></td>
        <td>
          <select class="input-control input-sm f-attr">
            ${["text", "href", "src", "title", "class", "content", "html"]
              .map((a) => `<option value="${a}" ${f.attr === a ? "selected" : ""}>${a}</option>`)
              .join("")}
          </select>
        </td>
        <td>
          <select class="input-control input-sm f-trans">
            <option value="trim" ${f.transforms === "trim" ? "selected" : ""}>Trim teks</option>
            <option value="currency" ${f.transforms === "currency" ? "selected" : ""}>Mata uang / Angka</option>
            <option value="integer" ${f.transforms === "integer" ? "selected" : ""}>Bilangan bulat</option>
            <option value="url" ${f.transforms === "url" ? "selected" : ""}>URL kanonik bersih</option>
            <option value="stock_status" ${f.transforms === "stock_status" ? "selected" : ""}>Status ketersediaan</option>
            <option value="rating" ${f.transforms === "rating" ? "selected" : ""}>Skor rating (0–5)</option>
            <option value="date_iso" ${f.transforms === "date_iso" ? "selected" : ""}>Tanggal ISO-8601</option>
            <option value="titlecase" ${f.transforms === "titlecase" ? "selected" : ""}>Title case</option>
            <option value="lowercase" ${f.transforms === "lowercase" ? "selected" : ""}>Huruf kecil</option>
          </select>
        </td>
        <td><input type="checkbox" class="f-req" ${f.required ? "checked" : ""}></td>
        <td><input type="checkbox" class="f-multi" ${f.multiple ? "checked" : ""}></td>
        <td><button type="button" class="btn-text btn-remove-field">Hapus</button></td>
      </tr>
    `;
  }

  function addFieldRow(field = {}) {
    const tbody = document.getElementById("fieldsEditorBody");
    tbody.insertAdjacentHTML("beforeend", createFieldRowHtml(field));
    const lastRow = tbody.lastElementChild;
    lastRow.querySelector(".btn-remove-field").addEventListener("click", () => {
      lastRow.remove();
    });
  }

  function populateSourceEditor(cfg, isNew = false) {
    document.getElementById("sourceEditorPanel").hidden = false;
    document.getElementById("previewResultBox").hidden = true;
    document.getElementById("inlineRobotsFeedback").hidden = true;
    document.getElementById("editorHeading").textContent = isNew
      ? "Buat sumber pengumpulan baru"
      : `Edit sumber: ${cfg.name || ""}`;

    document.getElementById("srcId").value = isNew ? "" : cfg.id || "";
    document.getElementById("srcName").value = cfg.name || "";
    document.getElementById("srcType").value = cfg.source_type || "auto";
    document.getElementById("srcUrl").value = cfg.target_url || "";
    document.getElementById("srcItemSelector").value = cfg.item_selector || "";
    document.getElementById("srcNextSelector").value = cfg.next_page_selector || "";
    document.getElementById("srcMaxPages").value = cfg.max_pages || 1;
    document.getElementById("srcRateLimit").value = cfg.rate_limit_ms || 800;

    const cc = cfg.cleaning_config || {};
    document.getElementById("cleanStripHtml").checked = cc.strip_html !== false;
    document.getElementById("cleanWhitespace").checked = cc.normalize_whitespace !== false;
    document.getElementById("cleanResolveUrl").checked = cc.resolve_urls !== false;
    document.getElementById("cleanDropEmpty").checked = cc.drop_empty_required !== false;
    document.getElementById("cleanDeduplicate").checked = cc.deduplicate !== false;
    document.getElementById("cleanDedupeKey").value = cc.dedupe_key || "";
    document.getElementById("cleanDedupeMode").value = cc.dedupe_mode || "upsert";

    const tbody = document.getElementById("fieldsEditorBody");
    tbody.innerHTML = "";
    const defaultAutoFields = [
      { name: "title", selector: "", attr: "text", transforms: ["trim"], required: true },
      { name: "summary", selector: "", attr: "text", transforms: ["trim"], required: false },
      { name: "url", selector: "", attr: "href", transforms: ["url"], required: false },
    ];
    const fields = cfg.fields && cfg.fields.length ? cfg.fields : defaultAutoFields;
    fields.forEach((f) => addFieldRow(f));
    document.getElementById("sourceEditorPanel").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function collectSourceFormPayload() {
    const fields = [];
    document.querySelectorAll("#fieldsEditorBody .field-schema-row").forEach((tr) => {
      const name = tr.querySelector(".f-name").value.trim();
      if (!name) return;
      fields.push({
        name,
        selector: tr.querySelector(".f-sel").value.trim(),
        attr: tr.querySelector(".f-attr").value,
        transforms: [tr.querySelector(".f-trans").value],
        required: tr.querySelector(".f-req").checked,
        multiple: tr.querySelector(".f-multi").checked,
      });
    });

    return {
      name: document.getElementById("srcName").value.trim(),
      source_type: document.getElementById("srcType").value,
      target_url: document.getElementById("srcUrl").value.trim(),
      item_selector: document.getElementById("srcItemSelector").value.trim(),
      next_page_selector: document.getElementById("srcNextSelector").value.trim(),
      max_pages: Number(document.getElementById("srcMaxPages").value || 1),
      rate_limit_ms: Number(document.getElementById("srcRateLimit").value || 800),
      fields,
      cleaning_config: {
        strip_html: document.getElementById("cleanStripHtml").checked,
        normalize_whitespace: document.getElementById("cleanWhitespace").checked,
        resolve_urls: document.getElementById("cleanResolveUrl").checked,
        drop_empty_required: document.getElementById("cleanDropEmpty").checked,
        deduplicate: document.getElementById("cleanDeduplicate").checked,
        dedupe_key: document.getElementById("cleanDedupeKey").value.trim(),
        dedupe_mode: document.getElementById("cleanDedupeMode").value,
      },
    };
  }

  // =========================================================================
  // SCHEDULES
  // =========================================================================
  async function refreshSchedules() {
    try {
      const [schRes, srcRes] = await Promise.all([api("/api/schedules"), api("/api/sources")]);
      state.schedules = schRes.schedules || [];
      state.sources = srcRes.sources || [];
      syncSourceDropdowns();

      const activeCount = state.schedules.filter((s) => s.enabled).length;
      document.getElementById("navCountSchedules").textContent = fmtNum(activeCount);

      const tbody = document.getElementById("schedulesTableBody");
      if (state.schedules.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="mono-muted">Belum ada jadwal terdaftar</td></tr>`;
        return;
      }

      tbody.innerHTML = state.schedules
        .map((sch) => {
          const rule =
            sch.schedule_type === "cron"
              ? `Cron ${sch.cron_expr}`
              : `Setiap ${sch.interval_minutes} menit`;
          const badge = sch.enabled
            ? `<span class="status-badge badge-ok"><span class="status-dot is-live"></span>Aktif</span>`
            : `<span class="status-badge badge-neutral">Dijeda</span>`;
          return `
            <tr>
              <td>
                <div><strong>${esc(sch.source_name)}</strong></div>
                <div class="mono-muted">${esc(sch.target_url)}</div>
              </td>
              <td><span class="mono-tag">${esc(rule)}</span></td>
              <td>${badge}</td>
              <td class="mono-muted">${fmtDate(sch.last_run_at)}</td>
              <td class="mono-muted">${sch.enabled ? fmtDate(sch.next_run_at) : "-"}</td>
              <td class="actions-col">
                <div class="row-actions">
                  <button type="button" class="btn btn-secondary btn-sm" data-toggle-sch="${sch.id}">${sch.enabled ? "Jeda" : "Aktifkan"}</button>
                  <button type="button" class="btn btn-secondary btn-sm" data-run-now="${sch.source_id}">Jalankan</button>
                  <button type="button" class="btn btn-danger btn-sm" data-del-sch="${sch.id}">Hapus</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("");

      tbody.querySelectorAll("[data-toggle-sch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sch = state.schedules.find((x) => x.id === Number(btn.dataset.toggleSch));
          if (!sch) return;
          try {
            await api("/api/schedules", {
              method: "POST",
              body: JSON.stringify({
                source_id: sch.source_id,
                enabled: !sch.enabled,
                schedule_type: sch.schedule_type,
                cron_expr: sch.cron_expr,
                interval_minutes: sch.interval_minutes,
              }),
            });
            refreshSchedules();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });

      tbody.querySelectorAll("[data-run-now]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const sid = Number(btn.dataset.runNow);
          btn.disabled = true;
          try {
            const res = await api(`/api/sources/${sid}/run`, { method: "POST", body: "{}" });
            showToast(`Eksekusi selesai: ${res.run.saved_count} baru, ${res.run.duplicate_count} duplikat dilewati`);
            refreshSchedules();
          } catch (err) {
            showToast(err.message, true);
          } finally {
            btn.disabled = false;
          }
        });
      });

      tbody.querySelectorAll("[data-del-sch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = Number(btn.dataset.delSch);
          try {
            await api(`/api/schedules/${id}`, { method: "DELETE" });
            showToast("Jadwal dihapus");
            refreshSchedules();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  // =========================================================================
  // DATABASE EXPLORER
  // =========================================================================
  async function refreshDbItems() {
    const sid = document.getElementById("dbSourceFilter").value;
    const search = document.getElementById("dbSearchInput").value.trim();
    const qs = new URLSearchParams({
      limit: String(state.dbLimit),
      offset: String(state.dbOffset),
    });
    if (sid) qs.set("source_id", sid);
    if (search) qs.set("search", search);

    try {
      const res = await api(`/api/items?${qs.toString()}`);
      state.dbItems = res.items || [];
      state.dbTotal = res.total || 0;

      document.getElementById("dbResultCounter").textContent = `${fmtNum(state.dbTotal)} baris ditemukan`;
      const pageNum = Math.floor(state.dbOffset / state.dbLimit) + 1;
      const totalPages = Math.max(1, Math.ceil(state.dbTotal / state.dbLimit));
      document.getElementById("dbPageInfo").textContent = `Halaman ${pageNum} dari ${totalPages}`;
      document.getElementById("btnDbPrev").disabled = state.dbOffset <= 0;
      document.getElementById("btnDbNext").disabled = state.dbOffset + state.dbLimit >= state.dbTotal;

      const tbody = document.getElementById("dbItemsTableBody");
      if (state.dbItems.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="mono-muted">Tidak ada data yang cocok dengan filter saat ini</td></tr>`;
        return;
      }

      tbody.innerHTML = state.dbItems
        .map((item) => {
          const entries = Object.entries(item.cleaned_data || {}).slice(0, 4);
          const previewPairs = entries
            .map(([k, v]) => {
              const strVal = Array.isArray(v) ? v.join(", ") : String(v ?? "");
              const shortVal = strVal.length > 64 ? strVal.slice(0, 64) + "…" : strVal;
              return `<span class="mono-muted">${esc(k)}:</span> ${esc(shortVal)}`;
            })
            .join(" · ");
          const changeCnt = (item.changes || []).length;
          const rowCls = state.selectedItemId === item.id ? "is-selected" : "";
          return `
            <tr class="${rowCls}" data-item-row="${item.id}">
              <td class="mono-muted">#${item.id}</td>
              <td>${esc(item.source_name)}</td>
              <td>${previewPairs}</td>
              <td class="num-col">${fmtNum(changeCnt)}</td>
              <td class="mono-muted">${fmtDate(item.collected_at)}</td>
              <td class="actions-col">
                <div class="row-actions">
                  <button type="button" class="btn btn-secondary btn-sm" data-inspect-item="${item.id}">Mentah vs bersih</button>
                  <button type="button" class="btn btn-danger btn-sm" data-del-item="${item.id}">Hapus</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("");

      tbody.querySelectorAll("[data-inspect-item]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = Number(btn.dataset.inspectItem);
          const it = state.dbItems.find((x) => x.id === id);
          if (!it) return;
          state.selectedItemId = id;
          tbody.querySelectorAll("tr[data-item-row]").forEach((r) => {
            r.classList.toggle("is-selected", Number(r.dataset.itemRow) === id);
          });
          openItemDiffInspector(it);
        });
      });

      tbody.querySelectorAll("[data-del-item]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = Number(btn.dataset.delItem);
          try {
            await api(`/api/items/${id}`, { method: "DELETE" });
            refreshDbItems();
          } catch (err) {
            showToast(err.message, true);
          }
        });
      });
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function openItemDiffInspector(item) {
    const panel = document.getElementById("itemDiffPanel");
    document.getElementById("diffPanelTitle").textContent = `Record #${item.id} — ${item.source_name}`;
    document.getElementById("diffPanelMeta").textContent = `Hash ${item.record_hash} · Disimpan ${fmtDate(item.collected_at)}`;
    document.getElementById("diffRawPre").textContent = JSON.stringify(item.raw_data, null, 2);
    document.getElementById("diffCleanedPre").textContent = JSON.stringify(item.cleaned_data, null, 2);

    const badges = document.getElementById("diffChangesBadges");
    if (item.changes && item.changes.length > 0) {
      badges.innerHTML = item.changes
        .map((c) => `<span class="change-pill">${esc(c.field)}: ${esc(JSON.stringify(c.before))} → ${esc(JSON.stringify(c.after))}</span>`)
        .join("");
    } else {
      badges.innerHTML = `<span class="mono-muted">Data mentah sudah bersih sejak awal ekstraksi</span>`;
    }

    panel.hidden = false;
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // =========================================================================
  // ROBOTS.TXT INSPECTOR
  // =========================================================================
  async function performRobotsCheck(url) {
    const res = await api("/api/robots/check", {
      method: "POST",
      body: JSON.stringify({ url }),
    });
    const card = document.getElementById("robotsReportCard");
    card.hidden = false;
    document.getElementById("robDecisionBadge").innerHTML = robotsBadgeHtml(res.status);
    document.getElementById("robMatchedRule").textContent = res.matched_rule || "-";
    document.getElementById("robCrawlDelay").textContent =
      res.crawl_delay !== null && res.crawl_delay !== undefined ? `${res.crawl_delay} detik` : "Tidak ditentukan";
    document.getElementById("robFileUrl").textContent = res.robots_url || "-";
    document.getElementById("robRawContent").textContent =
      res.raw_preview || "Tidak ada berkas robots.txt pada domain ini";
  }

  // =========================================================================
  // READER MODE (QUICK ARTICLE EXTRACTOR)
  // =========================================================================
  function renderReaderContent() {
    const art = state.readerArticle;
    if (!art) return;
    const area = document.getElementById("readerContentArea");
    const isMd = state.readerFormat === "markdown";
    area.value = isMd ? art.markdown : art.plain_text;
    area.classList.toggle("is-markdown", isMd);
    document.getElementById("tabReaderPlain").classList.toggle("is-tab-active", !isMd);
    document.getElementById("tabReaderMd").classList.toggle("is-tab-active", isMd);
  }

  async function runArticleExtract(url, saveToDb = false) {
    const btn = document.getElementById("btnExtractArticle");
    const errBox = document.getElementById("readerErrorBox");
    const resultPanel = document.getElementById("readerResultPanel");
    btn.disabled = true;
    btn.textContent = "Mengambil isi";
    errBox.hidden = true;

    try {
      const res = await api("/api/article/extract", {
        method: "POST",
        body: JSON.stringify({ url, save_to_db: saveToDb }),
      });

      if (!res.ok) {
        resultPanel.hidden = true;
        errBox.hidden = false;
        errBox.innerHTML = `<span class="status-badge badge-err">Ditolak</span> <span class="mono-muted">${esc(res.error)}</span>`;
        return;
      }

      const art = res.article;
      state.readerArticle = art;
      resultPanel.hidden = false;

      document.getElementById("readerTitle").textContent = art.title || url;
      const metaParts = [];
      if (art.author) metaParts.push(`Oleh ${art.author}`);
      if (art.published_at) metaParts.push(art.published_at);
      if (art.site_name) metaParts.push(art.site_name);
      metaParts.push(`${fmtNum(art.word_count)} kata (${art.reading_minutes} menit baca)`);
      document.getElementById("readerByline").textContent = metaParts.join(" · ");
      document.getElementById("readerRobotsBadge").innerHTML = robotsBadgeHtml(res.robots.status);

      renderReaderContent();

      if (saveToDb && res.saved) {
        showToast(`Artikel disimpan ke SQLite (${fmtNum(art.word_count)} kata)`);
        refreshOverview();
      }
    } catch (err) {
      errBox.hidden = false;
      errBox.textContent = err.message;
    } finally {
      btn.disabled = false;
      btn.textContent = "Ambil isi bersih";
    }
  }

  // =========================================================================
  // WIRE EVENTS & KEYBOARD SHORTCUTS
  // =========================================================================
  function bindEvents() {
    // Landing -> Console triggers
    document.getElementById("btnNavOpenConsole").addEventListener("click", () => openConsole("overview"));
    document.getElementById("btnHeroOpenConsole").addEventListener("click", () => openConsole("overview"));
    document.getElementById("btnFooterOpenConsole").addEventListener("click", () => openConsole("overview"));
    document.getElementById("btnBackToLanding").addEventListener("click", enterLanding);
    document.getElementById("btnSwitchLandingSmall").addEventListener("click", enterLanding);

    document.querySelectorAll("[data-jump-view]").forEach((btn) => {
      btn.addEventListener("click", () => openConsole(btn.dataset.jumpView));
    });

    // Hero Quick URL Extraction Form
    document.getElementById("heroQuickForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const url = document.getElementById("heroQuickUrl").value.trim();
      if (!url) return;
      openConsole("reader");
      document.getElementById("readerInputUrl").value = url;
      runArticleExtract(url, false);
    });

    // Hero Rising Pipeline Workbench Tabs
    document.querySelectorAll("[data-hero-tab]").forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.heroTab;
        document.querySelectorAll("[data-hero-tab]").forEach((t) => {
          t.classList.toggle("is-active", t === tab);
        });
        ["clean", "raw", "db"].forEach((key) => {
          const pane = document.getElementById(`heroPane-${key}`);
          if (pane) pane.classList.toggle("is-visible", key === target);
        });
      });
    });

    // Console Sidebar Navigation
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    document.getElementById("btnRefreshOverview").addEventListener("click", refreshOverview);
    document.getElementById("btnQuickNewSource").addEventListener("click", async () => {
      switchView("sources");
      await refreshSources();
      populateSourceEditor({}, true);
    });

    document.getElementById("btnCloseRunLog").addEventListener("click", () => {
      document.getElementById("runLogDrawer").hidden = true;
    });

    document.getElementById("btnOpenSourceEditor").addEventListener("click", () => {
      populateSourceEditor({}, true);
    });

    document.getElementById("btnCancelEditor").addEventListener("click", () => {
      document.getElementById("sourceEditorPanel").hidden = true;
    });

    document.getElementById("btnApplyPreset").addEventListener("click", () => {
      const pid = document.getElementById("presetSelect").value;
      const preset = state.presets.find((p) => p.id === pid);
      if (!preset) {
        showToast("Pilih salah satu template terlebih dahulu", true);
        return;
      }
      populateSourceEditor(preset.config, true);
    });

    document.getElementById("btnAddFieldRow").addEventListener("click", () => addFieldRow());

    document.getElementById("btnCheckUrlInline").addEventListener("click", async () => {
      const url = document.getElementById("srcUrl").value.trim();
      if (!url) {
        showToast("Masukkan URL terlebih dahulu", true);
        return;
      }
      const box = document.getElementById("inlineRobotsFeedback");
      box.hidden = false;
      box.textContent = "Memeriksa kebijakan robots.txt";
      try {
        const info = await api("/api/robots/check", {
          method: "POST",
          body: JSON.stringify({ url }),
        });
        box.innerHTML = `${robotsBadgeHtml(info.status)} <span class="mono-muted">${esc(info.matched_rule)}</span>`;
      } catch (err) {
        box.textContent = err.message;
      }
    });

    document.getElementById("btnPreviewScrape").addEventListener("click", async () => {
      const payload = collectSourceFormPayload();
      if (!payload.target_url) {
        showToast("URL target wajib diisi sebelum uji ekstraksi", true);
        return;
      }
      const btn = document.getElementById("btnPreviewScrape");
      btn.disabled = true;
      btn.textContent = "Menguji halaman";
      try {
        const res = await api("/api/scrape/preview", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        const box = document.getElementById("previewResultBox");
        const sampleList = document.getElementById("previewSampleList");
        box.hidden = false;

        if (!res.ok) {
          document.getElementById("previewSummaryTitle").textContent = "Pengambilan data diblokir atau gagal";
          document.getElementById("previewStatsMeta").textContent = res.error || "";
          sampleList.innerHTML = `<div class="diff-card"><span class="status-badge badge-err">${esc(res.error)}</span></div>`;
          return;
        }

        const st = res.stats;
        document.getElementById("previewSummaryTitle").textContent = "Pratinjau ekstraksi dan pembersihan (1 halaman)";
        document.getElementById("previewStatsMeta").textContent = `Mentah ${st.raw_count} · Bersih ${st.cleaned_count} · Dibuang ${st.dropped_count} · Field bersih ${st.transformed_fields_count}`;

        const noticeHtml = res.notice
          ? `<div class="inline-feedback" style="margin-bottom: 12px;"><span class="status-badge badge-warn">Catatan</span> <span class="mono-muted">${esc(res.notice)}</span></div>`
          : "";

        sampleList.innerHTML =
          noticeHtml +
          (res.sample_items || [])
            .slice(0, 4)
            .map(
              (it, i) => `
            <div class="diff-card">
              <div class="mono-muted">Sampel #${i + 1} · Hash ${esc(it.record_hash)}</div>
              <div class="diff-columns">
                <div>
                  <div class="diff-col-label">Mentah</div>
                  <pre class="code-block">${esc(JSON.stringify(it.raw_data, null, 2))}</pre>
                </div>
                <div>
                  <div class="diff-col-label">Bersih</div>
                  <pre class="code-block">${esc(JSON.stringify(it.cleaned_data, null, 2))}</pre>
                </div>
              </div>
            </div>
          `
            )
            .join("");
      } catch (err) {
        showToast(err.message, true);
      } finally {
        btn.disabled = false;
        btn.textContent = "Uji ekstraksi halaman";
      }
    });

    document.getElementById("sourceForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const id = document.getElementById("srcId").value;
      const payload = collectSourceFormPayload();
      try {
        if (id) {
          await api(`/api/sources/${id}`, { method: "PUT", body: JSON.stringify(payload) });
          showToast("Konfigurasi sumber diperbarui");
        } else {
          await api("/api/sources", { method: "POST", body: JSON.stringify(payload) });
          showToast("Sumber baru disimpan");
        }
        document.getElementById("sourceEditorPanel").hidden = true;
        refreshSources();
        refreshOverview();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Schedules
    const schPreset = document.getElementById("schPreset");
    const schType = document.getElementById("schType");
    function updateSchModeVisibility() {
      const isCron = schType.value === "cron";
      document.getElementById("schCronWrap").hidden = !isCron;
      document.getElementById("schIntervalWrap").hidden = isCron;
    }
    schType.addEventListener("change", updateSchModeVisibility);
    schPreset.addEventListener("change", () => {
      const val = schPreset.value;
      if (val === "custom") return;
      const [mode, expr] = val.split(":", 2);
      schType.value = mode;
      if (mode === "interval") {
        document.getElementById("schInterval").value = expr;
      } else {
        document.getElementById("schCron").value = expr;
      }
      updateSchModeVisibility();
    });

    document.getElementById("scheduleForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const source_id = Number(document.getElementById("schSourceSelect").value);
      const schedule_type = schType.value;
      const interval_minutes = Number(document.getElementById("schInterval").value || 30);
      const cron_expr = document.getElementById("schCron").value.trim();
      const enabled = document.getElementById("schEnabled").checked;
      try {
        await api("/api/schedules", {
          method: "POST",
          body: JSON.stringify({
            source_id,
            schedule_type,
            interval_minutes,
            cron_expr,
            enabled,
          }),
        });
        showToast("Jadwal pengumpulan disimpan");
        refreshSchedules();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    // Database Explorer
    document.getElementById("btnDbFilter").addEventListener("click", () => {
      state.dbOffset = 0;
      refreshDbItems();
    });
    document.getElementById("dbSourceFilter").addEventListener("change", () => {
      state.dbOffset = 0;
      refreshDbItems();
    });
    document.getElementById("dbSearchInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        state.dbOffset = 0;
        refreshDbItems();
      }
    });
    document.getElementById("btnDbPrev").addEventListener("click", () => {
      state.dbOffset = Math.max(0, state.dbOffset - state.dbLimit);
      refreshDbItems();
    });
    document.getElementById("btnDbNext").addEventListener("click", () => {
      state.dbOffset += state.dbLimit;
      refreshDbItems();
    });
    document.getElementById("btnCloseDiffPanel").addEventListener("click", () => {
      document.getElementById("itemDiffPanel").hidden = true;
    });

    document.querySelectorAll("[data-export]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const fmt = btn.dataset.export;
        const sid = document.getElementById("dbSourceFilter").value;
        const search = document.getElementById("dbSearchInput").value.trim();
        if (!apiBaseUrl && window.location.hostname.endsWith(".surge.sh")) {
          const qsItems = new URLSearchParams({ limit: "200", offset: "0" });
          if (sid) qsItems.set("source_id", sid);
          if (search) qsItems.set("search", search);
          const res = await api(`/api/items?${qsItems.toString()}`);
          const rows = (res.items || []).map((it) => ({
            id: it.id,
            source: it.source_name,
            collected_at: it.collected_at,
            item_url: it.item_url,
            ...(it.cleaned_data || {}),
          }));
          let textOut = "";
          let mime = "text/plain; charset=utf-8";
          if (fmt === "json") {
            textOut = JSON.stringify(rows, null, 2);
            mime = "application/json; charset=utf-8";
          } else if (fmt === "jsonl") {
            textOut = rows.map((r) => JSON.stringify(r)).join("\n") + "\n";
            mime = "application/x-ndjson; charset=utf-8";
          } else {
            const cols = ["id", "source", "collected_at", "item_url"];
            rows.forEach((r) => Object.keys(r).forEach((k) => { if (!cols.includes(k)) cols.push(k); }));
            const escCsv = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
            textOut = [cols.join(","), ...rows.map((r) => cols.map((c) => escCsv(r[c])).join(","))].join("\n");
            mime = "text/csv; charset=utf-8";
          }
          const blob = new Blob([textOut], { type: mime });
          const a = document.createElement("a");
          a.href = URL.createObjectURL(blob);
          a.download = `dataset.${fmt}`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          return;
        }
        const qs = new URLSearchParams({ format: fmt });
        if (sid) qs.set("source_id", sid);
        if (search) qs.set("search", search);
        window.location.href = buildApiUrl(`/api/export?${qs.toString()}`);
      });
    });

    const btnSetApi = document.getElementById("btnSetApiBase");
    if (btnSetApi) {
      if (window.location.hostname.endsWith(".surge.sh") || apiBaseUrl) {
        btnSetApi.hidden = false;
      }
      btnSetApi.addEventListener("click", () => {
        const nextUrl = window.prompt("Masukkan URL dasar server backend API (contoh: https://nama-kolektor.hf.space)", apiBaseUrl || "https://");
        if (nextUrl === null) return;
        apiBaseUrl = nextUrl.trim().replace(/\/+$/, "");
        try {
          localStorage.setItem("kolektor_api_base", apiBaseUrl);
        } catch {}
        showToast(apiBaseUrl ? `Terhubung ke ${apiBaseUrl}` : "Menggunakan server lokal");
        refreshOverview();
      });
    }

    // Robots Form
    document.getElementById("robotsCheckForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const url = document.getElementById("robotsInputUrl").value.trim();
      if (!url) return;
      try {
        await performRobotsCheck(url);
      } catch (err) {
        showToast(err.message, true);
      }
    });

    document.querySelectorAll("[data-test-url]").forEach((chip) => {
      chip.addEventListener("click", async () => {
        let u = chip.dataset.testUrl;
        if (u.startsWith("/")) {
          u = `${window.location.origin}${u}`;
        }
        document.getElementById("robotsInputUrl").value = u;
        try {
          await performRobotsCheck(u);
        } catch (err) {
          showToast(err.message, true);
        }
      });
    });

    // Reader Mode Events
    document.getElementById("articleExtractForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const u = document.getElementById("readerInputUrl").value.trim();
      if (u) runArticleExtract(u, false);
    });

    document.querySelectorAll("[data-reader-sample]").forEach((chip) => {
      chip.addEventListener("click", () => {
        let u = chip.dataset.readerSample;
        if (u.startsWith("/")) {
          u = `${window.location.origin}${u}`;
        }
        document.getElementById("readerInputUrl").value = u;
        runArticleExtract(u, false);
      });
    });

    document.querySelectorAll("[data-reader-fmt]").forEach((tab) => {
      tab.addEventListener("click", () => {
        state.readerFormat = tab.dataset.readerFmt;
        renderReaderContent();
      });
    });

    document.getElementById("btnCopyArticle").addEventListener("click", async () => {
      const area = document.getElementById("readerContentArea");
      const btn = document.getElementById("btnCopyArticle");
      if (!area.value) return;
      try {
        await navigator.clipboard.writeText(area.value);
      } catch {
        area.select();
        document.execCommand("copy");
      }
      const prev = btn.textContent;
      btn.textContent = "Tersalin";
      showToast("Isi artikel disalin ke clipboard");
      setTimeout(() => {
        btn.textContent = prev;
      }, 1800);
    });

    function downloadReaderFile(ext, content, mime) {
      if (!content || !state.readerArticle) return;
      const slug =
        (state.readerArticle.title || "artikel")
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-|-$/g, "")
          .slice(0, 48) || "artikel";
      const blob = new Blob([content], { type: mime });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${slug}.${ext}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    }

    document.getElementById("btnDownloadTxt").addEventListener("click", () => {
      if (state.readerArticle) {
        downloadReaderFile("txt", state.readerArticle.plain_text, "text/plain; charset=utf-8");
      }
    });

    document.getElementById("btnDownloadMd").addEventListener("click", () => {
      if (state.readerArticle) {
        downloadReaderFile("md", state.readerArticle.markdown, "text/markdown; charset=utf-8");
      }
    });

    document.getElementById("btnSaveArticleDb").addEventListener("click", () => {
      const u =
        (state.readerArticle && state.readerArticle.url) ||
        document.getElementById("readerInputUrl").value.trim();
      if (u) runArticleExtract(u, true);
    });

    // Global Keyboard Shortcuts ('/' to search in Database view, 'Esc' to close panels)
    document.addEventListener("keydown", (e) => {
      const tag = (document.activeElement && document.activeElement.tagName) || "";
      const isTyping = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

      if (e.key === "/" && !isTyping && state.mode === "console" && state.activeView === "database") {
        e.preventDefault();
        document.getElementById("dbSearchInput").focus();
      } else if (e.key === "Escape") {
        document.getElementById("runLogDrawer").hidden = true;
        document.getElementById("sourceEditorPanel").hidden = true;
        document.getElementById("itemDiffPanel").hidden = true;
      }
    });
  }

  // Initialize
  bindEvents();
  initHeroMediaAndScroll();
  syncInitialRouteFromHash();

  setInterval(() => {
    if (state.mode === "landing" || state.activeView === "overview") refreshOverview();
    if (state.mode === "console" && state.activeView === "schedules") refreshSchedules();
  }, 12000);
})();
