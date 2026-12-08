(function () {
  const STATUS_LABELS = {
    ok: "OK",
    warning: "Atenção",
    critical: "Crítico",
  };

  const PATTERN_LABELS = {
    daily: "Cron diário",
    weekday: "Dias úteis",
    burst: "Sob demanda",
  };

  const OS_LABELS = {
    UBUNTU: "Ubuntu",
    LINUX: "Linux",
    WINDOWS: "Windows",
    MACOS: "macOS",
    MACOS_LARGE: "macOS Large",
    WINDOWS_LARGE: "Windows Large",
  };

  const RUNS_PER_PAGE = 50;

  const RUN_CATEGORY_LABELS = {
    development: "Development",
    production: "Produção",
    pr: "PR/typecheck",
    cron: "Cron",
    manual: "Manual",
    other: "Outro",
  };

  const RUN_STATUS_LABELS = {
    queued: "Na fila",
    in_progress: "Em execução",
    completed: "Concluído",
    requested: "Solicitado",
    waiting: "Aguardando",
    pending: "Pendente",
  };

  const RUN_CONCLUSION_LABELS = {
    action_required: "Ação necessária",
    cancelled: "Cancelado",
    failure: "Falhou",
    neutral: "Neutro",
    skipped: "Ignorado",
    stale: "Obsoleto",
    success: "Sucesso",
    timed_out: "Expirou",
    startup_failure: "Falha na inicialização",
  };

  const runsState = {
    data: [],
    page: 1,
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
    products: document.getElementById("products"),
    repos: document.getElementById("repos"),
    daily: document.getElementById("daily"),
    breakdown: document.getElementById("breakdown"),
    workflowRunsMeta: document.getElementById("workflow-runs-meta"),
    workflowRunsBody: document.getElementById("workflow-runs-body"),
    workflowRunsMessage: document.getElementById("workflow-runs-message"),
    workflowRepositoryFilter: document.getElementById("workflow-repository-filter"),
    workflowBranchFilter: document.getElementById("workflow-branch-filter"),
    workflowEventFilter: document.getElementById("workflow-event-filter"),
    workflowStatusFilter: document.getElementById("workflow-status-filter"),
    workflowPagination: document.getElementById("workflow-pagination"),
    workflowPagePrevious: document.getElementById("workflow-page-previous"),
    workflowPageNext: document.getElementById("workflow-page-next"),
    workflowPageLabel: document.getElementById("workflow-page-label"),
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

  function renderBarList(listEl, rows, getValue, formatRight, options) {
    listEl.innerHTML = "";
    if (!rows.length) {
      renderEmpty(listEl, "Sem dados ainda");
      return;
    }
    const max = Math.max(...rows.map(getValue), 1e-9);
    const hrefOf = options && options.hrefOf;
    const badgeOf = options && options.badgeOf;
    for (const row of rows) {
      const value = getValue(row);
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.className = "os";
      if (hrefOf && hrefOf(row)) {
        const a = document.createElement("a");
        a.href = hrefOf(row);
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = row.label;
        label.appendChild(a);
      } else {
        label.textContent = row.label;
      }
      if (badgeOf && badgeOf(row)) {
        const badge = document.createElement("span");
        badge.className = "pattern";
        badge.dataset.pattern = row.pattern || "";
        badge.textContent = badgeOf(row);
        label.appendChild(badge);
      }
      const track = document.createElement("span");
      track.className = "mini-track";
      const fill = document.createElement("span");
      fill.className = "mini-fill";
      fill.style.width = `${(value / max) * 100}%`;
      track.appendChild(fill);
      const mins = document.createElement("span");
      mins.className = "mins";
      mins.textContent = formatRight(row);
      li.appendChild(label);
      li.appendChild(track);
      li.appendChild(mins);
      listEl.appendChild(li);
    }
  }

  function formatTimeUtc(iso) {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    return new Intl.DateTimeFormat("pt-BR", {
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "UTC",
    }).format(d);
  }

  function dayRepositories(day) {
    if (Array.isArray(day.repositories) && day.repositories.length) {
      return day.repositories.map((r) => ({
        repository: r.repository || "(sem repositório)",
        minutes: Number(r.minutes) || 0,
        percent: Number(r.percent) || 0,
        htmlUrl: r.htmlUrl || "",
        sku: r.sku || "",
        recordedAt: r.recordedAt || "",
      }));
    }
    return Object.entries(day.byRepository || {})
      .map(([repository, minutes]) => ({
        repository,
        minutes: Number(minutes) || 0,
        percent: 0,
        htmlUrl: "",
        sku: "",
        recordedAt: "",
      }))
      .sort((a, b) => b.minutes - a.minutes);
  }

  function renderDaily(listEl, days, org) {
    listEl.innerHTML = "";
    if (!days.length) {
      const empty = document.createElement("p");
      empty.className = "breakdown-empty";
      empty.textContent = "Sem dados ainda";
      listEl.appendChild(empty);
      return;
    }
    const ordered = days.slice().sort((a, b) =>
      String(b.date || "").localeCompare(String(a.date || ""))
    );
    const max = Math.max(...ordered.map((d) => Number(d.minutes) || 0), 1);
    const peak = Math.max(...ordered.map((d) => Number(d.minutes) || 0));
    const weekdayPt = {
      Mon: "seg",
      Tue: "ter",
      Wed: "qua",
      Thu: "qui",
      Fri: "sex",
      Sat: "sáb",
      Sun: "dom",
    };
    for (const day of ordered) {
      const minutes = Number(day.minutes) || 0;
      const dateLabel = formatDay(day.date).slice(0, 5);
      const wk = weekdayPt[day.weekday] || day.weekday || "";
      const repos = dayRepositories(day);
      const details = document.createElement("details");
      details.className = "daily-item";
      if (minutes === peak) details.open = true;

      const summary = document.createElement("summary");
      const dateEl = document.createElement("span");
      dateEl.className = "daily-date";
      dateEl.appendChild(document.createTextNode(`${dateLabel} `));
      const wkEl = document.createElement("em");
      wkEl.textContent = wk;
      dateEl.appendChild(wkEl);

      const track = document.createElement("span");
      track.className = "mini-track";
      const fill = document.createElement("span");
      fill.className = "mini-fill";
      fill.style.width = `${(minutes / max) * 100}%`;
      track.appendChild(fill);

      const mins = document.createElement("span");
      mins.className = "mins";
      mins.textContent = `${formatNumber(minutes)} min`;

      const hint = document.createElement("span");
      hint.className = "daily-hint";
      const top = repos[0];
      const extra = Math.max(repos.length - 1, 0);
      if (top) {
        hint.textContent =
          extra > 0
            ? `${top.repository} ${formatNumber(top.minutes)} · +${extra}`
            : `${top.repository} ${formatNumber(top.minutes)}`;
      }

      const chevron = document.createElement("span");
      chevron.className = "daily-chevron";
      chevron.setAttribute("aria-hidden", "true");

      summary.appendChild(dateEl);
      summary.appendChild(track);
      summary.appendChild(mins);
      summary.appendChild(hint);
      summary.appendChild(chevron);

      const body = document.createElement("ul");
      body.className = "daily-repos";
      const repoMax = Math.max(...repos.map((r) => r.minutes), 1);
      for (const repo of repos) {
        const li = document.createElement("li");
        const name = document.createElement("span");
        name.className = "os";
        const href =
          repo.htmlUrl ||
          (org && repo.repository !== "(sem repositório)"
            ? `https://github.com/${org}/${repo.repository}/actions`
            : "");
        if (href) {
          const a = document.createElement("a");
          a.href = href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = repo.repository;
          name.appendChild(a);
        } else {
          name.textContent = repo.repository;
        }
        const meta = document.createElement("span");
        meta.className = "daily-repo-meta";
        const parts = [];
        if (repo.sku) parts.push(repo.sku);
        if (repo.recordedAt) parts.push(`${formatTimeUtc(repo.recordedAt)} UTC`);
        meta.textContent = parts.join(" · ");
        if (parts.length) name.appendChild(meta);

        const repoTrack = document.createElement("span");
        repoTrack.className = "mini-track";
        const repoFill = document.createElement("span");
        repoFill.className = "mini-fill";
        repoFill.style.width = `${(repo.minutes / repoMax) * 100}%`;
        repoTrack.appendChild(repoFill);

        const repoMins = document.createElement("span");
        repoMins.className = "mins";
        repoMins.textContent = repo.percent
          ? `${formatNumber(repo.minutes)} min · ${formatPercent(repo.percent)}`
          : `${formatNumber(repo.minutes)} min`;

        li.appendChild(name);
        li.appendChild(repoTrack);
        li.appendChild(repoMins);
        body.appendChild(li);
      }

      details.appendChild(summary);
      details.appendChild(body);
      listEl.appendChild(details);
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

    const products = Array.isArray(data.productsBySpend)
      ? data.productsBySpend
      : [];
    renderBarList(
      els.products,
      products.map((p) => ({
        label: p.product || "Outro",
        netAmountUsd: Number(p.netAmountUsd) || 0,
      })),
      (row) => row.netAmountUsd,
      (row) => formatUsd(row.netAmountUsd)
    );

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
        percent: Number(r.percent) || 0,
        htmlUrl: r.htmlUrl || "",
        pattern: r.pattern || "",
      })),
      (row) => row.minutes,
      (row) =>
        row.percent
          ? `${formatNumber(row.minutes)} min · ${formatPercent(row.percent)}`
          : `${formatNumber(row.minutes)} min`,
      {
        hrefOf: (row) => row.htmlUrl,
        badgeOf: (row) => PATTERN_LABELS[row.pattern] || "",
      }
    );

    renderDaily(
      els.daily,
      Array.isArray(data.dailyMinutes) ? data.dailyMinutes : [],
      org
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

  function isValidTimestamp(value) {
    return (
      typeof value === "string" &&
      value.endsWith("Z") &&
      !Number.isNaN(new Date(value).getTime())
    );
  }

  function isNullableString(value) {
    return value === null || typeof value === "string";
  }

  function isNullableNonNegativeInteger(value) {
    return value === null || (Number.isInteger(value) && value >= 0);
  }

  function isWorkflowRun(run) {
    return (
      run &&
      typeof run === "object" &&
      Number.isInteger(run.id) &&
      typeof run.repository === "string" &&
      run.repository.trim() &&
      typeof run.workflowName === "string" &&
      run.workflowName.trim() &&
      typeof run.displayTitle === "string" &&
      run.displayTitle.trim() &&
      isNullableString(run.headSha) &&
      isNullableString(run.headBranch) &&
      typeof run.event === "string" &&
      run.event.trim() &&
      typeof run.category === "string" &&
      run.category.trim() &&
      typeof run.status === "string" &&
      run.status.trim() &&
      isNullableString(run.conclusion) &&
      isValidTimestamp(run.createdAt) &&
      (run.startedAt === null || isValidTimestamp(run.startedAt)) &&
      (run.updatedAt === null || isValidTimestamp(run.updatedAt)) &&
      isNullableNonNegativeInteger(run.activeDurationSeconds) &&
      isNullableNonNegativeInteger(run.billingMinutes) &&
      typeof run.jobsStatus === "string" &&
      run.jobsStatus.trim() &&
      typeof run.htmlUrl === "string" &&
      run.htmlUrl.trim()
    );
  }

  function isWorkflowRunsPayload(data) {
    return (
      data &&
      typeof data === "object" &&
      data.schemaVersion === 1 &&
      isValidTimestamp(data.fetchedAt) &&
      typeof data.organization === "string" &&
      data.organization.trim() &&
      data.retention &&
      typeof data.retention === "object" &&
      Number.isInteger(data.retention.maxRunsPerRepository) &&
      isValidTimestamp(data.retention.startedAfter) &&
      Array.isArray(data.repositories) &&
      data.repositories.every(
        (repository) => typeof repository === "string" && repository.trim()
      ) &&
      Array.isArray(data.runs) &&
      data.runs.every(isWorkflowRun)
    );
  }

  function workflowRunSort(a, b) {
    const aStarted = a.startedAt ? new Date(a.startedAt).getTime() : null;
    const bStarted = b.startedAt ? new Date(b.startedAt).getTime() : null;
    if (aStarted !== null && bStarted !== null) return bStarted - aStarted;
    if (aStarted !== null) return -1;
    if (bStarted !== null) return 1;
    return new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
  }

  function clearWorkflowRunOptions(select, label, options) {
    const selected = select.value;
    select.textContent = "";
    const allOption = document.createElement("option");
    allOption.value = "";
    allOption.textContent = label;
    select.appendChild(allOption);
    for (const option of options) {
      const item = document.createElement("option");
      item.value = option.value;
      item.textContent = option.label;
      select.appendChild(item);
    }
    select.value = options.some((option) => option.value === selected)
      ? selected
      : "";
  }

  function workflowStatusText(run) {
    const status = RUN_STATUS_LABELS[run.status] || run.status;
    if (!run.conclusion) return status;
    return `${status} · ${RUN_CONCLUSION_LABELS[run.conclusion] || run.conclusion}`;
  }

  function workflowStatusTone(run) {
    if (run.status === "completed" && run.conclusion === "success") {
      return "success";
    }
    if (
      ["failure", "cancelled", "timed_out", "startup_failure"].includes(
        run.conclusion
      )
    ) {
      return "failure";
    }
    if (["queued", "in_progress", "requested", "waiting", "pending"].includes(run.status)) {
      return "warning";
    }
    return "";
  }

  function formatDuration(seconds) {
    if (seconds === null) return "Indisponível";
    const minutes = Math.floor(seconds / 60);
    const remainder = seconds % 60;
    if (minutes === 0) return `${remainder} s`;
    if (remainder === 0) return `${minutes} min`;
    return `${minutes} min ${remainder} s`;
  }

  function formatBillingMinutes(run) {
    if (run.billingMinutes === null) return "Indisponível";
    const label = `${formatNumber(run.billingMinutes)} min`;
    return run.jobsStatus === "partial" ? `${label} (estimado)` : label;
  }

  function safeWorkflowRunUrl(value) {
    try {
      const url = new URL(value);
      return url.protocol === "https:" && url.hostname === "github.com" ? url.href : "";
    } catch (_) {
      return "";
    }
  }

  function appendWorkflowRunState(message) {
    els.workflowRunsBody.textContent = "";
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 8;
    cell.textContent = message;
    row.appendChild(cell);
    els.workflowRunsBody.appendChild(row);
  }

  function filteredWorkflowRuns() {
    const repository = els.workflowRepositoryFilter.value;
    const branch = els.workflowBranchFilter.value;
    const event = els.workflowEventFilter.value;
    const status = els.workflowStatusFilter.value;
    return runsState.data.filter(
      (run) =>
        (!repository || run.repository === repository) &&
        (!branch || (run.headBranch || "__none__") === branch) &&
        (!event || run.event === event) &&
        (!status || run.status === status)
    );
  }

  function renderWorkflowRuns() {
    const runs = filteredWorkflowRuns();
    const totalPages = Math.max(Math.ceil(runs.length / RUNS_PER_PAGE), 1);
    runsState.page = Math.min(runsState.page, totalPages);
    const start = (runsState.page - 1) * RUNS_PER_PAGE;
    const pageRuns = runs.slice(start, start + RUNS_PER_PAGE);
    els.workflowRunsBody.textContent = "";

    if (!runs.length) {
      const message = runsState.data.length
        ? "Nenhuma execução corresponde aos filtros."
        : "Nenhuma execução dentro da retenção.";
      appendWorkflowRunState(message);
      els.workflowRunsMessage.textContent = message;
      els.workflowPagination.hidden = true;
      return;
    }

    for (const run of pageRuns) {
      const row = document.createElement("tr");
      const repository = document.createElement("td");
      repository.textContent = run.repository;

      const workflow = document.createElement("td");
      workflow.textContent = run.workflowName;

      const title = document.createElement("td");
      const titleText = document.createElement("span");
      titleText.className = "workflow-run-title";
      const url = safeWorkflowRunUrl(run.htmlUrl);
      if (url) {
        const link = document.createElement("a");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = run.displayTitle;
        titleText.appendChild(link);
      } else {
        titleText.textContent = run.displayTitle;
      }
      title.appendChild(titleText);
      if (run.headSha) {
        const sha = document.createElement("span");
        sha.className = "workflow-run-sha";
        sha.textContent = run.headSha.slice(0, 12);
        title.appendChild(sha);
      }

      const branch = document.createElement("td");
      branch.textContent = run.headBranch || "Indisponível";

      const event = document.createElement("td");
      const eventName = document.createElement("span");
      eventName.textContent = run.event;
      event.appendChild(eventName);
      const category = document.createElement("span");
      category.className = "workflow-category";
      category.dataset.category = run.category;
      category.textContent = RUN_CATEGORY_LABELS[run.category] || run.category;
      event.appendChild(category);

      const status = document.createElement("td");
      const statusBadge = document.createElement("span");
      statusBadge.className = "workflow-status";
      const tone = workflowStatusTone(run);
      if (tone) statusBadge.dataset.tone = tone;
      statusBadge.textContent = workflowStatusText(run);
      status.appendChild(statusBadge);

      const duration = document.createElement("td");
      duration.textContent = formatDuration(run.activeDurationSeconds);
      const billing = document.createElement("td");
      billing.textContent = formatBillingMinutes(run);

      row.append(
        repository,
        workflow,
        title,
        branch,
        event,
        status,
        duration,
        billing
      );
      els.workflowRunsBody.appendChild(row);
    }

    els.workflowRunsMessage.textContent = "";
    els.workflowPagination.hidden = false;
    els.workflowPageLabel.textContent = `Página ${runsState.page} de ${totalPages}`;
    els.workflowPagePrevious.disabled = runsState.page === 1;
    els.workflowPageNext.disabled = runsState.page === totalPages;
  }

  function populateWorkflowRunFilters() {
    const unique = (items) => [...new Set(items)].sort((a, b) => a.localeCompare(b, "pt-BR"));
    clearWorkflowRunOptions(
      els.workflowRepositoryFilter,
      "Todos",
      unique(runsState.data.map((run) => run.repository)).map((value) => ({ value, label: value }))
    );
    clearWorkflowRunOptions(
      els.workflowBranchFilter,
      "Todas",
      unique(runsState.data.map((run) => run.headBranch || "__none__")).map((value) => ({
        value,
        label: value === "__none__" ? "Sem branch" : value,
      }))
    );
    clearWorkflowRunOptions(
      els.workflowEventFilter,
      "Todos",
      unique(runsState.data.map((run) => run.event)).map((value) => ({ value, label: value }))
    );
    clearWorkflowRunOptions(
      els.workflowStatusFilter,
      "Todos",
      unique(runsState.data.map((run) => run.status)).map((value) => ({
        value,
        label: RUN_STATUS_LABELS[value] || value,
      }))
    );
  }

  function setWorkflowRunFiltersDisabled(disabled) {
    for (const select of [
      els.workflowRepositoryFilter,
      els.workflowBranchFilter,
      els.workflowEventFilter,
      els.workflowStatusFilter,
    ]) {
      select.disabled = disabled;
    }
  }

  function renderWorkflowRunsUnavailable() {
    runsState.data = [];
    runsState.page = 1;
    els.workflowRunsMeta.textContent = "Execuções indisponíveis";
    els.workflowRunsMessage.textContent =
      "Não foi possível carregar as execuções de workflows.";
    appendWorkflowRunState(els.workflowRunsMessage.textContent);
    els.workflowPagination.hidden = true;
    setWorkflowRunFiltersDisabled(true);
  }

  function renderWorkflowRunsData(data) {
    runsState.data = data.runs.slice().sort(workflowRunSort);
    runsState.page = 1;
    els.workflowRunsMeta.textContent = `Última sincronização: ${formatDate(
      data.fetchedAt
    )} · ${formatNumber(runsState.data.length)} execuções · ${data.organization}`;
    setWorkflowRunFiltersDisabled(false);
    populateWorkflowRunFilters();
    renderWorkflowRuns();
  }

  async function loadWorkflowRuns(cacheKey) {
    try {
      const res = await fetch(`data/workflow-runs.json?t=${cacheKey}`, {
        cache: "no-store",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (!isWorkflowRunsPayload(data)) throw new Error("Contrato inválido");
      renderWorkflowRunsData(data);
    } catch (_) {
      renderWorkflowRunsUnavailable();
    }
  }

  async function loadUsage(cacheKey) {
    try {
      const res = await fetch(`data/usage.json?t=${cacheKey}`, {
        cache: "no-store",
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      render(data);
    } catch (err) {
      els.metaLine.textContent = `Falha ao carregar dados: ${err.message}`;
      els.statusPill.dataset.status = "critical";
      els.statusLabel.textContent = "Erro";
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

  async function loadDashboard() {
    els.btnRefresh.disabled = true;
    const cacheKey = Date.now();
    try {
      await Promise.all([loadUsage(cacheKey), loadWorkflowRuns(cacheKey)]);
    } finally {
      els.btnRefresh.disabled = false;
    }
  }

  function resetWorkflowRunPage() {
    runsState.page = 1;
    renderWorkflowRuns();
  }

  els.btnRefresh.addEventListener("click", loadDashboard);
  for (const select of [
    els.workflowRepositoryFilter,
    els.workflowBranchFilter,
    els.workflowEventFilter,
    els.workflowStatusFilter,
  ]) {
    select.addEventListener("change", resetWorkflowRunPage);
  }
  els.workflowPagePrevious.addEventListener("click", () => {
    if (runsState.page > 1) {
      runsState.page -= 1;
      renderWorkflowRuns();
    }
  });
  els.workflowPageNext.addEventListener("click", () => {
    const totalPages = Math.ceil(filteredWorkflowRuns().length / RUNS_PER_PAGE);
    if (runsState.page < totalPages) {
      runsState.page += 1;
      renderWorkflowRuns();
    }
  });
  loadDashboard();
})();
