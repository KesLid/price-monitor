/* ==========================================================================
   Monitor Cen E-commerce v1.1 — FastAPI Live Dashboard Client (app/static/app.js)
   ========================================================================== */
(function () {
  "use strict";

  const THEME_KEY = "price_monitor_theme";

  let products = [];
  let notifications = [];
  let stats = null;
  let overview = null;
  let selectedProductId = null;
  let selectedDetail = null;
  let selectedAnalytics = null;
  let editingTargetId = null;
  let activeFilter = "all";
  let activeRange = "30";
  let chartInstance = null;

  /* ---------- Utilities ---------- */
  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function isSafeExternalUrl(url) {
    return typeof url === "string" && /^https?:\/\//i.test(url.trim());
  }

  function scoreTierClass(score) {
    if (score >= 75) return "score-high";
    if (score >= 50) return "score-mid";
    return "score-low";
  }

  function formatPLN(value, currency) {
    if (value == null || Number.isNaN(Number(value))) return "—";
    const suffix = !currency || currency === "PLN" ? " zł" : " " + currency;
    const formatted = Number(value).toLocaleString("pl-PL", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    return formatted + suffix;
  }

  function formatDateTime(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toLocaleString("pl-PL", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatShortDate(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleDateString("pl-PL", { day: "2-digit", month: "2-digit" });
  }

  function formatShortDateTime(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleString("pl-PL", {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  async function apiRequest(path, options) {
    const resp = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, options || {}));
    if (resp.status === 204) return null;
    const data = await resp.json().catch(function () { return null; });
    if (!resp.ok) {
      let msg = "Błąd komunikacji z API (" + resp.status + ")";
      if (data && data.detail) {
        if (typeof data.detail === "string") msg = data.detail;
        else if (Array.isArray(data.detail) && data.detail[0] && data.detail[0].msg) {
          msg = data.detail[0].msg;
        }
      }
      throw new Error(msg);
    }
    return data;
  }

  /* ---------- Theme ---------- */
  function applyTheme(theme) {
    if (theme === "dark") document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    const icon = document.getElementById("themeIcon");
    if (icon) {
      icon.innerHTML =
        theme === "dark"
          ? '<circle cx="12" cy="12" r="4"></circle><path d="M12 2v2"></path><path d="M12 20v2"></path><path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path><path d="M2 12h2"></path><path d="M20 12h2"></path><path d="m6.34 17.66-1.41 1.41"></path><path d="m19.07 4.93-1.41 1.41"></path>'
          : '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>';
    }
  }

  function initTheme() {
    let saved = "light";
    try {
      saved = window.localStorage.getItem(THEME_KEY) || "light";
    } catch (_err) {
      saved = "light";
    }
    applyTheme(saved);
  }

  function toggleTheme() {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    try {
      window.localStorage.setItem(THEME_KEY, next);
    } catch (_err) {
      // ignore
    }
    renderChart();
  }

  /* ---------- Toasts ---------- */
  function showToast(title, description, variant) {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = "toast" + (variant ? " toast-" + variant : "");
    toast.innerHTML =
      '<div class="toast-body">' +
      '<div class="toast-title">' + escapeHtml(title) + "</div>" +
      (description ? '<div class="toast-desc">' + escapeHtml(description) + "</div>" : "") +
      "</div>";
    container.appendChild(toast);
    window.setTimeout(function () {
      toast.style.opacity = "0";
      toast.style.transform = "translateX(14px)";
      toast.style.transition = "all 0.2s ease";
      window.setTimeout(function () {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 220);
    }, 4200);
  }

  /* ---------- Data Fetching ---------- */
  async function refreshAll() {
    try {
      const results = await Promise.all([
        apiRequest("/api/stats"),
        apiRequest("/api/products"),
        apiRequest("/api/notifications?limit=50"),
        apiRequest("/api/analytics/overview"),
      ]);
      stats = results[0];
      products = results[1] || [];
      notifications = results[2] || [];
      overview = results[3] || null;

      if (products.length > 0) {
        const exists = products.some(function (p) { return p.id === selectedProductId; });
        if (!exists) selectedProductId = products[0].id;
      } else {
        selectedProductId = null;
        selectedDetail = null;
        selectedAnalytics = null;
      }

      renderKPIs();
      populateDropdownFilters();
      renderStoreComparison();
      renderProductsTable();
      renderNotifications();

      if (selectedProductId !== null) {
        await loadProductDetail(selectedProductId);
      } else {
        renderChart();
      }
    } catch (err) {
      showToast("Błąd ładowania danych", err.message, "error");
    }
  }

  async function loadProductDetail(productId) {
    try {
      const pair = await Promise.all([
        apiRequest("/api/products/" + productId),
        apiRequest("/api/products/" + productId + "/analytics"),
      ]);
      selectedDetail = pair[0];
      selectedAnalytics = pair[1];
      renderChart();
    } catch (err) {
      showToast("Błąd pobierania historii", err.message, "error");
    }
  }

  /* ---------- Rendering ---------- */
  function isBelowTarget(p) {
    if (typeof p.is_below_target === "boolean") return p.is_below_target;
    return p.current_price != null && Number(p.current_price) <= Number(p.target_price);
  }

  function renderKPIs() {
    if (!stats) return;
    const paused = Math.max(0, Number(stats.total_products) - Number(stats.active_products));
    document.getElementById("kpiTotalProducts").textContent = String(stats.total_products);
    document.getElementById("kpiActiveBreakdown").textContent =
      stats.active_products + " aktywnych • " + paused + " wstrzymanych";
    document.getElementById("kpiBelowTarget").textContent = String(stats.below_target_count);
    document.getElementById("kpiBelowTargetSub").textContent =
      stats.below_target_count === 1 ? "1 produkt gotowy do zakupu" : stats.below_target_count + " produktów gotowych do zakupu";
    document.getElementById("kpiSavings").textContent = formatPLN(stats.potential_savings, "PLN");
    document.getElementById("kpiNotifications").textContent = String(stats.total_notifications);
    document.getElementById("kpiNotificationsSub").textContent =
      "Łącznie " + stats.total_checks + " odczytów cen w bazie";
    document.getElementById("schedulerTotalChecks").textContent = String(stats.total_checks);
  }

  function populateDropdownFilters() {
    const storeSelect = document.getElementById("storeFilter");
    const catSelect = document.getElementById("categoryFilter");
    if (storeSelect) {
      const current = storeSelect.value;
      const stores = Array.from(
        new Set(products.map(function (p) { return p.store_name; }).filter(Boolean))
      ).sort(function (a, b) { return a.localeCompare(b, "pl"); });
      storeSelect.innerHTML = '<option value="">Wszystkie sklepy</option>';
      stores.forEach(function (store) {
        const opt = document.createElement("option");
        opt.value = store;
        opt.textContent = store;
        storeSelect.appendChild(opt);
      });
      if (stores.indexOf(current) !== -1) storeSelect.value = current;
    }

    if (catSelect) {
      const curCat = catSelect.value;
      const cats = Array.from(
        new Set(products.map(function (p) { return p.category || "Elektronika"; }).filter(Boolean))
      ).sort(function (a, b) { return a.localeCompare(b, "pl"); });
      catSelect.innerHTML = '<option value="">Wszystkie kategorie</option>';
      cats.forEach(function (cat) {
        const opt = document.createElement("option");
        opt.value = cat;
        opt.textContent = cat;
        catSelect.appendChild(opt);
      });
      if (cats.indexOf(curCat) !== -1) catSelect.value = curCat;
    }
  }

  function renderStoreComparison() {
    const listEl = document.getElementById("storeCompareList");
    const emptyEl = document.getElementById("storeCompareEmpty");
    const avgBadge = document.getElementById("avgDealScoreBadge");
    if (!listEl) return;

    const stores = overview && Array.isArray(overview.stores) ? overview.stores : [];
    if (stores.length === 0) {
      listEl.innerHTML = "";
      emptyEl.style.display = "block";
      avgBadge.textContent = "Śr. —";
      return;
    }
    emptyEl.style.display = "none";

    const overall = Number(overview.avg_deal_score || 0);
    avgBadge.className = "deal-score-pill " + scoreTierClass(overall) + " tabular-nums";
    avgBadge.textContent = "Śr. " + overall + "/100";

    listEl.innerHTML = stores
      .map(function (s) {
        const score = Number(s.avg_deal_score || 0);
        return (
          '<div class="store-compare-item" data-store-filter="' + escapeHtml(s.store_name) + '">' +
          '<div class="store-compare-top">' +
          '<span class="store-compare-name">' + escapeHtml(s.store_name) + "</span>" +
          '<span class="deal-score-pill ' + scoreTierClass(score) + ' tabular-nums">' + score + "/100</span>" +
          "</div>" +
          '<div class="score-bar-track"><div class="score-bar-fill" style="width:' + Math.min(100, Math.round(score)) + '%;"></div></div>' +
          '<div class="store-compare-meta tabular-nums">' +
          "<span>" + s.product_count + " prod. &bull; " + s.below_target_count + " okazji</span>" +
          "<span>Oszczędność: " + escapeHtml(formatPLN(s.potential_savings, "PLN")) + "</span>" +
          "</div></div>"
        );
      })
      .join("");
  }

  function getFilteredProducts() {
    const query = (document.getElementById("searchInput").value || "").trim().toLowerCase();
    const store = document.getElementById("storeFilter").value;
    const category = document.getElementById("categoryFilter").value;
    const sortBy = document.getElementById("sortSelect").value;

    let list = products.filter(function (p) {
      if (query) {
        const hay = (p.name + " " + p.store_name + " " + (p.category || "") + " " + p.url).toLowerCase();
        if (hay.indexOf(query) === -1) return false;
      }
      if (store && p.store_name !== store) return false;
      if (category && (p.category || "Elektronika") !== category) return false;
      if (activeFilter === "below" && !(p.is_active && isBelowTarget(p))) return false;
      if (activeFilter === "active" && !p.is_active) return false;
      if (activeFilter === "paused" && p.is_active) return false;
      return true;
    });

    if (sortBy === "deal") {
      list = list.slice().sort(function (a, b) {
        const ac = a.current_price != null ? Number(a.current_price) : Number.MAX_SAFE_INTEGER;
        const bc = b.current_price != null ? Number(b.current_price) : Number.MAX_SAFE_INTEGER;
        return (ac - Number(a.target_price)) / Number(a.target_price) - (bc - Number(b.target_price)) / Number(b.target_price);
      });
    } else if (sortBy === "price_asc") {
      list = list.slice().sort(function (a, b) { return Number(a.current_price || 0) - Number(b.current_price || 0); });
    } else if (sortBy === "price_desc") {
      list = list.slice().sort(function (a, b) { return Number(b.current_price || 0) - Number(a.current_price || 0); });
    }
    return list;
  }

  function getStatusBadgeHtml(p) {
    if (!p.is_active) {
      return '<span class="badge badge-paused"><span class="badge-dot"></span> Wstrzymany</span>';
    }
    if (isBelowTarget(p)) {
      return '<span class="badge badge-deal"><span class="badge-dot"></span> Poniżej progu!</span>';
    }
    return '<span class="badge badge-active"><span class="badge-dot"></span> Monitorowany</span>';
  }

  function renderProductsTable() {
    const tbody = document.getElementById("productsTableBody");
    const emptyState = document.getElementById("productsEmptyState");
    const countBadge = document.getElementById("productsCountBadge");

    const filtered = getFilteredProducts();
    countBadge.textContent = String(filtered.length);

    if (filtered.length === 0) {
      tbody.innerHTML = "";
      emptyState.style.display = "block";
      return;
    }
    emptyState.style.display = "none";

    tbody.innerHTML = filtered
      .map(function (p) {
        const below = isBelowTarget(p);
        let deltaText = "Oczekuje na pierwszy odczyt";
        if (p.current_price != null) {
          const diff = Math.round((Number(p.current_price) - Number(p.target_price)) * 100) / 100;
          const pct = Number(p.target_price) > 0 ? ((diff / Number(p.target_price)) * 100).toFixed(1) : "0.0";
          deltaText = below
            ? (diff === 0 ? "Dokładnie na progu" : formatPLN(diff, p.currency) + " (" + pct + "%)")
            : "+" + formatPLN(diff, p.currency) + " do progu";
        }

        const safeUrlHtml = isSafeExternalUrl(p.url)
          ? '<a class="product-link" href="' + escapeHtml(p.url) + '" target="_blank" rel="noopener noreferrer" data-stop-select="1">Oferta &#8599;</a>'
          : '<span class="product-link mono">' + escapeHtml(p.url) + "</span>";

        let targetCellHtml;
        if (editingTargetId === p.id) {
          targetCellHtml =
            '<form class="inline-edit-form" data-inline-target-form="' + p.id + '" data-stop-select="1">' +
            '<input type="number" step="0.01" min="0.01" class="inline-edit-input tabular-nums" value="' + Number(p.target_price).toFixed(2) + '" aria-label="Nowy próg alertu" required />' +
            '<button type="submit" class="btn btn-emerald btn-icon-sm" title="Zapisz">&#10003;</button>' +
            '<button type="button" class="btn btn-ghost btn-icon-sm" data-action="cancel-edit" title="Anuluj">&#10005;</button>' +
            "</form>";
        } else {
          targetCellHtml =
            '<div class="target-display tabular-nums">' +
            "<span>" + escapeHtml(formatPLN(p.target_price, p.currency)) + "</span>" +
            '<button type="button" class="target-edit-btn" data-action="edit-target" data-id="' + p.id + '" data-stop-select="1" title="Edytuj próg alertu">' +
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"></path></svg>' +
            "</button></div>";
        }

        return (
          '<tr data-product-id="' + p.id + '" class="' + (p.id === selectedProductId ? "selected" : "") + '">' +
          '<td><div class="product-cell-main">' +
          '<span class="product-name">' + escapeHtml(p.name) + "</span>" +
          '<div class="product-meta">' +
          '<span class="category-badge">' + escapeHtml(p.category || "Elektronika") + "</span>" +
          '<span class="store-badge">' + escapeHtml(p.store_name) + "</span>" +
          safeUrlHtml + "</div></div></td>" +
          '<td><div class="price-cell tabular-nums">' +
          '<span class="price-current">' + escapeHtml(formatPLN(p.current_price, p.currency)) + "</span>" +
          '<span class="price-delta ' + (below ? "deal" : "above") + '">' + escapeHtml(deltaText) + "</span>" +
          "</div></td>" +
          '<td class="target-cell">' + targetCellHtml + "</td>" +
          "<td>" + getStatusBadgeHtml(p) + "</td>" +
          '<td><div class="row-actions" data-stop-select="1">' +
          '<button type="button" class="btn btn-secondary btn-sm" data-action="check" data-id="' + p.id + '">Sprawdź teraz</button>' +
          '<button type="button" class="btn btn-ghost btn-icon-sm" data-action="toggle" data-id="' + p.id + '" title="' + (p.is_active ? "Wstrzymaj" : "Wznów") + '">' +
          (p.is_active
            ? '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>'
            : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>') +
          "</button>" +
          '<button type="button" class="btn btn-danger-ghost btn-icon-sm" data-action="delete" data-id="' + p.id + '" title="Usuń">' +
          '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"></path><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"></path><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"></path></svg>' +
          "</button></div></td></tr>"
        );
      })
      .join("");

    if (editingTargetId !== null) {
      const input = tbody.querySelector(".inline-edit-input");
      if (input) {
        input.focus();
        input.select();
      }
    }
  }

  function getCssVar(name) {
    return window.getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  }

  function sliceHistoryByRange(history) {
    if (activeRange === "all") return history;
    const days = Number(activeRange);
    if (!Number.isFinite(days) || days <= 0 || history.length <= days) return history;
    return history.slice(-days);
  }

  function renderFallbackCanvas(canvas, labels, values, targetPrice) {
    const parent = canvas.parentElement;
    const width = Math.max(280, parent.clientWidth - 24);
    const height = Math.max(220, parent.clientHeight - 20);
    const dpr = window.devicePixelRatio || 1;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";

    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!values.length) return;

    const pad = { top: 20, right: 20, bottom: 34, left: 66 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    const allVals = values.concat([targetPrice]);
    let minVal = Math.min.apply(null, allVals);
    let maxVal = Math.max.apply(null, allVals);
    const span = maxVal - minVal || Math.max(10, maxVal * 0.1);
    minVal = Math.max(0, minVal - span * 0.14);
    maxVal = maxVal + span * 0.14;

    const xFor = function (idx) {
      return values.length <= 1 ? pad.left + plotW / 2 : pad.left + (idx / (values.length - 1)) * plotW;
    };
    const yFor = function (val) {
      return pad.top + ((maxVal - val) / (maxVal - minVal)) * plotH;
    };

    ctx.font = "11px Inter, sans-serif";
    ctx.fillStyle = getCssVar("--chart-tick") || "#64748b";
    ctx.strokeStyle = getCssVar("--chart-grid") || "rgba(148,163,184,0.22)";
    for (let i = 0; i <= 4; i++) {
      const val = minVal + ((maxVal - minVal) * i) / 4;
      const y = yFor(val);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(Math.round(val).toLocaleString("pl-PL") + " zł", pad.left - 8, y);
    }

    const ty = yFor(targetPrice);
    ctx.save();
    ctx.strokeStyle = getCssVar("--chart-target") || "#059669";
    ctx.lineWidth = 2;
    ctx.setLineDash([7, 5]);
    ctx.beginPath();
    ctx.moveTo(pad.left, ty);
    ctx.lineTo(width - pad.right, ty);
    ctx.stroke();
    ctx.restore();

    ctx.strokeStyle = getCssVar("--chart-line") || "#4f46e5";
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    values.forEach(function (v, idx) {
      if (idx === 0) ctx.moveTo(xFor(idx), yFor(v));
      else ctx.lineTo(xFor(idx), yFor(v));
    });
    ctx.stroke();
  }

  function renderAnalyticsBar(analytics) {
    const scorePill = document.getElementById("analyticsScorePill");
    const recLabel = document.getElementById("analyticsRecLabel");
    const trendPill = document.getElementById("analyticsTrendPill");
    const changeText = document.getElementById("analyticsChangeText");

    if (!analytics) {
      scorePill.className = "deal-score-pill score-mid tabular-nums";
      scorePill.textContent = "Deal Score: —";
      recLabel.textContent = "—";
      trendPill.className = "trend-pill trend-stable";
      trendPill.textContent = "Trend: —";
      changeText.textContent = "—";
      return;
    }

    scorePill.className = "deal-score-pill " + scoreTierClass(analytics.deal_score) + " tabular-nums";
    scorePill.textContent = "Deal Score: " + analytics.deal_score + "/100";
    recLabel.textContent = analytics.recommendation_label || "—";

    if (analytics.trend === "falling") {
      trendPill.className = "trend-pill trend-falling";
      trendPill.textContent = "Trend: Spada ↓";
    } else if (analytics.trend === "rising") {
      trendPill.className = "trend-pill trend-rising";
      trendPill.textContent = "Trend: Rośnie ↑";
    } else {
      trendPill.className = "trend-pill trend-stable";
      trendPill.textContent = "Trend: Stabilny →";
    }

    if (analytics.price_change_pct != null) {
      const sign = Number(analytics.price_change_pct) > 0 ? "+" : "";
      changeText.textContent =
        "Zmiana w historii: " + sign + Number(analytics.price_change_pct).toFixed(1).replace(".", ",") + "%";
    } else {
      changeText.textContent = "Brak danych trendu";
    }
  }

  function renderChart() {
    const product = selectedDetail;
    const analytics = selectedAnalytics;
    const nameEl = document.getElementById("chartProductName");
    const storeEl = document.getElementById("chartProductStore");
    const catEl = document.getElementById("chartProductCategory");
    const statusEl = document.getElementById("chartProductStatus");
    const metaEl = document.getElementById("chartProductMeta");
    const exportBtn = document.getElementById("exportCsvBtn");
    const canvas = document.getElementById("priceChart");

    if (!product) {
      nameEl.textContent = "Brak wybranego produktu";
      storeEl.style.display = "none";
      catEl.style.display = "none";
      statusEl.innerHTML = "";
      metaEl.textContent = "Dodaj produkt lub kliknij wiersz na liście.";
      exportBtn.disabled = true;
      renderAnalyticsBar(null);
      ["metricCurrent", "metricTarget", "metricMin", "metricMax", "metricAvg", "metricMedian"].forEach(function (id) {
        document.getElementById(id).textContent = "—";
      });
      if (chartInstance) {
        chartInstance.destroy();
        chartInstance = null;
      }
      return;
    }

    const fullHistory = (product.price_history || []).slice().sort(function (a, b) {
      return new Date(a.checked_at) - new Date(b.checked_at);
    });
    const visibleHistory = sliceHistoryByRange(fullHistory);
    const prices = visibleHistory.map(function (h) { return Number(h.price); });

    exportBtn.disabled = fullHistory.length === 0;
    nameEl.textContent = product.name;
    storeEl.textContent = product.store_name;
    storeEl.style.display = "inline-flex";
    catEl.textContent = product.category || "Elektronika";
    catEl.style.display = "inline-flex";
    statusEl.innerHTML = getStatusBadgeHtml(product);
    metaEl.textContent =
      "Ostatnie sprawdzenie: " + formatDateTime(product.last_checked_at) +
      " • Widocznych punktów: " + visibleHistory.length + " z " + fullHistory.length;

    renderAnalyticsBar(analytics);

    document.getElementById("metricCurrent").textContent = formatPLN(product.current_price, product.currency);
    document.getElementById("metricTarget").textContent = formatPLN(product.target_price, product.currency);
    document.getElementById("metricMin").textContent = formatPLN(analytics ? analytics.min_price : product.lowest_price, product.currency);
    document.getElementById("metricMax").textContent = formatPLN(analytics ? analytics.max_price : product.highest_price, product.currency);
    document.getElementById("metricAvg").textContent = formatPLN(analytics ? analytics.avg_price : null, product.currency);
    document.getElementById("metricMedian").textContent = formatPLN(analytics ? analytics.median_price : null, product.currency);

    const labels = visibleHistory.map(function (h) { return formatShortDate(h.checked_at); });
    const targetSeries = prices.map(function () { return Number(product.target_price); });

    if (typeof window.Chart === "undefined") {
      renderFallbackCanvas(canvas, labels, prices, Number(product.target_price));
      return;
    }

    if (chartInstance) {
      chartInstance.destroy();
      chartInstance = null;
    }

    const ctx = canvas.getContext("2d");
    const gradient = ctx.createLinearGradient(0, 0, 0, 260);
    gradient.addColorStop(0, getCssVar("--chart-fill-top") || "rgba(79,70,229,0.22)");
    gradient.addColorStop(1, getCssVar("--chart-fill-bottom") || "rgba(79,70,229,0.01)");

    chartInstance = new window.Chart(ctx, {
      type: "line",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Cena (" + (product.currency || "PLN") + ")",
            data: prices,
            borderColor: getCssVar("--chart-line") || "#4f46e5",
            backgroundColor: gradient,
            borderWidth: 2.5,
            fill: true,
            tension: 0.28,
            pointRadius: visibleHistory.length > 20 ? 2.5 : 3.5,
            pointHoverRadius: 6,
          },
          {
            label: "Próg alertu",
            data: targetSeries,
            borderColor: getCssVar("--chart-target") || "#059669",
            borderWidth: 2,
            borderDash: [7, 5],
            fill: false,
            pointRadius: 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              title: function (items) {
                if (!items.length) return "";
                const h = visibleHistory[items[0].dataIndex];
                return h ? formatDateTime(h.checked_at) : items[0].label;
              },
              label: function (context) {
                return context.dataset.label + ": " + formatPLN(context.parsed.y, product.currency);
              },
            },
          },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: getCssVar("--chart-tick") || "#64748b", maxTicksLimit: 9 },
          },
          y: {
            grid: { color: getCssVar("--chart-grid") || "rgba(148,163,184,0.2)" },
            ticks: {
              color: getCssVar("--chart-tick") || "#64748b",
              callback: function (val) { return Number(val).toLocaleString("pl-PL") + " zł"; },
            },
          },
        },
      },
    });
  }

  function renderNotifications() {
    const listEl = document.getElementById("notificationsList");
    const emptyEl = document.getElementById("notificationsEmptyState");
    const countBadge = document.getElementById("notifCountBadge");
    countBadge.textContent = String(notifications.length);

    if (notifications.length === 0) {
      listEl.innerHTML = "";
      emptyEl.style.display = "block";
      return;
    }
    emptyEl.style.display = "none";

    listEl.innerHTML = notifications
      .map(function (n) {
        const statusLabel = n.status === "sent" ? "Wysłano" : n.status === "failed" ? "Błąd" : "Symulacja";
        const statusClass = n.status === "sent" ? "badge-deal" : n.status === "failed" ? "badge-failed" : "badge-active";
        return (
          '<article class="notif-item" data-notif-product-id="' + n.product_id + '">' +
          '<div class="notif-top"><div class="notif-badges">' +
          '<span class="badge badge-channel">' + escapeHtml(n.channel) + "</span>" +
          '<span class="badge ' + statusClass + '">' + statusLabel + "</span>" +
          '</div><span class="notif-time tabular-nums">' + escapeHtml(formatShortDateTime(n.sent_at)) + "</span></div>" +
          '<div class="notif-product">' + escapeHtml(n.product_name || ("Produkt #" + n.product_id)) + "</div>" +
          '<div class="notif-prices tabular-nums">' +
          (n.old_price != null ? '<span class="notif-old">' + escapeHtml(formatPLN(n.old_price, "PLN")) + "</span><span>&rarr;</span>" : "") +
          '<span class="notif-new">' + escapeHtml(formatPLN(n.new_price, "PLN")) + "</span>" +
          '<span style="color:var(--text-muted);font-size:0.76rem;">(próg: ' + escapeHtml(formatPLN(n.target_price, "PLN")) + ")</span></div>" +
          '<p class="notif-msg">' + escapeHtml(n.message) + "</p></article>"
        );
      })
      .join("");
  }

  function exportSelectedCsv() {
    if (!selectedDetail || !selectedDetail.price_history) return;
    const rows = [["Produkt", "Kategoria", "Sklep", "Data odczytu", "Cena", "Waluta", "Próg alertu"]];
    selectedDetail.price_history.forEach(function (h) {
      rows.push([
        selectedDetail.name,
        selectedDetail.category || "Elektronika",
        selectedDetail.store_name,
        formatDateTime(h.checked_at),
        Number(h.price).toFixed(2).replace(".", ","),
        h.currency || "PLN",
        Number(selectedDetail.target_price).toFixed(2).replace(".", ","),
      ]);
    });
    const csv = "\uFEFF" + rows.map(function (r) {
      return r.map(function (c) { return '"' + String(c).replace(/"/g, '""') + '"'; }).join(";");
    }).join("\r\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "historia-cen-produkt-" + selectedDetail.id + ".csv";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  async function handleExportJson() {
    try {
      const payload = await apiRequest("/api/export/json");
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "price-monitor-products.json";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("Wyeksportowano JSON", "Zapisano " + (payload ? payload.length : 0) + " produktów.", "success");
    } catch (err) {
      showToast("Błąd eksportu JSON", err.message, "error");
    }
  }

  function handleImportJsonFile(event) {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;

    const reader = new FileReader();
    reader.onload = async function () {
      try {
        const parsed = JSON.parse(String(reader.result || ""));
        if (!Array.isArray(parsed)) {
          showToast("Nieprawidłowy JSON", "Plik musi zawierać tablicę produktów.", "error");
          return;
        }
        const res = await apiRequest("/api/import/json", {
          method: "POST",
          body: JSON.stringify(parsed),
        });
        await refreshAll();
        showToast(
          "Import JSON zakończony",
          "Zaimportowano: " + res.imported + ", pominięto: " + res.skipped + (res.errors && res.errors.length ? ", błędów: " + res.errors.length : "") + ".",
          res.imported > 0 ? "success" : "warning"
        );
      } catch (err) {
        showToast("Błąd importu JSON", err.message, "error");
      }
    };
    reader.readAsText(file, "utf-8");
  }

  /* ---------- Actions ---------- */
  async function handleCheckAll() {
    const btn = document.getElementById("checkAllBtn");
    btn.disabled = true;
    try {
      const results = await apiRequest("/api/check-all", { method: "POST" });
      const alerts = (results || []).filter(function (r) { return r.alert_triggered; }).length;
      const okCount = (results || []).filter(function (r) { return r.success; }).length;
      await refreshAll();
      showToast(
        "Sprawdzanie zakończone",
        "Sprawdzono " + okCount + " produktów. Wyzwolono alertów: " + alerts + ".",
        alerts > 0 ? "success" : ""
      );
    } catch (err) {
      showToast("Błąd sprawdzania cen", err.message, "error");
    } finally {
      btn.disabled = false;
    }
  }

  async function handleSeed() {
    try {
      const res = await apiRequest("/api/seed", { method: "POST" });
      await refreshAll();
      showToast("Dane przykładowe", "Dodano produktów: " + (res ? res.seeded : 0) + ".", "success");
    } catch (err) {
      showToast("Błąd ładowania danych", err.message, "error");
    }
  }

  function openModal() {
    const err = document.getElementById("addFormError");
    err.textContent = "";
    err.classList.remove("visible");
    document.getElementById("addProductForm").reset();
    document.getElementById("inputCategory").value = "Elektronika";
    document.getElementById("addProductModal").classList.add("open");
    document.getElementById("inputName").focus();
  }

  function closeModal() {
    document.getElementById("addProductModal").classList.remove("open");
  }

  async function handleAddSubmit(e) {
    e.preventDefault();
    const errEl = document.getElementById("addFormError");
    errEl.classList.remove("visible");

    const payload = {
      name: document.getElementById("inputName").value.trim(),
      store_name: document.getElementById("inputStore").value.trim(),
      category: document.getElementById("inputCategory").value.trim() || "Elektronika",
      url: document.getElementById("inputUrl").value.trim(),
      target_price: Number(document.getElementById("inputTargetPrice").value),
      css_selector: document.getElementById("inputCssSelector").value.trim() || null,
    };

    try {
      const created = await apiRequest("/api/products", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      selectedProductId = created.id;
      closeModal();
      await refreshAll();
      showToast("Dodano produkt", created.name, "success");
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.add("visible");
    }
  }

  function bindEvents() {
    document.getElementById("themeToggleBtn").addEventListener("click", toggleTheme);
    document.getElementById("checkAllBtn").addEventListener("click", handleCheckAll);
    document.getElementById("schedulerRunBtn").addEventListener("click", handleCheckAll);
    document.getElementById("seedBtn").addEventListener("click", handleSeed);
    document.getElementById("openAddModalBtn").addEventListener("click", openModal);
    document.getElementById("closeAddModalBtn").addEventListener("click", closeModal);
    document.getElementById("cancelAddModalBtn").addEventListener("click", closeModal);
    document.getElementById("addProductForm").addEventListener("submit", handleAddSubmit);
    document.getElementById("exportCsvBtn").addEventListener("click", exportSelectedCsv);
    document.getElementById("exportJsonBtn").addEventListener("click", handleExportJson);
    document.getElementById("importJsonBtn").addEventListener("click", function () {
      document.getElementById("importJsonInput").click();
    });
    document.getElementById("importJsonInput").addEventListener("change", handleImportJsonFile);

    document.getElementById("addProductModal").addEventListener("click", function (e) {
      if (e.target === this) closeModal();
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") {
        closeModal();
        if (editingTargetId !== null) {
          editingTargetId = null;
          renderProductsTable();
        }
      }
    });

    document.getElementById("searchInput").addEventListener("input", renderProductsTable);
    document.getElementById("storeFilter").addEventListener("change", renderProductsTable);
    document.getElementById("categoryFilter").addEventListener("change", renderProductsTable);
    document.getElementById("sortSelect").addEventListener("change", renderProductsTable);

    document.getElementById("chartRangeFilters").addEventListener("click", function (e) {
      const btn = e.target.closest(".range-pill");
      if (!btn) return;
      activeRange = btn.getAttribute("data-range") || "30";
      this.querySelectorAll(".range-pill").forEach(function (b) {
        b.classList.toggle("active", b === btn);
      });
      renderChart();
    });

    document.getElementById("statusFilters").addEventListener("click", function (e) {
      const btn = e.target.closest(".filter-pill");
      if (!btn) return;
      activeFilter = btn.getAttribute("data-filter") || "all";
      this.querySelectorAll(".filter-pill").forEach(function (b) {
        b.classList.toggle("active", b === btn);
      });
      renderProductsTable();
    });

    document.getElementById("storeCompareList").addEventListener("click", function (e) {
      const item = e.target.closest("[data-store-filter]");
      if (!item) return;
      const store = item.getAttribute("data-store-filter");
      const select = document.getElementById("storeFilter");
      select.value = select.value === store ? "" : store;
      renderProductsTable();
    });

    const tbody = document.getElementById("productsTableBody");
    tbody.addEventListener("click", async function (e) {
      const actionBtn = e.target.closest("[data-action]");
      if (actionBtn) {
        e.stopPropagation();
        const action = actionBtn.getAttribute("data-action");
        const id = Number(actionBtn.getAttribute("data-id"));

        try {
          if (action === "check") {
            const res = await apiRequest("/api/products/" + id + "/check", { method: "POST" });
            selectedProductId = id;
            await refreshAll();
            if (res.success) {
              showToast(
                res.alert_triggered ? "Alert cenowy!" : "Zaktualizowano cenę",
                res.product_name + ": " + formatPLN(res.new_price, "PLN"),
                res.alert_triggered ? "success" : ""
              );
            } else {
              showToast("Nie udało się pobrać ceny", res.error || "Błąd scrapera", "warning");
            }
          } else if (action === "toggle") {
            const p = products.find(function (item) { return item.id === id; });
            if (p) {
              await apiRequest("/api/products/" + id, {
                method: "PATCH",
                body: JSON.stringify({ is_active: !p.is_active }),
              });
              await refreshAll();
            }
          } else if (action === "delete") {
            await apiRequest("/api/products/" + id, { method: "DELETE" });
            if (selectedProductId === id) selectedProductId = null;
            await refreshAll();
            showToast("Usunięto produkt", "Produkt został usunięty z bazy.", "warning");
          } else if (action === "edit-target") {
            editingTargetId = id;
            renderProductsTable();
          } else if (action === "cancel-edit") {
            editingTargetId = null;
            renderProductsTable();
          }
        } catch (err) {
          showToast("Błąd operacji", err.message, "error");
        }
        return;
      }

      if (e.target.closest("[data-stop-select]")) return;
      const row = e.target.closest("tr[data-product-id]");
      if (row) {
        selectedProductId = Number(row.getAttribute("data-product-id"));
        renderProductsTable();
        await loadProductDetail(selectedProductId);
      }
    });

    tbody.addEventListener("submit", async function (e) {
      const form = e.target.closest("[data-inline-target-form]");
      if (!form) return;
      e.preventDefault();
      const id = Number(form.getAttribute("data-inline-target-form"));
      const val = Number(form.querySelector(".inline-edit-input").value);
      try {
        await apiRequest("/api/products/" + id, {
          method: "PATCH",
          body: JSON.stringify({ target_price: val }),
        });
        editingTargetId = null;
        await refreshAll();
        showToast("Zaktualizowano próg alertu", formatPLN(val, "PLN"), "success");
      } catch (err) {
        showToast("Błąd zapisu", err.message, "error");
      }
    });

    document.getElementById("notificationsList").addEventListener("click", async function (e) {
      const item = e.target.closest("[data-notif-product-id]");
      if (!item) return;
      const id = Number(item.getAttribute("data-notif-product-id"));
      if (products.some(function (p) { return p.id === id; })) {
        selectedProductId = id;
        renderProductsTable();
        await loadProductDetail(id);
      }
    });
  }

  function init() {
    initTheme();
    bindEvents();
    refreshAll();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
