(function () {
  const STATUS_LABELS = {
    ok: "OK",
    warning: "Atenção",
    critical: "Crítico",
  };

  const OS_LABELS = {
    UBUNTU: "Ubuntu",
    LINUX: "Linux",
    WINDOWS: "Windows",
    MACOS: "macOS",
    MACOS_LARGE: "macOS Large",
    WINDOWS_LARGE: "Windows Large",
  };

  const els = {
    statusPill: document.getElementById("status-pill"),
    statusLabel: document.getElementById("status-label"),
    metaLine: document.getElementById("meta-line"),
    used: document.getElementById("used"),
    included: document.getElementById("included"),
    remaining: document.getElementById("remaining"),
    percent: document.getElementById("percent"),
    paid: document.getElementById("paid"),
    paidUnit: document.getElementById("paid-unit"),
    resetDate: document.getElementById("reset-date"),
    resetUnit: document.getElementById("reset-unit"),
    paceText: document.getElementById("pace-text"),
    barUsed: document.getElementById("bar-used"),
    barExpected: document.getElementById("bar-expected"),
    barUsedLabel: document.getElementById("bar-used-label"),
    barExpectedLabel: document.getElementById("bar-expected-label"),
    services: document.getElementById("services"),
    repos: document.getElementById("repos"),
    breakdown: document.getElementById("breakdown"),
    btnRefresh: document.getElementById("btn-refresh"),
    btnSync: document.getElementById("btn-sync"),
  };

  function formatNumber(n) {
    return new Intl.NumberFormat("pt-BR").format(Math.round(n));
  }

  function formatDecimal(n, digits = 2) {
    return new Intl.NumberFormat("pt-BR", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(Number(n) || 0);
  }

  function formatPercent(n) {
    return `${Number(n).toFixed(1)}%`;
  }

  function formatUsd(n) {
    return `US$ ${formatDecimal(n, 2)}`;
  }

  function formatDate(iso) {
    if (!iso) return "ainda não sincronizado";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat("pt-BR", {
      dateStyle: "short",
      timeStyle: "short",
    }).format(d);
  }

  function formatDay(isoOrDate) {
    if (!isoOrDate) return "—";
    const d = new Date(
      isoOrDate.length <= 10 ? `${isoOrDate}T00:00:00Z` : isoOrDate
    );
    if (Number.isNaN(d.getTime())) return isoOrDate;
    return new Intl.DateTimeFormat("pt-BR", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      timeZone: "UTC",
    }).format(d);
  }

  function computePace(percentUsed, now = new Date()) {
    const day = now.getUTCDate();
    const daysInMonth = new Date(
      Date.UTC(now.getUTCFullYear(), now.getUTCMonth() + 1, 0)
    ).getUTCDate();
    const expectedPercent = (day / daysInMonth) * 100;
    let status = "ok";

    if (percentUsed >= 90 || percentUsed > expectedPercent * 1.5) {
      status = "critical";
    } else if (percentUsed > expectedPercent * 1.2) {
      status = "warning";
    }

    return { day, daysInMonth, expectedPercent, status };
  }

  function computePeriod(now = new Date()) {
    const y = now.getUTCFullYear();
    const m = now.getUTCMonth();
    const daysInMonth = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
    const start = new Date(Date.UTC(y, m, 1));
    const end = new Date(Date.UTC(y, m, daysInMonth));
    const resetsAt = new Date(Date.UTC(y, m + 1, 1));
    const today = new Date(Date.UTC(y, m, now.getUTCDate()));
    const daysUntilReset = Math.max(
      Math.round((resetsAt - today) / 86400000),
      0
    );
    return {
      start: start.toISOString().slice(0, 10),
      end: end.toISOString().slice(0, 10),
      resetsAt: resetsAt.toISOString(),
      daysUntilReset,
    };
  }

  function renderEmpty(listEl, message) {
    listEl.innerHTML = "";
    const li = document.createElement("li");
    li.className = "breakdown-empty";
    li.textContent = message;
    listEl.appendChild(li);
  }

  function renderBarList(listEl, rows, getValue, formatRight) {
    listEl.innerHTML = "";
    if (!rows.length) {
      renderEmpty(listEl, "Sem dados ainda");
      return;
    }
    const max = Math.max(...rows.map(getValue), 1e-9);
    for (const row of rows) {
      const value = getValue(row);
      const li = document.createElement("li");
      li.innerHTML = `
        <span class="os">${row.label}</span>
        <span class="mini-track"><span class="mini-fill" style="width:${
          (value / max) * 100
        }%"></span></span>
        <span class="mins">${formatRight(row)}</span>
      `;
      listEl.appendChild(li);
    }
  }

  function unitHint(unitType, quantity) {
    const u = (unitType || "").toLowerCase();
    if (u.includes("minute")) return `${formatNumber(quantity)} min`;
    if (u.includes("gigabyte")) return `${formatDecimal(quantity, 2)} GB·h`;
    if (u.includes("ai")) return `${formatNumber(quantity)} AI`;
    if (u.includes("user")) return `${formatDecimal(quantity, 2)} user·mês`;
    return formatDecimal(quantity, 2);
  }

  function render(data) {
    const included = Number(data.includedMinutes) || 0;
    const used = Number(data.totalMinutesUsed) || 0;
    const remaining =
      data.remainingMinutes != null
        ? Number(data.remainingMinutes)
        : Math.max(included - used, 0);
    const percentUsed =
      data.percentUsed != null
        ? Number(data.percentUsed)
        : included > 0
          ? (used / included) * 100
          : 0;
    const paid = Number(data.totalPaidMinutesUsed) || 0;
    const netUsd = Number(data.netAmountUsd);
    const totalSpend = Number(data.totalSpendUsd);
    const period = data.period || computePeriod();

    const pace =
      data.pace && data.pace.status ? data.pace : computePace(percentUsed);

    const status = pace.status || "ok";

    els.statusPill.dataset.status = status;
    els.statusLabel.textContent = STATUS_LABELS[status] || status.toUpperCase();

    const org = data.org || "—";
    const placeholder = data.placeholder
      ? " (placeholder — rode o workflow)"
      : "";
    const spendHint =
      Number.isFinite(totalSpend) && totalSpend > 0
        ? ` · gasto total ~${formatUsd(totalSpend)}`
        : "";
    els.metaLine.textContent = `Org ${org} · sincronizado em ${formatDate(
      data.fetchedAt
    )}${spendHint}${placeholder}`;

    els.used.textContent = formatNumber(used);
    els.included.textContent = formatNumber(included);
    els.remaining.textContent = formatNumber(remaining);
    els.percent.textContent = formatPercent(percentUsed);
    els.paid.textContent = formatNumber(paid);
    if (Number.isFinite(netUsd) && netUsd > 0) {
      els.paidUnit.textContent = `min · ~${formatUsd(netUsd)} Actions`;
    } else {
      els.paidUnit.textContent = "minutos cobrados no período";
    }

    els.resetDate.textContent = formatDay(period.resetsAt);
    const daysLeft = Number(period.daysUntilReset);
    if (Number.isFinite(daysLeft)) {
      els.resetUnit.textContent =
        daysLeft === 0
          ? "hoje (00:00 UTC) · ciclo mensal"
          : daysLeft === 1
            ? "amanhã (00:00 UTC) · ciclo mensal"
            : `em ${daysLeft} dias (00:00 UTC)`;
    } else {
      els.resetUnit.textContent = "ciclo mensal (UTC)";
    }

    const expected = Number(pace.expectedPercent) || 0;
    const periodLabel =
      period.start && period.end
        ? `${formatDay(period.start)} – ${formatDay(period.end)}`
        : `Dia ${pace.day} de ${pace.daysInMonth}`;
    els.paceText.textContent = `${periodLabel} · esperado ~${formatPercent(
      expected
    )} · real ${formatPercent(percentUsed)}`;

    const usedWidth = Math.min(percentUsed, 100);
    const expectedWidth = Math.min(expected, 100);
    els.barUsed.style.width = `${usedWidth}%`;
    els.barExpected.style.width = `${expectedWidth}%`;
    els.barUsedLabel.textContent = formatPercent(percentUsed);
    els.barExpectedLabel.textContent = formatPercent(expected);

    if (status === "critical") {
      els.barUsed.style.background =
        "linear-gradient(90deg, #c44a52, var(--critical))";
    } else if (status === "warning") {
      els.barUsed.style.background =
        "linear-gradient(90deg, #c9a03a, var(--warn))";
    } else {
      els.barUsed.style.background = "";
    }

    const services = Array.isArray(data.servicesBySpend)
      ? data.servicesBySpend
      : [];
    renderBarList(
      els.services,
      services.map((s) => ({
        label: s.label || `${s.product} · ${s.sku}`,
        netAmountUsd: Number(s.netAmountUsd) || 0,
        quantity: Number(s.quantity) || 0,
        unitType: s.unitType || "",
      })),
      (row) => Math.max(row.netAmountUsd, row.quantity * 1e-9),
      (row) =>
        `${formatUsd(row.netAmountUsd)} · ${unitHint(row.unitType, row.quantity)}`
    );

    const repos = Array.isArray(data.topRepositories)
      ? data.topRepositories
      : [];
    renderBarList(
      els.repos,
      repos.map((r) => ({
        label: r.repository || "(sem repositório)",
        minutes: Number(r.minutes) || 0,
      })),
      (row) => row.minutes,
      (row) => `${formatNumber(row.minutes)} min`
    );

    const breakdown = data.minutesUsedBreakdown || {};
    const entries = Object.entries(breakdown)
      .filter(([, v]) => Number(v) > 0)
      .sort((a, b) => Number(b[1]) - Number(a[1]));
    renderBarList(
      els.breakdown,
      entries.map(([key, value]) => ({
        label: OS_LABELS[key] || key,
        minutes: Number(value) || 0,
      })),
      (row) => row.minutes,
      (row) => `${formatNumber(row.minutes)} min`
    );
  }

  async function loadUsage() {
    els.btnRefresh.disabled = true;
    try {
      const res = await fetch(`data/usage.json?t=${Date.now()}`, {
        cache: "no-store",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      render(data);
    } catch (err) {
      els.metaLine.textContent = `Falha ao carregar dados: ${err.message}`;
      els.statusPill.dataset.status = "critical";
      els.statusLabel.textContent = "Erro";
    } finally {
      els.btnRefresh.disabled = false;
    }
  }

  function setupSyncLink() {
    const { hostname, pathname } = window.location;
    if (hostname.endsWith("github.io")) {
      const user = hostname.replace(/\.github\.io$/, "");
      const parts = pathname.split("/").filter(Boolean);
      const repo = parts[0] || user;
      els.btnSync.href = `https://github.com/${user}/${repo}/actions/workflows/update-and-deploy.yml`;
      return;
    }
    els.btnSync.href = "https://github.com/settings/pages";
    els.btnSync.title =
      "Configure SYNC_WORKFLOW_URL ou publique no GitHub Pages para o link correto";
  }

  const syncOverride = document.body.dataset.syncWorkflowUrl;
  if (syncOverride) {
    els.btnSync.href = syncOverride;
  } else {
    setupSyncLink();
  }

  els.btnRefresh.addEventListener("click", loadUsage);
  loadUsage();
})();
