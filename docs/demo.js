/* ==========================================================================
   Monitor Cen E-commerce v1.1 — Zero-Server Interactive Live Demo (docs/demo.js)
   100% client-side, localStorage persistence, works via file:// & GitHub Pages
   ========================================================================== */
(function () {
  "use strict";

  const STORAGE_KEY = "price_monitor_live_demo_v3";
  const THEME_KEY = "price_monitor_theme";

  let state = null;
  let selectedProductId = null;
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

  function normalizeUrlKey(url) {
    return String(url || "").trim().replace(/\/+$/, "").toLowerCase();
  }

  function roundPrice(num) {
    return Math.round(Number(num) * 100) / 100;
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

  function daysAgoIso(days, hourOffset) {
    const d = new Date();
    d.setDate(d.getDate() - days);
    if (typeof hourOffset === "number") {
      d.setHours(d.getHours() - hourOffset);
    }
    return d.toISOString();
  }

  function buildHistorySeries(productId, prices) {
    const total = prices.length;
    return prices.map(function (price, idx) {
      const daysBack = total - 1 - idx;
      return {
        id: productId * 1000 + idx + 1,
        product_id: productId,
        price: roundPrice(price),
        currency: "PLN",
        in_stock: true,
        checked_at: daysAgoIso(daysBack, daysBack === 0 ? 1 : 0),
      };
    });
  }

  function computeProductMetrics(product) {
    if (!product.category) {
      product.category = "Elektronika";
    }
    const hist = product.price_history || [];
    if (hist.length > 0) {
      const prices = hist.map(function (h) { return Number(h.price); });
      product.current_price = prices[prices.length - 1];
      product.lowest_price = Math.min.apply(null, prices);
      product.highest_price = Math.max.apply(null, prices);
      product.last_checked_at = hist[hist.length - 1].checked_at;
    }
    return product;
  }

  function isBelowTarget(product) {
    return (
      product.current_price != null &&
      Number(product.current_price) <= Number(product.target_price)
    );
  }

  function productPotentialSavings(product) {
    if (product.current_price == null) return 0;
    const cur = Number(product.current_price);
    const high = product.highest_price != null ? Number(product.highest_price) : cur;
    const target = Number(product.target_price);
    if (high > cur) return roundPrice(high - cur);
    if (cur < target) return roundPrice(target - cur);
    return 0;
  }

  /* ---------- Analytics Engine (Mirrors backend compute_product_analytics) ---------- */
  function calcMedian(nums) {
    if (!nums.length) return null;
    const sorted = nums.slice().sort(function (a, b) { return a - b; });
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 !== 0
      ? sorted[mid]
      : roundPrice((sorted[mid - 1] + sorted[mid]) / 2);
  }

  function computeProductAnalytics(product) {
    const hist = (product.price_history || []).slice().sort(function (a, b) {
      return new Date(a.checked_at) - new Date(b.checked_at);
    });
    const prices = hist.map(function (h) { return Number(h.price); });
    const count = prices.length;
    const target = Number(product.target_price);

    if (!count && product.current_price == null) {
      return {
        data_points: 0,
        min_price: null,
        max_price: null,
        avg_price: null,
        median_price: null,
        price_change_pct: null,
        last_delta_pct: null,
        trend: "stable",
        deal_score: 0,
        recommendation: "wait",
        recommendation_label: "Poczekaj na spadek ceny",
      };
    }

    const current = count ? prices[count - 1] : Number(product.current_price);
    const minPrice = count ? Math.min.apply(null, prices) : current;
    const maxPrice = count ? Math.max.apply(null, prices) : current;
    const avgPrice = count
      ? roundPrice(prices.reduce(function (a, b) { return a + b; }, 0) / count)
      : current;
    const medianPrice = count ? calcMedian(prices) : current;

    const priceChangePct =
      count >= 2 && prices[0] > 0
        ? Math.round(((prices[count - 1] - prices[0]) / prices[0]) * 10000) / 100
        : 0;
    const lastDeltaPct =
      count >= 2 && prices[count - 2] > 0
        ? Math.round(((prices[count - 1] - prices[count - 2]) / prices[count - 2]) * 10000) / 100
        : 0;

    let trend = "stable";
    if (count >= 2) {
      const win = prices.slice(-7);
      if (win[0] > 0) {
        const wChange = ((win[win.length - 1] - win[0]) / win[0]) * 100;
        if (wChange <= -1.0 || lastDeltaPct <= -1.5) trend = "falling";
        else if (wChange >= 1.0 || lastDeltaPct >= 1.5) trend = "rising";
      }
    }

    let score = 45.0;
    if (target > 0) {
      const distRatio = (current - target) / target;
      if (distRatio <= 0) {
        score += 25.0 + Math.min(10.0, Math.abs(distRatio) * 100.0);
      } else {
        score += Math.max(-25.0, -distRatio * 125.0);
      }
    }
    if (maxPrice > minPrice) {
      const rangePos = (maxPrice - current) / (maxPrice - minPrice);
      score += (rangePos - 0.5) * 25.0;
    }
    if (avgPrice > 0) {
      const avgDiff = (avgPrice - current) / avgPrice;
      score += Math.max(-10.0, Math.min(10.0, avgDiff * 100.0));
    }
    if (trend === "falling") score += 5.0;
    else if (trend === "rising") score -= 3.0;

    const dealScore = Math.max(0, Math.min(100, Math.round(score)));
    let recommendation = "wait";
    let recommendationLabel = "Poczekaj na spadek ceny";
    if (dealScore >= 75) {
      recommendation = "buy_now";
      recommendationLabel = "Świetna okazja — kup teraz";
    } else if (dealScore >= 50) {
      recommendation = "good_price";
      recommendationLabel = "Dobra cena — warto rozważyć";
    }

    return {
      data_points: count,
      min_price: minPrice,
      max_price: maxPrice,
      avg_price: avgPrice,
      median_price: medianPrice,
      price_change_pct: priceChangePct,
      last_delta_pct: lastDeltaPct,
      trend: trend,
      deal_score: dealScore,
      recommendation: recommendation,
      recommendation_label: recommendationLabel,
    };
  }

  function scoreTierClass(score) {
    if (score >= 75) return "score-high";
    if (score >= 50) return "score-mid";
    return "score-low";
  }

  /* ---------- Seed Data (6 Verified Polish Stores, 30-Day History) ---------- */
  function createSeedState() {
    const rawProducts = [
      {
        id: 1,
        name: "Sony WH-1000XM5 Czarne (ANC)",
        store_name: "Media Expert",
        category: "Audio",
        url: "https://www.mediaexpert.pl/telewizory-i-rtv/sluchawki/wszystkie-sluchawki/sluchawki-nauszne-sony-wh-1000xm5-anc-czarny",
        css_selector: ".main-price .whole",
        target_price: 1299.0,
        currency: "PLN",
        is_active: true,
        prices: [
          1649, 1649, 1629, 1619, 1629, 1599, 1599, 1579, 1569, 1589,
          1559, 1549, 1539, 1519, 1529, 1499, 1489, 1479, 1499, 1449,
          1429, 1399, 1399, 1369, 1349, 1329, 1319, 1299, 1289, 1249,
        ],
      },
      {
        id: 2,
        name: "Apple MacBook Air 13 M3 16GB/512GB",
        store_name: "x-kom",
        category: "Laptopy",
        url: "https://www.x-kom.pl/p/1228258-laptop-13-apple-macbook-air-m3-16gb-512-mac-os-gwiezdna-szarosc-10r-gpu.html",
        css_selector: ".price-box [data-price]",
        target_price: 5499.0,
        currency: "PLN",
        is_active: true,
        prices: [
          6199, 6199, 6149, 6149, 6099, 6099, 6049, 6049, 5999, 6029,
          5999, 5999, 5949, 5949, 5929, 5899, 5899, 5849, 5799, 5799,
          5749, 5699, 5699, 5649, 5629, 5599, 5599, 5589, 5569, 5549,
        ],
      },
      {
        id: 3,
        name: "LG UltraGear 27GS75Q-B 180Hz IPS",
        store_name: "Morele.net",
        category: "Monitory",
        url: "https://www.morele.net/monitor-lg-ultragear-27gs75q-b-13669618/",
        css_selector: "#product_price_brutto",
        target_price: 1099.0,
        currency: "PLN",
        is_active: true,
        prices: [
          1349, 1349, 1329, 1319, 1319, 1299, 1299, 1289, 1279, 1269,
          1269, 1259, 1249, 1249, 1239, 1229, 1229, 1199, 1189, 1179,
          1169, 1149, 1129, 1119, 1109, 1099, 1089, 1079, 1069, 1049,
        ],
      },
      {
        id: 4,
        name: "Garmin Forerunner 265 Czarny",
        store_name: "RTV Euro AGD",
        category: "Smartwatche",
        url: "https://www.euro.com.pl/smartwatche/garmin-forerunner-265-m-czarny.bhtml",
        css_selector: ".product-price .price-normal",
        target_price: 1750.0,
        currency: "PLN",
        is_active: true,
        prices: [
          2099, 2099, 2079, 2079, 2049, 2049, 2029, 2019, 1999, 2019,
          1999, 1989, 1979, 1969, 1949, 1949, 1929, 1899, 1899, 1879,
          1859, 1849, 1839, 1829, 1819, 1809, 1799, 1799, 1789, 1789,
        ],
      },
      {
        id: 5,
        name: "Logitech MX Master 3S Grafitowa",
        store_name: "Allegro",
        category: "Akcesoria",
        url: "https://allegro.pl/kategoria/myszki-komputerowe-130?string=Logitech%20MX%20Master%203S%20grafitowa",
        css_selector: "[data-testid='price-container']",
        target_price: 369.0,
        currency: "PLN",
        is_active: true,
        prices: [
          469, 469, 459, 459, 449, 449, 439, 445, 439, 429,
          429, 425, 419, 415, 419, 409, 399, 399, 395, 389,
          389, 385, 382, 379, 379, 375, 379, 375, 375, 375,
        ],
      },
      {
        id: 6,
        name: "De'Longhi Magnifica Evo ECAM290.61.B",
        store_name: "Amazon.pl",
        category: "AGD",
        url: "https://www.amazon.pl/dp/B0BF5YXTMX",
        css_selector: ".a-price .a-offscreen",
        target_price: 1899.0,
        currency: "PLN",
        is_active: false,
        prices: [
          2399, 2399, 2379, 2349, 2349, 2319, 2299, 2299, 2279, 2249,
          2249, 2219, 2199, 2199, 2179, 2149, 2129, 2099, 2099, 2049,
          2029, 1999, 1989, 1979, 1969, 1959, 1959, 1949, 1949, 1949,
        ],
      },
    ];

    const products = rawProducts.map(function (item) {
      const product = {
        id: item.id,
        name: item.name,
        store_name: item.store_name,
        category: item.category,
        url: item.url,
        css_selector: item.css_selector,
        target_price: item.target_price,
        currency: item.currency,
        is_active: item.is_active,
        created_at: daysAgoIso(30, 2),
        price_history: buildHistorySeries(item.id, item.prices),
      };
      return computeProductMetrics(product);
    });

    const notifications = [
      {
        id: 103,
        product_id: 1,
        product_name: "Sony WH-1000XM5 Czarne (ANC)",
        old_price: 1289.0,
        new_price: 1249.0,
        target_price: 1299.0,
        channel: "discord",
        status: "simulated",
        message: "Cena spadła do 1 249,00 zł (50,00 zł poniżej progu 1 299,00 zł) w sklepie Media Expert.",
        sent_at: daysAgoIso(0, 1),
      },
      {
        id: 102,
        product_id: 3,
        product_name: "LG UltraGear 27GS75Q-B 180Hz IPS",
        old_price: 1069.0,
        new_price: 1049.0,
        target_price: 1099.0,
        channel: "email",
        status: "sent",
        message: "Okazja cenowa! Monitor LG UltraGear kosztuje teraz 1 049,00 zł (próg: 1 099,00 zł).",
        sent_at: daysAgoIso(0, 4),
      },
      {
        id: 101,
        product_id: 1,
        product_name: "Sony WH-1000XM5 Czarne (ANC)",
        old_price: 1319.0,
        new_price: 1289.0,
        target_price: 1299.0,
        channel: "telegram",
        status: "sent",
        message: "Przekroczono próg alertu: cena spadła z 1 319,00 zł do 1 289,00 zł.",
        sent_at: daysAgoIso(1, 3),
      },
    ];

    return {
      nextProductId: 7,
      nextNotificationId: 104,
      cronCycles: 30,
      lastCronRun: daysAgoIso(0, 1),
      products: products,
      notifications: notifications,
    };
  }

  function loadState() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && Array.isArray(parsed.products) && Array.isArray(parsed.notifications)) {
          parsed.products.forEach(computeProductMetrics);
          return parsed;
        }
      }
    } catch (_err) {
      // Ignore storage read errors in restricted browsing modes
    }
    const seed = createSeedState();
    saveState(seed);
    return seed;
  }

  function saveState(nextState) {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(nextState || state));
    } catch (_err) {
      // Ignore storage quota errors
    }
  }

  /* ---------- Theme Handling ---------- */
  function applyTheme(theme) {
    if (theme === "dark") {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    const icon = document.getElementById("themeIcon");
    if (icon) {
      if (theme === "dark") {
        icon.innerHTML =
          '<circle cx="12" cy="12" r="4"></circle>' +
          '<path d="M12 2v2"></path><path d="M12 20v2"></path>' +
          '<path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path>' +
          '<path d="M2 12h2"></path><path d="M20 12h2"></path>' +
          '<path d="m6.34 17.66-1.41 1.41"></path><path d="m19.07 4.93-1.41 1.41"></path>';
      } else {
        icon.innerHTML = '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>';
      }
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
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const next = isDark ? "light" : "dark";
    applyTheme(next);
    try {
      window.localStorage.setItem(THEME_KEY, next);
    } catch (_err) {
      // ignore
    }
    renderSelectedChart();
  }

  /* ---------- Toast Notifications ---------- */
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
    }, 4400);
  }

  /* ---------- Price Simulation Engine ---------- */
  const CHANNELS = ["email", "discord", "telegram", "console"];

  function pickChannel(index) {
    return CHANNELS[index % CHANNELS.length];
  }

  function simulatePriceCheck(product, biasDown) {
    const oldPrice = Number(product.current_price || product.target_price);
    const minDelta = biasDown ? -0.055 : -0.042;
    const maxDelta = biasDown ? 0.008 : 0.024;
    const pct = minDelta + Math.random() * (maxDelta - minDelta);
    const rawNew = Math.max(1.0, oldPrice * (1 + pct));
    const newPrice = rawNew > 100 ? Math.round(rawNew) : roundPrice(rawNew);
    const nowIso = new Date().toISOString();

    const hist = product.price_history || [];
    hist.push({
      id: Date.now() + Math.floor(Math.random() * 1000),
      product_id: product.id,
      price: newPrice,
      currency: product.currency || "PLN",
      in_stock: true,
      checked_at: nowIso,
    });
    if (hist.length > 90) {
      hist.splice(0, hist.length - 90);
    }
    product.price_history = hist;
    computeProductMetrics(product);

    let alertTriggered = false;
    if (newPrice <= Number(product.target_price)) {
      alertTriggered = true;
      const diff = roundPrice(Number(product.target_price) - newPrice);
      const channel = pickChannel(state.nextNotificationId);
      const notif = {
        id: state.nextNotificationId++,
        product_id: product.id,
        product_name: product.name,
        old_price: oldPrice,
        new_price: newPrice,
        target_price: Number(product.target_price),
        channel: channel,
        status: channel === "console" ? "simulated" : "sent",
        message:
          "Wykryto okazję! Cena wynosi " +
          formatPLN(newPrice, product.currency) +
          " (" +
          (diff > 0 ? formatPLN(diff, product.currency) + " poniżej progu" : "dokładnie na progu") +
          " " +
          formatPLN(product.target_price, product.currency) +
          ") w sklepie " +
          product.store_name +
          ".",
        sent_at: nowIso,
      };
      state.notifications.unshift(notif);
      if (state.notifications.length > 60) {
        state.notifications.length = 60;
      }
    }

    return {
      product: product,
      oldPrice: oldPrice,
      newPrice: newPrice,
      alertTriggered: alertTriggered,
    };
  }

  function runCronCycle() {
    const activeProducts = state.products.filter(function (p) { return p.is_active; });
    if (activeProducts.length === 0) {
      showToast("Brak aktywnych produktów", "Wznów przynajmniej jeden produkt, aby uruchomić cykl sprawdzania.", "warning");
      return;
    }

    const aboveTarget = activeProducts.filter(function (p) { return !isBelowTarget(p); });
    const boostedId = aboveTarget.length > 0
      ? aboveTarget[Math.floor(Math.random() * aboveTarget.length)].id
      : null;

    let alertsCount = 0;
    let dropsCount = 0;
    const alertNames = [];

    activeProducts.forEach(function (product) {
      const res = simulatePriceCheck(product, product.id === boostedId);
      if (res.newPrice < res.oldPrice) dropsCount++;
      if (res.alertTriggered) {
        alertsCount++;
        alertNames.push(product.name);
      }
    });

    state.cronCycles = (state.cronCycles || 0) + 1;
    state.lastCronRun = new Date().toISOString();
    saveState();
    renderAll();

    if (alertsCount > 0) {
      showToast(
        "Cykl Cron zakończony — " + alertsCount + " alert(y) cenowe!",
        "Sprawdzono " + activeProducts.length + " produktów (" + dropsCount + " spadków). Okazje: " + alertNames.slice(0, 2).join(", ") + (alertNames.length > 2 ? "…" : ""),
        "success"
      );
    } else {
      showToast(
        "Cykl Cron zakończony pomyślnie",
        "Sprawdzono " + activeProducts.length + " aktywnych produktów (" + dropsCount + " spadków cen). Brak nowych alertów poniżej progu.",
        ""
      );
    }
  }

  function checkSingleProduct(productId) {
    const product = state.products.find(function (p) { return p.id === productId; });
    if (!product) return;

    const res = simulatePriceCheck(product, !isBelowTarget(product));
    saveState();
    selectedProductId = product.id;
    renderAll();

    const delta = roundPrice(res.newPrice - res.oldPrice);
    const deltaLabel = delta < 0
      ? "spadek o " + formatPLN(Math.abs(delta), product.currency)
      : delta > 0
      ? "wzrost o " + formatPLN(delta, product.currency)
      : "bez zmian";

    if (res.alertTriggered) {
      showToast(
        "Alert cenowy: " + product.name,
        "Nowa cena " + formatPLN(res.newPrice, product.currency) + " (" + deltaLabel + ") — poniżej progu " + formatPLN(product.target_price, product.currency) + "!",
        "success"
      );
    } else {
      showToast(
        "Zaktualizowano cenę",
        product.name + ": " + formatPLN(res.newPrice, product.currency) + " (" + deltaLabel + ").",
        ""
      );
    }
  }

  /* ---------- KPIs, Filters & Store Comparison ---------- */
  function renderKPIs() {
    const total = state.products.length;
    const active = state.products.filter(function (p) { return p.is_active; }).length;
    const paused = total - active;
    const deals = state.products.filter(function (p) { return p.is_active && isBelowTarget(p); });
    const savings = state.products.reduce(function (sum, p) {
      return sum + productPotentialSavings(p);
    }, 0);
    const totalChecks = state.products.reduce(function (sum, p) {
      return sum + ((p.price_history && p.price_history.length) || 0);
    }, 0);

    document.getElementById("kpiTotalProducts").textContent = String(total);
    document.getElementById("kpiActiveBreakdown").textContent =
      active + " aktywnych • " + paused + " wstrzymanych";
    document.getElementById("kpiBelowTarget").textContent = String(deals.length);
    document.getElementById("kpiBelowTargetSub").textContent =
      deals.length === 1 ? "1 produkt gotowy do zakupu" : deals.length + " produktów gotowych do zakupu";
    document.getElementById("kpiSavings").textContent = formatPLN(savings, "PLN");
    document.getElementById("kpiSavingsSub").textContent =
      "Oszczędność względem maksimów i progów";
    document.getElementById("kpiNotifications").textContent = String(state.notifications.length);
    document.getElementById("kpiNotificationsSub").textContent =
      "Łącznie " + totalChecks + " odczytów cen w historii";

    document.getElementById("schedulerLastRun").textContent = formatShortDateTime(state.lastCronRun);
    document.getElementById("schedulerCycleCount").textContent = String(state.cronCycles || 0);
  }

  function populateDropdownFilters() {
    const storeSelect = document.getElementById("storeFilter");
    const catSelect = document.getElementById("categoryFilter");
    if (storeSelect) {
      const curStore = storeSelect.value;
      const stores = Array.from(
        new Set(state.products.map(function (p) { return p.store_name; }).filter(Boolean))
      ).sort(function (a, b) { return a.localeCompare(b, "pl"); });
      storeSelect.innerHTML = '<option value="">Wszystkie sklepy</option>';
      stores.forEach(function (store) {
        const opt = document.createElement("option");
        opt.value = store;
        opt.textContent = store;
        storeSelect.appendChild(opt);
      });
      if (stores.indexOf(curStore) !== -1) storeSelect.value = curStore;
    }

    if (catSelect) {
      const curCat = catSelect.value;
      const cats = Array.from(
        new Set(state.products.map(function (p) { return p.category || "Elektronika"; }).filter(Boolean))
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

    if (state.products.length === 0) {
      listEl.innerHTML = "";
      emptyEl.style.display = "block";
      avgBadge.textContent = "Śr. —";
      return;
    }
    emptyEl.style.display = "none";

    const byStore = {};
    let totalScore = 0;
    state.products.forEach(function (p) {
      const analytics = computeProductAnalytics(p);
      totalScore += analytics.deal_score;
      if (!byStore[p.store_name]) {
        byStore[p.store_name] = {
          store_name: p.store_name,
          count: 0,
          deals: 0,
          scoreSum: 0,
          savings: 0,
        };
      }
      const entry = byStore[p.store_name];
      entry.count += 1;
      if (isBelowTarget(p)) entry.deals += 1;
      entry.scoreSum += analytics.deal_score;
      entry.savings += productPotentialSavings(p);
    });

    const overallAvg = Math.round((totalScore / state.products.length) * 10) / 10;
    avgBadge.className = "deal-score-pill " + scoreTierClass(overallAvg) + " tabular-nums";
    avgBadge.textContent = "Śr. " + overallAvg + "/100";

    const rows = Object.keys(byStore)
      .map(function (key) {
        const s = byStore[key];
        return {
          store_name: s.store_name,
          count: s.count,
          deals: s.deals,
          avg_score: Math.round((s.scoreSum / s.count) * 10) / 10,
          savings: roundPrice(s.savings),
        };
      })
      .sort(function (a, b) { return b.avg_score - a.avg_score; });

    listEl.innerHTML = rows
      .map(function (s) {
        return (
          '<div class="store-compare-item" data-store-filter="' + escapeHtml(s.store_name) + '">' +
          '<div class="store-compare-top">' +
          '<span class="store-compare-name">' + escapeHtml(s.store_name) + "</span>" +
          '<span class="deal-score-pill ' + scoreTierClass(s.avg_score) + ' tabular-nums">' + s.avg_score + "/100</span>" +
          "</div>" +
          '<div class="score-bar-track"><div class="score-bar-fill" style="width:' + Math.min(100, Math.round(s.avg_score)) + '%;"></div></div>' +
          '<div class="store-compare-meta tabular-nums">' +
          "<span>" + s.count + " prod. &bull; " + s.deals + " okazji</span>" +
          "<span>Oszczędność: " + escapeHtml(formatPLN(s.savings, "PLN")) + "</span>" +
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

    let list = state.products.filter(function (p) {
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

    if (sortBy === "score_desc") {
      list = list.slice().sort(function (a, b) {
        return computeProductAnalytics(b).deal_score - computeProductAnalytics(a).deal_score;
      });
    } else if (sortBy === "deal") {
      list = list.slice().sort(function (a, b) {
        const da = (Number(a.current_price) - Number(a.target_price)) / Number(a.target_price);
        const db = (Number(b.current_price) - Number(b.target_price)) / Number(b.target_price);
        return da - db;
      });
    } else if (sortBy === "price_asc") {
      list = list.slice().sort(function (a, b) { return Number(a.current_price) - Number(b.current_price); });
    } else if (sortBy === "price_desc") {
      list = list.slice().sort(function (a, b) { return Number(b.current_price) - Number(a.current_price); });
    }

    return list;
  }

  /* ---------- Render Products Table ---------- */
  function getStatusBadgeHtml(product) {
    if (!product.is_active) {
      return '<span class="badge badge-paused"><span class="badge-dot"></span> Wstrzymany</span>';
    }
    if (isBelowTarget(product)) {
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
        const analytics = computeProductAnalytics(p);
        const diff = roundPrice(Number(p.current_price) - Number(p.target_price));
        const pct = Number(p.target_price) > 0 ? ((diff / Number(p.target_price)) * 100).toFixed(1) : "0.0";
        const deltaText = below
          ? (diff === 0 ? "Dokładnie na progu" : formatPLN(diff, p.currency) + " (" + pct + "%)")
          : "+" + formatPLN(diff, p.currency) + " do progu";

        const safeUrlHtml = isSafeExternalUrl(p.url)
          ? '<a class="product-link" href="' + escapeHtml(p.url) + '" target="_blank" rel="noopener noreferrer" data-stop-select="1">Oferta &#8599;</a>'
          : '<span class="product-link mono">' + escapeHtml(p.url) + "</span>";

        let targetCellHtml;
        if (editingTargetId === p.id) {
          targetCellHtml =
            '<form class="inline-edit-form" data-inline-target-form="' + p.id + '" data-stop-select="1">' +
            '<input type="number" step="0.01" min="0.01" class="inline-edit-input tabular-nums" value="' + Number(p.target_price).toFixed(2) + '" aria-label="Nowy próg alertu" required />' +
            '<button type="submit" class="btn btn-emerald btn-icon-sm" title="Zapisz próg" aria-label="Zapisz próg">&#10003;</button>' +
            '<button type="button" class="btn btn-ghost btn-icon-sm" data-action="cancel-edit" title="Anuluj" aria-label="Anuluj">&#10005;</button>' +
            "</form>";
        } else {
          targetCellHtml =
            '<div class="target-display tabular-nums">' +
            "<span>" + escapeHtml(formatPLN(p.target_price, p.currency)) + "</span>" +
            '<button type="button" class="target-edit-btn" data-action="edit-target" data-id="' + p.id + '" data-stop-select="1" title="Edytuj próg alertu" aria-label="Edytuj próg alertu">' +
            '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
            '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"></path></svg>' +
            "</button></div>";
        }

        const isSelected = p.id === selectedProductId;

        return (
          '<tr data-product-id="' + p.id + '" class="' + (isSelected ? "selected" : "") + '">' +
          '<td><div class="product-cell-main">' +
          '<span class="product-name">' + escapeHtml(p.name) + "</span>" +
          '<div class="product-meta">' +
          '<span class="category-badge">' + escapeHtml(p.category || "Elektronika") + "</span>" +
          '<span class="store-badge">' + escapeHtml(p.store_name) + "</span>" +
          safeUrlHtml +
          "</div></div></td>" +
          '<td><div class="price-cell tabular-nums">' +
          '<span class="price-current">' + escapeHtml(formatPLN(p.current_price, p.currency)) + "</span>" +
          '<span class="price-delta ' + (below ? "deal" : "above") + '">' + escapeHtml(deltaText) + "</span>" +
          "</div></td>" +
          '<td class="target-cell">' + targetCellHtml + "</td>" +
          '<td><span class="deal-score-pill ' + scoreTierClass(analytics.deal_score) + ' tabular-nums" title="' + escapeHtml(analytics.recommendation_label) + '">' + analytics.deal_score + "/100</span></td>" +
          "<td>" + getStatusBadgeHtml(p) + "</td>" +
          '<td><div class="row-actions" data-stop-select="1">' +
          '<button type="button" class="btn btn-secondary btn-sm" data-action="check" data-id="' + p.id + '" title="Sprawdź aktualną cenę teraz">Sprawdź teraz</button>' +
          '<button type="button" class="btn btn-ghost btn-icon-sm" data-action="toggle" data-id="' + p.id + '" title="' + (p.is_active ? "Wstrzymaj monitorowanie" : "Wznów monitorowanie") + '" aria-label="' + (p.is_active ? "Wstrzymaj" : "Wznów") + '">' +
          (p.is_active
            ? '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>'
            : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"></polygon></svg>') +
          "</button>" +
          '<button type="button" class="btn btn-danger-ghost btn-icon-sm" data-action="delete" data-id="' + p.id + '" title="Usuń produkt" aria-label="Usuń produkt">' +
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

  /* ---------- Price History Chart (Chart.js + Pure Canvas Fallback) ---------- */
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

    function xFor(idx) {
      if (values.length <= 1) return pad.left + plotW / 2;
      return pad.left + (idx / (values.length - 1)) * plotW;
    }

    function yFor(val) {
      return pad.top + ((maxVal - val) / (maxVal - minVal)) * plotH;
    }

    const gridColor = getCssVar("--chart-grid") || "rgba(148,163,184,0.22)";
    const tickColor = getCssVar("--chart-tick") || "#64748b";
    const lineColor = getCssVar("--chart-line") || "#4f46e5";
    const targetColor = getCssVar("--chart-target") || "#059669";

    ctx.font = "11px Inter, sans-serif";
    ctx.fillStyle = tickColor;
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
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

    const step = Math.max(1, Math.ceil(labels.length / 6));
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let i = 0; i < labels.length; i += step) {
      ctx.fillText(labels[i], xFor(i), height - pad.bottom + 10);
    }

    const grad = ctx.createLinearGradient(0, pad.top, 0, height - pad.bottom);
    grad.addColorStop(0, getCssVar("--chart-fill-top") || "rgba(79,70,229,0.22)");
    grad.addColorStop(1, getCssVar("--chart-fill-bottom") || "rgba(79,70,229,0.01)");
    ctx.beginPath();
    values.forEach(function (v, idx) {
      const x = xFor(idx);
      const y = yFor(v);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineTo(xFor(values.length - 1), height - pad.bottom);
    ctx.lineTo(xFor(0), height - pad.bottom);
    ctx.closePath();
    ctx.fillStyle = grad;
    ctx.fill();

    const ty = yFor(targetPrice);
    ctx.save();
    ctx.strokeStyle = targetColor;
    ctx.lineWidth = 2;
    ctx.setLineDash([7, 5]);
    ctx.beginPath();
    ctx.moveTo(pad.left, ty);
    ctx.lineTo(width - pad.right, ty);
    ctx.stroke();
    ctx.restore();

    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    values.forEach(function (v, idx) {
      const x = xFor(idx);
      const y = yFor(v);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();

    ctx.fillStyle = lineColor;
    values.forEach(function (v, idx) {
      ctx.beginPath();
      ctx.arc(xFor(idx), yFor(v), 3.0, 0, Math.PI * 2);
      ctx.fill();
    });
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
    recLabel.textContent = analytics.recommendation_label;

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
      const sign = analytics.price_change_pct > 0 ? "+" : "";
      changeText.textContent =
        "Zmiana w historii: " + sign + analytics.price_change_pct.toFixed(1).replace(".", ",") + "%";
    } else {
      changeText.textContent = "Brak danych trendu";
    }
  }

  function renderSelectedChart() {
    let product = state.products.find(function (p) { return p.id === selectedProductId; });
    if (!product && state.products.length > 0) {
      product = state.products[0];
      selectedProductId = product.id;
    }

    const nameEl = document.getElementById("chartProductName");
    const storeEl = document.getElementById("chartProductStore");
    const catEl = document.getElementById("chartProductCategory");
    const statusEl = document.getElementById("chartProductStatus");
    const metaEl = document.getElementById("chartProductMeta");
    const exportBtn = document.getElementById("exportCsvBtn");
    const canvas = document.getElementById("priceChart");

    if (!product) {
      nameEl.textContent = "Brak produktów do wyświetlenia";
      storeEl.style.display = "none";
      catEl.style.display = "none";
      statusEl.innerHTML = "";
      metaEl.textContent = "Dodaj produkt, aby zobaczyć historię cen.";
      exportBtn.disabled = true;
      renderAnalyticsBar(null);
      ["metricCurrent", "metricTarget", "metricMin", "metricMax", "metricAvg", "metricMedian"].forEach(function (id) {
        document.getElementById(id).textContent = "—";
      });
      if (chartInstance) {
        chartInstance.destroy();
        chartInstance = null;
      }
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }

    const analytics = computeProductAnalytics(product);
    const fullHistory = product.price_history || [];
    const visibleHistory = sliceHistoryByRange(fullHistory);

    exportBtn.disabled = false;
    nameEl.textContent = product.name;
    storeEl.textContent = product.store_name;
    storeEl.style.display = "inline-flex";
    catEl.textContent = product.category || "Elektronika";
    catEl.style.display = "inline-flex";
    statusEl.innerHTML = getStatusBadgeHtml(product);
    metaEl.textContent =
      "Ostatnie sprawdzenie: " +
      formatDateTime(product.last_checked_at) +
      " • Widocznych punktów: " +
      visibleHistory.length +
      " z " +
      fullHistory.length;

    renderAnalyticsBar(analytics);

    document.getElementById("metricCurrent").textContent = formatPLN(product.current_price, product.currency);
    document.getElementById("metricTarget").textContent = formatPLN(product.target_price, product.currency);
    document.getElementById("metricMin").textContent = formatPLN(analytics.min_price, product.currency);
    document.getElementById("metricMax").textContent = formatPLN(analytics.max_price, product.currency);
    document.getElementById("metricAvg").textContent = formatPLN(analytics.avg_price, product.currency);
    document.getElementById("metricMedian").textContent = formatPLN(analytics.median_price, product.currency);

    const prices = visibleHistory.map(function (h) { return Number(h.price); });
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

    const lineColor = getCssVar("--chart-line") || "#4f46e5";
    const targetColor = getCssVar("--chart-target") || "#059669";
    const gridColor = getCssVar("--chart-grid") || "rgba(148,163,184,0.2)";
    const tickColor = getCssVar("--chart-tick") || "#64748b";

    chartInstance = new window.Chart(ctx, {
      type: "line",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Cena (" + (product.currency || "PLN") + ")",
            data: prices,
            borderColor: lineColor,
            backgroundColor: gradient,
            borderWidth: 2.5,
            fill: true,
            tension: 0.28,
            pointRadius: visibleHistory.length > 20 ? 2.5 : 3.5,
            pointHoverRadius: 6,
            pointBackgroundColor: lineColor,
            pointBorderColor: "#ffffff",
            pointBorderWidth: 1.4,
          },
          {
            label: "Próg alertu",
            data: targetSeries,
            borderColor: targetColor,
            borderWidth: 2,
            borderDash: [7, 5],
            fill: false,
            pointRadius: 0,
            pointHoverRadius: 0,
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
            padding: 10,
            cornerRadius: 8,
            callbacks: {
              title: function (items) {
                if (!items.length) return "";
                const idx = items[0].dataIndex;
                const entry = visibleHistory[idx];
                return entry ? formatDateTime(entry.checked_at) : items[0].label;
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
            ticks: { color: tickColor, maxRotation: 0, autoSkip: true, maxTicksLimit: 9 },
          },
          y: {
            grid: { color: gridColor },
            ticks: {
              color: tickColor,
              callback: function (value) {
                return Number(value).toLocaleString("pl-PL") + " zł";
              },
            },
          },
        },
      },
    });
  }

  /* ---------- Render Notifications Feed ---------- */
  function renderNotifications() {
    const listEl = document.getElementById("notificationsList");
    const emptyEl = document.getElementById("notificationsEmptyState");
    const countBadge = document.getElementById("notifCountBadge");

    const items = state.notifications || [];
    countBadge.textContent = String(items.length);

    if (items.length === 0) {
      listEl.innerHTML = "";
      emptyEl.style.display = "block";
      return;
    }
    emptyEl.style.display = "none";

    listEl.innerHTML = items
      .slice(0, 30)
      .map(function (n) {
        const statusLabel =
          n.status === "sent" ? "Wysłano" : n.status === "failed" ? "Błąd" : "Symulacja";
        const statusClass =
          n.status === "sent"
            ? "badge-deal"
            : n.status === "failed"
            ? "badge-failed"
            : "badge-active";

        return (
          '<article class="notif-item" data-notif-product-id="' + n.product_id + '">' +
          '<div class="notif-top">' +
          '<div class="notif-badges">' +
          '<span class="badge badge-channel">' + escapeHtml(n.channel) + "</span>" +
          '<span class="badge ' + statusClass + '">' + statusLabel + "</span>" +
          "</div>" +
          '<span class="notif-time tabular-nums">' + escapeHtml(formatShortDateTime(n.sent_at)) + "</span>" +
          "</div>" +
          '<div class="notif-product">' + escapeHtml(n.product_name || ("Produkt #" + n.product_id)) + "</div>" +
          '<div class="notif-prices tabular-nums">' +
          (n.old_price != null ? '<span class="notif-old">' + escapeHtml(formatPLN(n.old_price, "PLN")) + "</span><span>&rarr;</span>" : "") +
          '<span class="notif-new">' + escapeHtml(formatPLN(n.new_price, "PLN")) + "</span>" +
          '<span style="color:var(--text-muted);font-size:0.76rem;">(próg: ' + escapeHtml(formatPLN(n.target_price, "PLN")) + ")</span>" +
          "</div>" +
          '<p class="notif-msg">' + escapeHtml(n.message) + "</p>" +
          "</article>"
        );
      })
      .join("");
  }

  /* ---------- CSV & JSON Export / Import ---------- */
  function csvCell(val) {
    const s = String(val == null ? "" : val).replace(/"/g, '""');
    return '"' + s + '"';
  }

  function triggerDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  function downloadCsv(filename, rows) {
    const csv = "\uFEFF" + rows.map(function (r) { return r.map(csvCell).join(";"); }).join("\r\n");
    triggerDownload(new Blob([csv], { type: "text/csv;charset=utf-8;" }), filename);
  }

  function exportSelectedCsv() {
    const product = state.products.find(function (p) { return p.id === selectedProductId; });
    if (!product) return;
    const rows = [["Produkt", "Kategoria", "Sklep", "Data odczytu", "Cena", "Waluta", "Próg alertu", "Poniżej progu"]];
    product.price_history.forEach(function (h) {
      rows.push([
        product.name,
        product.category || "Elektronika",
        product.store_name,
        formatDateTime(h.checked_at),
        Number(h.price).toFixed(2).replace(".", ","),
        h.currency || "PLN",
        Number(product.target_price).toFixed(2).replace(".", ","),
        Number(h.price) <= Number(product.target_price) ? "TAK" : "NIE",
      ]);
    });
    const safeName = product.name.toLowerCase().replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "");
    downloadCsv("historia-cen-" + (safeName || "produkt") + ".csv", rows);
    showToast("Wyeksportowano CSV", "Zapisano historię cen dla: " + product.name, "success");
  }

  function exportAllCsv() {
    const rows = [["ID", "Produkt", "Kategoria", "Sklep", "URL", "Data odczytu", "Cena", "Próg alertu", "Status"]];
    state.products.forEach(function (p) {
      p.price_history.forEach(function (h) {
        rows.push([
          p.id,
          p.name,
          p.category || "Elektronika",
          p.store_name,
          p.url,
          formatDateTime(h.checked_at),
          Number(h.price).toFixed(2).replace(".", ","),
          Number(p.target_price).toFixed(2).replace(".", ","),
          p.is_active ? "Aktywny" : "Wstrzymany",
        ]);
      });
    });
    downloadCsv("monitor-cen-pelna-historia.csv", rows);
    showToast("Wyeksportowano pełny raport CSV", "Zapisano dane " + state.products.length + " produktów.", "success");
  }

  function exportJsonBackup() {
    const payload = state.products.map(function (p) {
      return {
        name: p.name,
        url: p.url,
        store_name: p.store_name,
        category: p.category || "Elektronika",
        target_price: roundPrice(p.target_price),
        currency: p.currency || "PLN",
        css_selector: p.css_selector || null,
        is_active: Boolean(p.is_active),
      };
    });
    const json = JSON.stringify(payload, null, 2);
    triggerDownload(
      new Blob([json], { type: "application/json;charset=utf-8;" }),
      "price-monitor-products.json"
    );
    showToast("Wyeksportowano backup JSON", "Zapisano " + payload.length + " produktów (kompatybilny z API /api/import/json).", "success");
  }

  function handleJsonImportFile(event) {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;

    const reader = new FileReader();
    reader.onload = function () {
      try {
        const parsed = JSON.parse(String(reader.result || ""));
        if (!Array.isArray(parsed)) {
          showToast("Nieprawidłowy plik JSON", "Plik musi zawierać tablicę obiektów produktów.", "error");
          return;
        }
        const existingKeys = {};
        state.products.forEach(function (p) {
          existingKeys[normalizeUrlKey(p.url)] = true;
        });

        let imported = 0;
        let skipped = 0;
        let invalid = 0;

        parsed.forEach(function (item) {
          if (!item || typeof item !== "object") {
            invalid++;
            return;
          }
          const name = String(item.name || "").trim();
          const store = String(item.store_name || "").trim();
          const url = String(item.url || "").trim();
          const target = Number(item.target_price);
          const category = String(item.category || "Elektronika").trim() || "Elektronika";

          if (!name || !store || !/^(https?|mock):\/\//i.test(url) || !Number.isFinite(target) || target <= 0) {
            invalid++;
            return;
          }
          const key = normalizeUrlKey(url);
          if (existingKeys[key]) {
            skipped++;
            return;
          }
          existingKeys[key] = true;

          const basePrice = extractMockPrice(url, target);
          const prices = [];
          for (let i = 6; i >= 1; i--) {
            prices.push(roundPrice(basePrice * (1 + (Math.random() * 0.08 - 0.02))));
          }
          prices.push(basePrice);

          const id = state.nextProductId++;
          state.products.unshift(
            computeProductMetrics({
              id: id,
              name: name,
              store_name: store,
              category: category,
              url: url,
              css_selector: item.css_selector ? String(item.css_selector).trim() : null,
              target_price: roundPrice(target),
              currency: String(item.currency || "PLN").trim().toUpperCase() || "PLN",
              is_active: item.is_active !== false,
              created_at: new Date().toISOString(),
              price_history: buildHistorySeries(id, prices),
            })
          );
          imported++;
        });

        saveState();
        renderAll();
        showToast(
          "Import JSON zakończony",
          "Zaimportowano: " + imported + ", pominięto duplikatów: " + skipped + (invalid ? ", odrzucono błędnych: " + invalid : "") + ".",
          imported > 0 ? "success" : "warning"
        );
      } catch (_err) {
        showToast("Błąd parsowania JSON", "Wybrany plik nie jest poprawnym dokumentem JSON.", "error");
      }
    };
    reader.readAsText(file, "utf-8");
  }

  /* ---------- Add Product Modal ---------- */
  function openModal() {
    const modal = document.getElementById("addProductModal");
    const err = document.getElementById("addFormError");
    err.textContent = "";
    err.classList.remove("visible");
    document.getElementById("addProductForm").reset();
    document.getElementById("inputCategory").value = "Elektronika";
    modal.classList.add("open");
    document.getElementById("inputName").focus();
  }

  function closeModal() {
    document.getElementById("addProductModal").classList.remove("open");
  }

  function extractMockPrice(url, targetPrice) {
    const match = url.match(/^mock:\/\/[^/]+\/(\d+(?:[.,]\d+)?)/i);
    if (match) {
      const parsed = Number(match[1].replace(",", "."));
      if (parsed > 0) return roundPrice(parsed);
    }
    return roundPrice(targetPrice * 1.07);
  }

  function handleAddProductSubmit(event) {
    event.preventDefault();
    const errEl = document.getElementById("addFormError");
    const name = document.getElementById("inputName").value.trim();
    const store = document.getElementById("inputStore").value.trim();
    const category = document.getElementById("inputCategory").value.trim() || "Elektronika";
    const url = document.getElementById("inputUrl").value.trim();
    const targetPrice = Number(document.getElementById("inputTargetPrice").value);
    const cssSelector = document.getElementById("inputCssSelector").value.trim() || null;

    if (!name || !store || !url) {
      errEl.textContent = "Wypełnij wszystkie wymagane pola (nazwa, sklep, adres URL).";
      errEl.classList.add("visible");
      return;
    }
    if (!/^(https?|mock):\/\//i.test(url)) {
      errEl.textContent = "Adres URL musi zaczynać się od http://, https:// lub mock://.";
      errEl.classList.add("visible");
      return;
    }
    if (!Number.isFinite(targetPrice) || targetPrice <= 0) {
      errEl.textContent = "Podaj poprawną cenę docelową (większą od 0).";
      errEl.classList.add("visible");
      return;
    }

    const basePrice = extractMockPrice(url, targetPrice);
    const prices = [];
    for (let i = 13; i >= 1; i--) {
      const factor = 1 + (Math.random() * 0.08 - 0.02);
      prices.push(roundPrice(basePrice * factor));
    }
    prices.push(basePrice);

    const id = state.nextProductId++;
    const newProduct = computeProductMetrics({
      id: id,
      name: name,
      store_name: store,
      category: category,
      url: url,
      css_selector: cssSelector,
      target_price: roundPrice(targetPrice),
      currency: "PLN",
      is_active: true,
      created_at: new Date().toISOString(),
      price_history: buildHistorySeries(id, prices),
    });

    state.products.unshift(newProduct);
    selectedProductId = newProduct.id;

    if (isBelowTarget(newProduct)) {
      state.notifications.unshift({
        id: state.nextNotificationId++,
        product_id: newProduct.id,
        product_name: newProduct.name,
        old_price: null,
        new_price: newProduct.current_price,
        target_price: newProduct.target_price,
        channel: "console",
        status: "simulated",
        message: "Produkt od razu spełnia warunek alertu (" + formatPLN(newProduct.current_price, "PLN") + " <= " + formatPLN(newProduct.target_price, "PLN") + ").",
        sent_at: new Date().toISOString(),
      });
    }

    saveState();
    closeModal();
    renderAll();
    showToast("Dodano produkt", newProduct.name + " (" + category + ") został dodany do monitorowania.", "success");
  }

  /* ---------- Render Orchestrator ---------- */
  function renderAll() {
    renderKPIs();
    populateDropdownFilters();
    renderStoreComparison();
    renderProductsTable();
    renderSelectedChart();
    renderNotifications();
  }

  /* ---------- Event Wiring ---------- */
  function bindEvents() {
    document.getElementById("themeToggleBtn").addEventListener("click", toggleTheme);
    document.getElementById("simulateCronBtn").addEventListener("click", runCronCycle);
    document.getElementById("schedulerRunBtn").addEventListener("click", runCronCycle);
    document.getElementById("openAddModalBtn").addEventListener("click", openModal);
    document.getElementById("closeAddModalBtn").addEventListener("click", closeModal);
    document.getElementById("cancelAddModalBtn").addEventListener("click", closeModal);
    document.getElementById("addProductForm").addEventListener("submit", handleAddProductSubmit);
    document.getElementById("exportCsvBtn").addEventListener("click", exportSelectedCsv);
    document.getElementById("exportAllCsvBtn").addEventListener("click", exportAllCsv);
    document.getElementById("exportJsonBtn").addEventListener("click", exportJsonBackup);
    document.getElementById("importJsonBtn").addEventListener("click", function () {
      document.getElementById("importJsonInput").click();
    });
    document.getElementById("importJsonInput").addEventListener("change", handleJsonImportFile);

    document.getElementById("resetDemoBtn").addEventListener("click", function () {
      state = createSeedState();
      selectedProductId = state.products[0].id;
      editingTargetId = null;
      saveState();
      renderAll();
      showToast("Przywrócono dane demo", "Wszystkie produkty, 30-dniowe wykresy i alerty zostały zresetowane.", "");
    });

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
      renderSelectedChart();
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
    tbody.addEventListener("click", function (e) {
      const actionBtn = e.target.closest("[data-action]");
      if (actionBtn) {
        e.stopPropagation();
        const action = actionBtn.getAttribute("data-action");
        const id = Number(actionBtn.getAttribute("data-id"));

        if (action === "check") {
          checkSingleProduct(id);
        } else if (action === "toggle") {
          const p = state.products.find(function (item) { return item.id === id; });
          if (p) {
            p.is_active = !p.is_active;
            saveState();
            renderAll();
            showToast(
              p.is_active ? "Wznowiono monitorowanie" : "Wstrzymano monitorowanie",
              p.name,
              ""
            );
          }
        } else if (action === "delete") {
          const p = state.products.find(function (item) { return item.id === id; });
          if (p) {
            state.products = state.products.filter(function (item) { return item.id !== id; });
            state.notifications = state.notifications.filter(function (n) { return n.product_id !== id; });
            if (selectedProductId === id) {
              selectedProductId = state.products.length ? state.products[0].id : null;
            }
            saveState();
            renderAll();
            showToast("Usunięto produkt", p.name + " został usunięty z listy.", "warning");
          }
        } else if (action === "edit-target") {
          editingTargetId = id;
          renderProductsTable();
        } else if (action === "cancel-edit") {
          editingTargetId = null;
          renderProductsTable();
        }
        return;
      }

      if (e.target.closest("[data-stop-select]")) return;

      const row = e.target.closest("tr[data-product-id]");
      if (row) {
        selectedProductId = Number(row.getAttribute("data-product-id"));
        renderProductsTable();
        renderSelectedChart();
      }
    });

    tbody.addEventListener("submit", function (e) {
      const form = e.target.closest("[data-inline-target-form]");
      if (!form) return;
      e.preventDefault();
      const id = Number(form.getAttribute("data-inline-target-form"));
      const input = form.querySelector(".inline-edit-input");
      const nextVal = Number(input.value);
      if (!Number.isFinite(nextVal) || nextVal <= 0) {
        showToast("Nieprawidłowa kwota", "Próg alertu musi być większy od 0.", "error");
        return;
      }
      const p = state.products.find(function (item) { return item.id === id; });
      if (p) {
        const wasBelow = isBelowTarget(p);
        p.target_price = roundPrice(nextVal);
        editingTargetId = null;
        if (!wasBelow && p.is_active && isBelowTarget(p)) {
          state.notifications.unshift({
            id: state.nextNotificationId++,
            product_id: p.id,
            product_name: p.name,
            old_price: p.current_price,
            new_price: p.current_price,
            target_price: p.target_price,
            channel: "console",
            status: "simulated",
            message: "Po zmianie progu na " + formatPLN(p.target_price, p.currency) + " aktualna cena (" + formatPLN(p.current_price, p.currency) + ") spełnia warunek okazji!",
            sent_at: new Date().toISOString(),
          });
        }
        saveState();
        renderAll();
        showToast("Zaktualizowano próg alertu", p.name + " → " + formatPLN(p.target_price, p.currency), "success");
      }
    });

    document.getElementById("notificationsList").addEventListener("click", function (e) {
      const item = e.target.closest("[data-notif-product-id]");
      if (!item) return;
      const id = Number(item.getAttribute("data-notif-product-id"));
      if (state.products.some(function (p) { return p.id === id; })) {
        selectedProductId = id;
        renderProductsTable();
        renderSelectedChart();
      }
    });

    window.addEventListener("resize", function () {
      if (typeof window.Chart === "undefined") {
        renderSelectedChart();
      }
    });
  }

  /* ---------- Bootstrap ---------- */
  function init() {
    initTheme();
    state = loadState();
    if (state.products.length > 0) {
      selectedProductId = state.products[0].id;
    }
    bindEvents();
    renderAll();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
