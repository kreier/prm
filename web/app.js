const state = {
  dataset: null,
  demoDatasetBytes: 0,
  demoDirtyCount: 0,
  writable: false,
  mode: "synthetic_demo",
  filter: "all",
  query: "",
  selectedNodeId: null,
  graphSort: "interactions",
  graphSourceFilter: "",
  graphEmailFilter: "",
  lastStats: null,
  interactionFullMode: false,
  interactionContext: null,
  editingContactId: null,
  iphoneOverrides: new Map(),
  statusOverrides: new Map(),
};

function applyTheme(theme) {
  const root = document.documentElement;
  root.setAttribute("data-theme", theme);
  const btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
  }
}

function initTheme() {
  let saved = null;
  try {
    saved = window.localStorage.getItem("prm-theme");
  } catch {
    saved = null;
  }
  const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  applyTheme(saved === "dark" || saved === "light" ? saved : (prefersDark ? "dark" : "light"));

  const btn = document.getElementById("theme-toggle");
  if (btn) {
    btn.addEventListener("click", () => {
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        window.localStorage.setItem("prm-theme", next);
      } catch {
        // ignore storage errors
      }
    });
  }
}

function formatBytes(bytes) {
  const val = Number(bytes || 0);
  if (val < 1024) return `${val} B`;
  if (val < 1024 * 1024) return `${(val / 1024).toFixed(1)} KB`;
  if (val < 1024 * 1024 * 1024) return `${(val / (1024 * 1024)).toFixed(2)} MB`;
  return `${(val / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(message, isError = false) {
  const el = document.getElementById("sync-status-toast");
  if (!el) return;
  el.textContent = message;
  el.className = isError ? "toast error" : "toast";
  el.hidden = false;
}

async function fetchJson(url, options) {
  const res = await fetch(url, options);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} for ${url}`);
  }
  return res.json();
}

async function loadDataset() {
  const banner = document.getElementById("mode-banner");
  const modeNote = document.getElementById("curation-mode-note");
  const candidates = ["/api/dataset", "./data/demo-dataset.json", "../examples/curated/demo-dataset.json"];

  let metaMode = "synthetic_demo";
  try {
    const meta = await fetchJson("/api/meta");
    metaMode = meta.mode || "synthetic_demo";
    state.writable = Boolean(meta.writable);
  } catch {
    metaMode = "synthetic_demo";
    state.writable = false;
  }

  for (const url of candidates) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) continue;
      const rawText = await res.text();
      const data = JSON.parse(rawText);
      const effectiveMode = metaMode === "local_private" ? "local_private" : (data.dataset_mode || "synthetic_demo");
      state.mode = effectiveMode;
      state.demoDatasetBytes = effectiveMode === "local_private" ? 0 : new TextEncoder().encode(rawText).length;
      if (effectiveMode === "local_private") {
        banner.textContent = "Local Private Data (127.0.0.1 only)";
        banner.className = "mode-banner local";
        if (modeNote) {
          modeNote.innerHTML =
            "Connected to local private workspace. Changes to <strong>Status</strong> and <strong>iPhone Opt-In</strong> save directly to <code>data/state/curation-decisions.json</code> (gitignored).";
        }
      } else {
        banner.textContent = "Synthetic Demo Data — Safe for GitHub Pages";
        banner.className = "mode-banner demo";
      }
      return data;
    } catch {
      // try next location
    }
  }
  throw new Error("Could not locate PRM dataset JSON.");
}

function getContactStatus(contact) {
  if (state.statusOverrides.has(contact.id)) {
    return state.statusOverrides.get(contact.id);
  }
  return contact.status || "discovered";
}

function isIphoneSynced(contact) {
  if (getContactStatus(contact) !== "curated") return false;
  if (state.iphoneOverrides.has(contact.id)) {
    return state.iphoneOverrides.get(contact.id);
  }
  return (contact.sync_targets || []).includes("iphone");
}

function renderOverview() {
  const { summary, contacts } = state.dataset;
  const curatedCount = contacts.filter((c) => getContactStatus(c) === "curated").length;
  const syncedNow = contacts.filter((c) => isIphoneSynced(c)).length;

  const kpis = [
    { label: "Unique Messages", value: summary.unique_messages },
    { label: "Total Contacts", value: contacts.length },
    { label: "Curated Master", value: curatedCount },
    { label: "iPhone Opt-In", value: syncedNow },
    { label: "Conflicts to Review", value: summary.conflict_count },
    { label: "Photo Events", value: summary.photo_events },
  ];

  document.getElementById("kpi-grid").innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi">
        <div class="label">${escapeHtml(k.label)}</div>
        <div class="value">${escapeHtml(k.value)}</div>
      </div>`
    )
    .join("");

  const conflicts = contacts.filter((c) => (c.conflicts || []).length > 0);
  document.getElementById("overview-conflicts").innerHTML = conflicts.length
    ? conflicts
        .map(
          (c) => `
        <div class="item-box conflict">
          <strong>${escapeHtml(c.display_name)}</strong>
          ${c.conflicts.map((cf) => `<div><span class="badge conflict">${escapeHtml(cf.field)}</span> ${escapeHtml(cf.message)}</div>`).join("")}
        </div>`
        )
        .join("")
    : `<div class="item-box">No active conflicts detected.</div>`;

  const promoted = contacts.filter((c) => isIphoneSynced(c));
  const heldBack = contacts.filter((c) => !isIphoneSynced(c) && getContactStatus(c) !== "ignored");

  document.getElementById("overview-sync").innerHTML = `
    <div class="item-box">
      <strong>Selected for iPhone (${promoted.length})</strong>
      <div>${promoted.map((c) => `<span class="badge curated">${escapeHtml(c.display_name)}</span>`).join("") || "None"}</div>
    </div>
    <div class="item-box">
      <strong>Kept in PRM Only (${heldBack.length})</strong>
      <div>${heldBack.map((c) => `<span class="badge">${escapeHtml(c.display_name)}</span>`).join("") || "None"}</div>
    </div>`;
}

function matchesFilter(contact) {
  const q = state.query.trim().toLowerCase();
  if (q) {
    const haystack = [
      contact.display_name,
      contact.given_name,
      contact.middle_name,
      contact.family_name,
      contact.nickname,
      contact.photo_tag,
      contact.organization,
      contact.location,
      ...(contact.aliases || []),
      ...(contact.emails || []),
      ...(contact.phones || []),
      ...(contact.tags || []),
    ]
      .join(" ")
      .toLowerCase();
    if (!haystack.includes(q)) return false;
  }

  const status = getContactStatus(contact);
  switch (state.filter) {
    case "curated":
      return status === "curated";
    case "iphone":
      return isIphoneSynced(contact);
    case "candidate":
      return status === "candidate";
    case "conflicts":
      return (contact.conflicts || []).length > 0;
    case "discovered":
      return status === "discovered";
    case "ignored":
      return status === "ignored";
    default:
      return true;
  }
}

function updateDemoUnsavedPill() {
  const btn = document.getElementById("demo-unsaved-btn");
  if (!btn) return;
  if (state.writable || state.mode === "local_private" || state.demoDirtyCount <= 0) {
    btn.hidden = true;
    return;
  }
  btn.textContent = `Unsaved changes (${state.demoDirtyCount})`;
  btn.hidden = false;
}

function openDemoChangesModal() {
  const modal = document.getElementById("demo-changes-modal");
  const subtitle = document.getElementById("demo-changes-subtitle");
  if (!modal) return;
  if (subtitle) {
    subtitle.textContent = `${state.demoDirtyCount} browser-only preview edit${state.demoDirtyCount === 1 ? "" : "s"} made — no Python backend is running to persist them.`;
  }
  modal.hidden = false;
  document.body.classList.add("modal-open");
}

function closeDemoChangesModal() {
  const modal = document.getElementById("demo-changes-modal");
  if (modal) modal.hidden = true;
  document.body.classList.remove("modal-open");
}

async function persistCurationChange(contact, newStatus, newIphoneOptIn) {
  const otherTargets = (contact.sync_targets || []).filter((t) => t !== "iphone");
  const nextTargets = newStatus === "curated" && newIphoneOptIn ? [...otherTargets, "iphone"] : otherTargets;

  if (state.writable) {
    try {
      const res = await fetchJson(`/api/contacts/${encodeURIComponent(contact.id)}/curation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus, sync_targets: nextTargets }),
      });
      if (res.graph_rebuilt) {
        await refreshAllViews();
      } else {
        Object.assign(contact, res.contact);
        state.statusOverrides.delete(contact.id);
        state.iphoneOverrides.delete(contact.id);
      }
      showToast(`Saved curation decision for ${contact.display_name} locally${res.graph_rebuilt ? " (graph updated)" : ""}.`);
    } catch (err) {
      showToast(`Failed to save locally: ${err.message}`, true);
      return;
    }
  } else {
    state.statusOverrides.set(contact.id, newStatus);
    state.iphoneOverrides.set(contact.id, newStatus === "curated" && newIphoneOptIn);
    state.demoDirtyCount += 1;
    updateDemoUnsavedPill();
    showToast(`Browser-only preview updated for ${contact.display_name} (resets on reload).`);
  }

  renderOverview();
  renderContacts();
  renderGraph();
  if (state.selectedNodeId === contact.id) {
    renderGraphDetail();
  }
}

function renderContacts() {
  const rows = state.dataset.contacts.filter(matchesFilter);
  const tbody = document.getElementById("contacts-tbody");
  const countEl = document.getElementById("contacts-count-summary");
  if (countEl) {
    const total = state.dataset.contacts.length;
    countEl.textContent =
      rows.length === total
        ? `${total} contact${total === 1 ? "" : "s"}`
        : `Showing ${rows.length} of ${total} contacts`;
  }

  tbody.innerHTML = rows
    .map((c) => {
      const status = getContactStatus(c);
      const synced = isIphoneSynced(c);
      const canToggle = status === "curated";
      const conflicts = (c.conflicts || []).length;
      const emailCounts = c.email_counts || {};
      const sortedEmails = [...(c.emails || [])].sort(
        (a, b) => Number(emailCounts[b] || 0) - Number(emailCounts[a] || 0) || a.localeCompare(b)
      );
      const emailsHtml = sortedEmails.length
        ? `<div class="email-list">${sortedEmails
            .map((em) => {
              const cnt = emailCounts[em] ?? emailCounts[em.toLowerCase()];
              const countBadge =
                typeof cnt === "number"
                  ? ` <span class="badge" title="${cnt} email${cnt === 1 ? "" : "s"} linked to this address">${cnt}</span>`
                  : "";
              return `<span class="email-item">${escapeHtml(em)}${countBadge}</span>`;
            })
            .join("")}</div>`
        : `<span class="muted">No email</span>`;
      return `
      <tr>
        <td>
          <strong>${escapeHtml(c.display_name)}</strong>${c.nickname ? ` <span class="muted">(${escapeHtml(c.nickname)})</span>` : ""}${c.is_self ? ' <span class="badge curated">Me</span>' : ""}
          ${c.location ? `<span class="muted"> · ${escapeHtml(c.location)}</span>` : ""}
          ${emailsHtml}
          ${(c.aliases || []).length ? `<span class="muted" style="font-size:0.8rem;">Aliases: ${escapeHtml(c.aliases.join(", "))}</span>` : ""}
        </td>
        <td>
          <select class="status-select" data-status-select="${escapeHtml(c.id)}" aria-label="Status for ${escapeHtml(c.display_name)}">
            ${["curated", "candidate", "discovered", "ignored"]
              .map((opt) => `<option value="${opt}" ${opt === status ? "selected" : ""}>${opt}</option>`)
              .join("")}
          </select>
        </td>
        <td>${(c.sources || []).map((s) => `<span class="badge">${escapeHtml(s)}</span>`).join("")}</td>
        <td><span class="badge ${escapeHtml(c.warmth || "low")}" title="Recency: high (≤30d), medium (31–120d), low (&gt;120d or undated)">${escapeHtml(c.warmth || "low")}</span> (${escapeHtml(c.interaction_count || 0)})</td>
        <td>
          <div class="row-actions">
            <button
              class="sync-btn ${synced ? "on" : ""}"
              data-toggle-iphone="${escapeHtml(c.id)}"
              ${canToggle ? "" : "disabled title='Promote contact to curated first'"}
            >
              ${synced ? "Opted In" : "PRM Only"}
            </button>
            <button class="sync-btn" data-edit-contact="${escapeHtml(c.id)}" type="button">Edit Name</button>
          </div>
        </td>
        <td>${conflicts ? `<span class="badge conflict">${conflicts} conflict${conflicts > 1 ? "s" : ""}</span>` : "<span class='muted'>OK</span>"}</td>
      </tr>`;
    })
    .join("");

  tbody.querySelectorAll("[data-toggle-iphone]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = btn.getAttribute("data-toggle-iphone");
      const contact = state.dataset.contacts.find((c) => c.id === id);
      if (!contact) return;
      persistCurationChange(contact, getContactStatus(contact), !isIphoneSynced(contact));
    });
  });

  tbody.querySelectorAll("[data-edit-contact]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openContactEditor(btn.getAttribute("data-edit-contact"));
    });
  });

  tbody.querySelectorAll("[data-status-select]").forEach((sel) => {
    sel.addEventListener("change", () => {
      const id = sel.getAttribute("data-status-select");
      const contact = state.dataset.contacts.find((c) => c.id === id);
      if (!contact) return;
      const newStatus = sel.value;
      persistCurationChange(contact, newStatus, newStatus === "curated" && isIphoneSynced(contact));
    });
  });
}

function buildClientAudit(contacts) {
  const findings = [];
  for (const c of contacts) {
    if (getContactStatus(c) === "ignored") continue;
    for (const em of c.emails || []) {
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(em)) {
        findings.push({ severity: "error", code: "malformed_email", message: `${c.display_name} has malformed email '${em}'.` });
      }
    }
    for (const ph of c.phones || []) {
      if (!String(ph).trim().startsWith("+")) {
        findings.push({ severity: "warning", code: "missing_country_code", message: `${c.display_name} has phone '${ph}' without + country code.` });
      }
    }
    for (const cf of c.conflicts || []) {
      findings.push({ severity: "warning", code: `conflict_${cf.field}`, message: `${c.display_name}: ${cf.message}` });
    }
  }
  return {
    checked_contacts: contacts.filter((c) => getContactStatus(c) !== "ignored").length,
    counts: {
      error: findings.filter((f) => f.severity === "error").length,
      warning: findings.filter((f) => f.severity === "warning").length,
      info: findings.filter((f) => f.severity === "info").length,
      total: findings.length,
    },
    findings,
  };
}

async function renderAudit() {
  const container = document.getElementById("audit-summary");
  let report = null;
  if (state.writable) {
    try {
      report = await fetchJson("/api/audit");
    } catch {
      report = buildClientAudit(state.dataset.contacts);
    }
  } else {
    report = buildClientAudit(state.dataset.contacts);
  }

  const header = `
    <div class="item-box">
      <strong>Checked ${escapeHtml(report.checked_contacts)} active contacts</strong>
      <div>
        <span class="badge error">${escapeHtml(report.counts.error)} errors</span>
        <span class="badge warning">${escapeHtml(report.counts.warning)} warnings</span>
        <span class="badge info">${escapeHtml(report.counts.info)} info</span>
      </div>
    </div>`;

  const items = report.findings.length
    ? report.findings
        .map(
          (f) => `
        <div class="item-box ${f.severity === "error" ? "conflict" : ""}">
          <span class="badge ${escapeHtml(f.severity)}">${escapeHtml(f.severity)}</span>
          <span class="badge">${escapeHtml(f.code)}</span>
          ${escapeHtml(f.message)}
        </div>`
        )
        .join("")
    : `<div class="item-box">No mistakes or conflicts detected.</div>`;

  container.innerHTML = header + items;
}

function buildClientSyncPreview() {
  const toAdd = [];
  const unchanged = [];
  const heldBack = [];
  const blocked = [];

  for (const c of state.dataset.contacts) {
    const status = getContactStatus(c);
    if (status === "ignored") continue;
    if (!isIphoneSynced(c)) {
      heldBack.push({ display_name: c.display_name, status, reason: status !== "curated" ? `Status is '${status}'` : "PRM Only (not opted in)" });
      continue;
    }
    if ((c.conflicts || []).length > 0) {
      blocked.push({ display_name: c.display_name, conflicts: c.conflicts });
    } else if ((c.sources || []).includes("iphone_vcard")) {
      unchanged.push({ display_name: c.display_name });
    } else {
      toAdd.push({ display_name: c.display_name });
    }
  }

  return {
    target: "iphone",
    mode: "browser_preview_dry_run",
    export_file: "iphone-export.vcf (generated locally in local_private mode)",
    counts: {
      to_add: toAdd.length,
      to_update: 0,
      unchanged: unchanged.length,
      held_back: heldBack.length,
      blocked_conflicts: blocked.length,
    },
    to_add: toAdd,
    to_update: [],
    unchanged,
    held_back: heldBack,
    blocked_conflicts: blocked,
  };
}

async function runDryRunSync() {
  const card = document.getElementById("sync-diff-card");
  const subtitle = document.getElementById("sync-diff-subtitle");
  const body = document.getElementById("sync-diff-body");

  let report;
  if (state.writable) {
    try {
      report = await fetchJson("/api/sync/dry-run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target: "iphone" }),
      });
      showToast("Dry-run iPhone sync diff and vCard generated in data/curated/sync/.");
    } catch (err) {
      showToast(`Dry-run sync failed: ${err.message}`, true);
      return;
    }
  } else {
    report = buildClientSyncPreview();
    showToast("Computed browser-only iPhone sync preview (no files written in demo mode).");
  }

  subtitle.textContent = `Target: ${report.target} · Mode: ${report.mode} · Output: ${report.export_file || "preview only"}`;
  body.innerHTML = `
    <div class="item-box">
      <strong>Summary</strong>
      <div>
        <span class="badge curated">${escapeHtml(report.counts.to_add)} to add</span>
        <span class="badge candidate">${escapeHtml(report.counts.to_update)} to update</span>
        <span class="badge">${escapeHtml(report.counts.unchanged)} unchanged</span>
        <span class="badge">${escapeHtml(report.counts.held_back)} held back</span>
        <span class="badge conflict">${escapeHtml(report.counts.blocked_conflicts)} blocked (conflicts)</span>
      </div>
    </div>
    ${report.blocked_conflicts.length
      ? `<div class="item-box conflict"><strong>Blocked by unresolved conflicts</strong><div>${report.blocked_conflicts.map((b) => `<span class="badge conflict">${escapeHtml(b.display_name)}</span>`).join("")}</div></div>`
      : ""}
    ${report.to_add.length
      ? `<div class="item-box"><strong>Ready to add</strong><div>${report.to_add.map((a) => `<span class="badge curated">${escapeHtml(a.display_name)}</span>`).join("")}</div></div>`
      : ""}
    ${report.to_update.length
      ? `<div class="item-box"><strong>Updates detected</strong><div>${report.to_update.map((u) => `<span class="badge candidate">${escapeHtml(u.display_name)}</span>`).join("")}</div></div>`
      : ""}
    ${report.held_back.length
      ? `<div class="item-box"><strong>Held back (not pushed to iPhone)</strong><div>${report.held_back.map((h) => `<span class="badge">${escapeHtml(h.display_name)} (${escapeHtml(h.reason)})</span>`).join("")}</div></div>`
      : ""}`;
  card.hidden = false;
}

function edgeMatchesGraphFilters(edge) {
  if (state.graphSourceFilter) {
    const origins = edge.source_origins || [];
    if (!origins.includes(state.graphSourceFilter)) return false;
  }
  if (state.graphEmailFilter) {
    const edgeEmails = (edge.via_emails || []).map((e) => String(e).toLowerCase());
    if (!edgeEmails.includes(state.graphEmailFilter)) return false;
  }
  return true;
}

function renderGraph() {
  const svg = document.getElementById("graph-svg");
  const visibleContacts = state.dataset.contacts.filter((c) => {
    const st = getContactStatus(c);
    return Boolean(c.is_self) || (st !== "ignored" && st !== "discovered");
  });
  const rebuildBtn = document.getElementById("graph-rebuild-btn");
  if (rebuildBtn) rebuildBtn.disabled = !state.writable;
  const selfBtn = document.getElementById("graph-select-self-btn");
  const selfContact = state.dataset.contacts.find((c) => c.is_self);
  if (selfBtn) {
    selfBtn.hidden = !selfContact;
    selfBtn.onclick = selfContact
      ? () => {
          state.selectedNodeId = selfContact.id;
          renderGraph();
          renderGraphDetail();
        }
      : null;
  }

  const cx = 320;
  const cy = 200;
  const radius = 142;

  const positions = new Map();
  visibleContacts.forEach((c, idx) => {
    const angle = (idx / Math.max(1, visibleContacts.length)) * Math.PI * 2 - Math.PI / 2;
    positions.set(c.id, {
      x: cx + Math.cos(angle) * radius,
      y: cy + Math.sin(angle) * radius,
    });
  });

  const edgesMarkup = (state.dataset.edges || [])
    .map((e) => {
      const a = positions.get(e.source);
      const b = positions.get(e.target);
      if (!a || !b) return "";
      const isConnectedToSelected =
        state.selectedNodeId === e.source || state.selectedNodeId === e.target;
      const hiddenByFilter =
        isConnectedToSelected && !edgeMatchesGraphFilters(e);
      const active = isConnectedToSelected && !hiddenByFilter;
      const stroke = active ? "var(--primary)" : "var(--edge-stroke)";
      const width = Math.max(1.5, e.weight * 5);
      const opacity = hiddenByFilter ? 0.12 : (active ? 0.95 : 0.8);
      return `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" opacity="${opacity}" />`;
    })
    .join("");

  const nodesMarkup = visibleContacts
    .map((c) => {
      const p = positions.get(c.id);
      const isSelected = state.selectedNodeId === c.id;
      const fill = c.is_self ? "#d97706" : isIphoneSynced(c) ? "#0f766e" : getContactStatus(c) === "curated" ? "#2563eb" : "#64748b";
      const label = c.is_self ? `${c.display_name.split(" ")[0]} (Me)` : c.display_name.split(" ")[0];
      return `
      <g class="graph-node" data-node-id="${escapeHtml(c.id)}" transform="translate(${p.x}, ${p.y})">
        <circle r="${isSelected ? 22 : 17}" fill="${fill}" stroke="${isSelected ? "var(--node-selected-stroke)" : "var(--node-stroke)"}" stroke-width="${isSelected ? 3 : 2}" />
        <text text-anchor="middle" y="34">${escapeHtml(label)}</text>
      </g>`;
    })
    .join("");

  svg.innerHTML = edgesMarkup + nodesMarkup;

  svg.querySelectorAll("[data-node-id]").forEach((node) => {
    node.addEventListener("click", () => {
      state.selectedNodeId = node.getAttribute("data-node-id");
      state.graphSourceFilter = "";
      state.graphEmailFilter = "";
      renderGraph();
      renderGraphDetail();
    });
  });
}

function closeSharedInteractionsModal() {
  const modal = document.getElementById("shared-interactions-modal");
  if (modal) modal.hidden = true;
  document.body.classList.remove("modal-open");
}

function renderInteractionCards(items) {
  const showFull = state.interactionFullMode;
  return items
    .map(
      (item) => {
        const textContent = showFull ? (item.body || item.snippet || "") : (item.snippet || "");
        return `
      <div class="item-box">
        <strong>${escapeHtml(item.subject || "(No subject)")}</strong>
        <div style="margin-top:0.2rem;">
          <span class="badge">${escapeHtml(item.channel)}</span>
          <span class="badge">${escapeHtml((item.timestamp || "").slice(0, 10) || "undated")}</span>
          ${item.is_group ? '<span class="badge candidate">group</span>' : ""}
          ${(item.accounts || []).map((a) => `<span class="badge curated">${escapeHtml(a)}</span>`).join("")}
          ${item.attachment_count ? `<span class="badge">${escapeHtml(item.attachment_count)} attachment${item.attachment_count === 1 ? "" : "s"}</span>` : ""}
        </div>
        ${item.from ? `<div class="muted" style="margin:0.3rem 0 0;font-size:0.82rem;"><strong>From:</strong> ${escapeHtml(item.from)}</div>` : ""}
        ${(item.to || []).length ? `<div class="muted" style="margin:0.1rem 0 0;font-size:0.82rem;"><strong>To:</strong> ${escapeHtml(item.to.join(", "))}</div>` : ""}
        ${textContent ? `<div class="${showFull ? "interaction-body" : ""}" style="${showFull ? "" : "margin-top:0.35rem;font-size:0.86rem;"}">${escapeHtml(textContent)}</div>` : ""}
      </div>`;
      }
    )
    .join("");
}

function syncInteractionModeButtons() {
  document.getElementById("interaction-mode-short")?.classList.toggle("active", !state.interactionFullMode);
  document.getElementById("interaction-mode-full")?.classList.toggle("active", state.interactionFullMode);
}

async function openSharedInteractionsModal(contactAId, contactBId) {
  state.interactionContext = { type: "shared", a: contactAId, b: contactBId };
  syncInteractionModeButtons();

  const modal = document.getElementById("shared-interactions-modal");
  const title = document.getElementById("shared-interactions-title");
  const subtitle = document.getElementById("shared-interactions-subtitle");
  const body = document.getElementById("shared-interactions-body");
  if (!modal || !body) return;

  const ca = state.dataset.contacts.find((c) => c.id === contactAId);
  const cb = state.dataset.contacts.find((c) => c.id === contactBId);
  title.textContent = `Shared Interactions: ${ca?.display_name || contactAId} ↔ ${cb?.display_name || contactBId}`;
  subtitle.textContent = "Loading shared interactions…";
  body.innerHTML = "";
  modal.hidden = false;
  document.body.classList.add("modal-open");

  if (state.mode !== "local_private") {
    const items = (state.dataset.demo_interactions || []).filter((item) => {
      const pids = item.participant_ids || [];
      return pids.includes(contactAId) && pids.includes(contactBId);
    });
    subtitle.textContent = `Synthetic demo preview — ${items.length} invented interaction${items.length === 1 ? "" : "s"} (${state.interactionFullMode ? "full content" : "short preview"}).`;
    body.innerHTML = items.length
      ? renderInteractionCards(items)
      : `<div class="item-box muted" style="margin:0;">No invented demo interactions recorded between these two contacts. Run <code>python3 scripts/serve_local.py --local --reload</code> to inspect local data.</div>`;
    return;
  }

  try {
    const fullParam = state.interactionFullMode ? "&full=1" : "";
    const res = await fetchJson(
      `/api/interactions/shared?a=${encodeURIComponent(contactAId)}&b=${encodeURIComponent(contactBId)}${fullParam}`
    );
    const items = res.interactions || [];
    subtitle.textContent = `${items.length} shared interaction${items.length === 1 ? "" : "s"} found across all linked emails, messages, and photos (${state.interactionFullMode ? "full content" : "short preview"}).`;
    if (!items.length) {
      body.innerHTML = `<div class="item-box muted" style="margin:0;">No matching raw interactions found.</div>`;
      return;
    }
    body.innerHTML = renderInteractionCards(items);
  } catch (err) {
    subtitle.textContent = "Could not load shared interactions.";
    body.innerHTML = `<div class="item-box conflict">${escapeHtml(err.message)}</div>`;
  }
}

async function openEmailInteractionsModal(emailAddr) {
  state.interactionContext = { type: "email", email: emailAddr };
  syncInteractionModeButtons();

  const modal = document.getElementById("shared-interactions-modal");
  const title = document.getElementById("shared-interactions-title");
  const subtitle = document.getElementById("shared-interactions-subtitle");
  const body = document.getElementById("shared-interactions-body");
  if (!modal || !body) return;

  title.textContent = `Emails for ${emailAddr}`;
  subtitle.textContent = "Loading emails…";
  body.innerHTML = "";
  modal.hidden = false;
  document.body.classList.add("modal-open");

  if (state.mode !== "local_private") {
    const needle = String(emailAddr || "").trim().toLowerCase();
    const items = (state.dataset.demo_interactions || []).filter((item) => {
      const from = String(item.from || "").trim().toLowerCase();
      const tos = (item.to || []).map((t) => String(t).trim().toLowerCase());
      return from === needle || tos.includes(needle);
    });
    subtitle.textContent = `Synthetic demo preview — ${items.length} invented message${items.length === 1 ? "" : "s"} involving ${emailAddr} (${state.interactionFullMode ? "full content" : "short preview"}).`;
    body.innerHTML = items.length
      ? renderInteractionCards(items)
      : `<div class="item-box muted" style="margin:0;">No invented demo messages reference this address. Run <code>python3 scripts/serve_local.py --local --reload</code> to inspect local archives.</div>`;
    return;
  }

  try {
    const fullParam = state.interactionFullMode ? "&full=1" : "";
    const res = await fetchJson(`/api/interactions/by-email?email=${encodeURIComponent(emailAddr)}${fullParam}`);
    const items = res.interactions || [];
    subtitle.textContent = `${items.length} email${items.length === 1 ? "" : "s"} involving ${emailAddr} (${state.interactionFullMode ? "full content" : "short preview"}).`;
    body.innerHTML = items.length
      ? renderInteractionCards(items)
      : `<div class="item-box muted" style="margin:0;">No matching emails found.</div>`;
  } catch (err) {
    subtitle.textContent = "Could not load emails.";
    body.innerHTML = `<div class="item-box conflict">${escapeHtml(err.message)}</div>`;
  }
}

async function reloadCurrentInteractionModal() {
  const ctx = state.interactionContext;
  if (!ctx) return;
  if (ctx.type === "shared") {
    await openSharedInteractionsModal(ctx.a, ctx.b);
  } else if (ctx.type === "email") {
    await openEmailInteractionsModal(ctx.email);
  }
}

function renderGraphDetail() {
  const headerEl = document.getElementById("graph-node-header");
  const sourceRadiosEl = document.getElementById("graph-source-radios");
  const container = document.getElementById("graph-detail");
  const contact = state.dataset.contacts.find((c) => c.id === state.selectedNodeId);
  if (!contact) return;

  const selfContact = state.dataset.contacts.find((c) => c.is_self);
  const nameById = new Map(state.dataset.contacts.map((c) => [c.id, c.display_name]));
  const emailCounts = contact.email_counts || {};
  const allNodeEdges = (state.dataset.edges || []).filter(
    (e) => e.source === contact.id || e.target === contact.id
  );

  // Collect unique sources across this node's edges for Sources radio selector
  const originsSet = new Set();
  for (const e of allNodeEdges) {
    for (const o of e.source_origins || []) originsSet.add(o);
  }
  const origins = Array.from(originsSet).sort();
  if (state.graphSourceFilter && !origins.includes(state.graphSourceFilter)) {
    state.graphSourceFilter = "";
  }

  const sortedEmails = [...(contact.emails || [])].sort(
    (a, b) => Number(emailCounts[b] || 0) - Number(emailCounts[a] || 0) || a.localeCompare(b)
  );
  if (
    state.graphEmailFilter &&
    !sortedEmails.some((e) => e.toLowerCase() === state.graphEmailFilter)
  ) {
    state.graphEmailFilter = "";
  }

  const status = getContactStatus(contact);
  const synced = isIphoneSynced(contact);

  // Top-right open person summary with integrated email radio buttons
  const emailsMarkup =
    sortedEmails.length > 1
      ? `<div class="email-radio-list" role="radiogroup" aria-label="Filter connections by email">
          <label class="email-radio-row">
            <input type="radio" name="graph-email-filter" value="" ${state.graphEmailFilter === "" ? "checked" : ""} />
            <span class="muted" style="font-size:0.8rem;font-weight:600;">All emails (${sortedEmails.length})</span>
          </label>
          ${sortedEmails
            .map((em) => {
              const key = em.toLowerCase();
              const cnt = emailCounts[em] ?? emailCounts[key];
              const suffix = typeof cnt === "number" ? ` (${cnt})` : "";
              return `
              <div class="email-radio-row">
                <input type="radio" name="graph-email-filter" value="${escapeHtml(key)}" ${state.graphEmailFilter === key ? "checked" : ""} aria-label="Filter graph by ${escapeHtml(em)}" />
                <button type="button" class="badge-btn" style="margin:0;" data-open-email="${escapeHtml(em)}" title="View emails for ${escapeHtml(em)}">${escapeHtml(em)}${escapeHtml(suffix)}</button>
              </div>`;
            })
            .join("")}
        </div>`
      : sortedEmails
          .map((em) => {
            const cnt = emailCounts[em] ?? emailCounts[em.toLowerCase()];
            const suffix = typeof cnt === "number" ? ` (${cnt})` : "";
            return `<button type="button" class="badge-btn" data-open-email="${escapeHtml(em)}" title="View emails for ${escapeHtml(em)}">${escapeHtml(em)}${escapeHtml(suffix)}</button>`;
          })
          .join("");

  if (headerEl) {
    headerEl.innerHTML = `
      <div class="modal-header" style="margin-bottom: 0.25rem; align-items: center;">
        <h2 style="margin: 0;">${escapeHtml(contact.display_name)}${contact.is_self ? ' <span class="badge curated">Me</span>' : ""}</h2>
        ${selfContact && !contact.is_self ? '<button id="graph-select-self-btn" class="sync-btn" type="button">Select Me</button>' : ""}
      </div>
      ${(contact.role || contact.organization) ? `<div style="font-size:0.9rem;">${escapeHtml(contact.role || "")}${contact.role && contact.organization ? " · " : ""}${escapeHtml(contact.organization || "")}</div>` : ""}
      ${contact.location ? `<div class="muted" style="margin: 0.15rem 0 0;">${escapeHtml(contact.location)}</div>` : ""}
      <div style="margin-top: 0.5rem;">
        <span class="badge ${escapeHtml(status)}">${escapeHtml(status)}</span>
        <button type="button" class="badge-btn sync-pill ${synced ? "on" : ""}" data-edit-graph-node="${escapeHtml(contact.id)}" title="Edit contact & sync settings">${synced ? "Synced: iPhone" : "PRM Only"} ✎</button>
        <span class="badge">${escapeHtml(contact.interaction_count || 0)} interactions</span>
      </div>
      ${emailsMarkup ? `<div style="margin-top:0.45rem;">${emailsMarkup}</div>` : ""}`;

    headerEl.querySelector("#graph-select-self-btn")?.addEventListener("click", () => {
      state.selectedNodeId = selfContact.id;
      state.graphSourceFilter = "";
      state.graphEmailFilter = "";
      renderGraph();
      renderGraphDetail();
    });
    headerEl.querySelector("[data-edit-graph-node]")?.addEventListener("click", () => {
      openContactEditor(contact.id);
    });
    headerEl.querySelectorAll("[data-open-email]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openEmailInteractionsModal(btn.getAttribute("data-open-email"));
      });
    });
    headerEl.querySelectorAll('input[name="graph-email-filter"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        state.graphEmailFilter = radio.value;
        renderGraph();
        renderGraphDetail();
      });
    });
  }

  // Sources radio selector inside "Selected Node Details" (above Sort selector)
  if (sourceRadiosEl) {
    if (origins.length > 0) {
      sourceRadiosEl.innerHTML = `
        <span class="muted" style="font-size:0.8rem;font-weight:600;">Source</span>
        <label class="radio-row">
          <input type="radio" name="graph-source-filter" value="" ${state.graphSourceFilter === "" ? "checked" : ""} />
          <span>All sources (${origins.length})</span>
        </label>
        ${origins
          .map(
            (o) => `
          <label class="radio-row">
            <input type="radio" name="graph-source-filter" value="${escapeHtml(o)}" ${state.graphSourceFilter === o ? "checked" : ""} />
            <span>${escapeHtml(o)}</span>
          </label>`
          )
          .join("")}`;
      sourceRadiosEl.hidden = false;
      sourceRadiosEl.querySelectorAll('input[name="graph-source-filter"]').forEach((radio) => {
        radio.addEventListener("change", () => {
          state.graphSourceFilter = radio.value;
          renderGraph();
          renderGraphDetail();
        });
      });
    } else {
      sourceRadiosEl.hidden = true;
      sourceRadiosEl.innerHTML = "";
    }
  }

  const connected = allNodeEdges
    .filter((e) => edgeMatchesGraphFilters(e))
    .sort((a, b) => {
      if (state.graphSort === "name") {
        const na = nameById.get(a.source === contact.id ? a.target : a.source) || "";
        const nb = nameById.get(b.source === contact.id ? b.target : b.source) || "";
        return na.localeCompare(nb);
      }
      const ca = Number(a.shared_count || Math.round((a.weight || 0) * 100));
      const cb = Number(b.shared_count || Math.round((b.weight || 0) * 100));
      return cb - ca;
    });

  container.innerHTML = connected.length
    ? connected
        .map((e) => {
          const otherId = e.source === contact.id ? e.target : e.source;
          return `
          <button type="button" class="edge-card-btn" data-edge-other="${escapeHtml(otherId)}">
            <strong>↔ ${escapeHtml(nameById.get(otherId) || otherId)}</strong>
            <div>${escapeHtml(e.label || "Shared interaction")}${e.via_group_count ? ` <span class="muted">(${escapeHtml(e.via_group_count)} group)</span>` : ""}</div>
            <div style="margin-top: 0.3rem;">${(e.channels || []).map((ch) => `<span class="badge">${escapeHtml(ch)}</span>`).join("")}</div>
            ${(e.topics || []).length ? `<div style="margin-top: 0.3rem;"><span class="muted">Topics:</span> ${e.topics.map((t) => `<span class="badge candidate">${escapeHtml(t)}</span>`).join("")}</div>` : ""}
            ${(e.source_origins || []).length ? `<div style="margin-top: 0.25rem;" class="muted">Sources: ${escapeHtml(e.source_origins.join(", "))}</div>` : ""}
            <span class="edge-card-link">Inspect shared interactions →</span>
          </button>`;
        })
        .join("")
    : `<div class="item-box muted" style="margin:0;">No linked connections yet.</div>`;

  container.querySelectorAll("[data-edge-other]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openSharedInteractionsModal(contact.id, btn.getAttribute("data-edge-other"));
    });
  });
}

function showImportToast(message, isError = false) {
  const el = document.getElementById("import-result-toast");
  if (!el) return;
  el.textContent = message;
  el.className = isError ? "toast error" : "toast";
  el.hidden = false;
}

function updateImportControls() {
  const uploadBtn = document.getElementById("import-upload-btn");
  const scanBtn = document.getElementById("import-scan-btn");
  const fileInput = document.getElementById("import-mbox-files");
  const accountInput = document.getElementById("import-account-input");
  const note = document.getElementById("mbox-import-note");
  if (!uploadBtn || !scanBtn) return;

  const enabled = state.writable;
  uploadBtn.disabled = !enabled;
  scanBtn.disabled = !enabled;
  if (fileInput) fileInput.disabled = !enabled;
  if (accountInput) accountInput.disabled = !enabled;

  const reimportBtn = document.getElementById("reimport-compare-btn");
  const resetBtn = document.getElementById("reset-db-btn");
  const resetInput = document.getElementById("reset-confirm-input");
  const resetClear = document.getElementById("reset-clear-decisions");
  if (reimportBtn) reimportBtn.disabled = !enabled;
  if (resetBtn) resetBtn.disabled = !enabled;
  if (resetInput) resetInput.disabled = !enabled;
  if (resetClear) resetClear.disabled = !enabled;

  if (!enabled && note) {
    note.innerHTML =
      "Read-only demo mode. To import real mbox backups (including extensionless files) from the web UI, restart locally with <code>python3 scripts/serve_local.py --local</code>.";
  }
}

function showModalToast(message, isError = false) {
  const el = document.getElementById("edit-modal-toast");
  if (!el) return;
  el.textContent = message;
  el.className = isError ? "toast error" : "toast";
  el.hidden = false;
}

function closeContactEditor() {
  const modal = document.getElementById("contact-editor-modal");
  if (modal) modal.hidden = true;
  const toast = document.getElementById("edit-modal-toast");
  if (toast) toast.hidden = true;
  document.body.classList.remove("modal-open");
  state.editingContactId = null;
}

function openContactEditor(contactId) {
  const contact = state.dataset.contacts.find((c) => c.id === contactId);
  if (!contact) return;
  const modal = document.getElementById("contact-editor-modal");
  if (!modal) {
    showToast("Editor modal missing from cached page — please hard-refresh (Ctrl+Shift+R).", true);
    return;
  }
  state.editingContactId = contactId;
  const toast = document.getElementById("edit-modal-toast");
  if (toast) toast.hidden = true;
  document.getElementById("contact-editor-subtitle").textContent =
    `Editing ${contact.display_name} (${contact.id}) — saving changes promotes candidate/discovered to curated.`;

  const emailsBox = document.getElementById("edit-linked-emails");
  if (emailsBox) {
    const emails = contact.emails || [];
    const phones = contact.phones || [];
    emailsBox.innerHTML = `
      <div class="item-box">
        <strong>Linked Emails (${emails.length}) &amp; Phones (${phones.length})</strong>
        <div style="margin-top:0.25rem;">
          ${emails.map((em) => `<span class="badge candidate">${escapeHtml(em)}</span>`).join("") || "<span class='muted'>No emails linked</span>"}
          ${phones.map((ph) => `<span class="badge">${escapeHtml(ph)}</span>`).join("")}
        </div>
      </div>`;
  }

  document.getElementById("edit-display-name").value = contact.display_name || "";
  document.getElementById("edit-given-name").value = contact.given_name || "";
  document.getElementById("edit-middle-name").value = contact.middle_name || "";
  document.getElementById("edit-family-name").value = contact.family_name || "";
  document.getElementById("edit-nickname").value = contact.nickname || "";
  document.getElementById("edit-name-order").value = contact.name_order || "given_family";
  document.getElementById("edit-aliases").value = (contact.aliases || []).join(", ");
  document.getElementById("edit-photo-tag").value = contact.photo_tag || contact.display_name || "";
  document.getElementById("edit-is-self").checked = Boolean(contact.is_self);

  const conflictsBox = document.getElementById("edit-conflicts-box");
  if (conflictsBox) {
    const conflicts = contact.conflicts || [];
    if (conflicts.length) {
      const fieldToInputId = {
        display_name: "edit-display-name",
        given_name: "edit-given-name",
        middle_name: "edit-middle-name",
        family_name: "edit-family-name",
        nickname: "edit-nickname",
        photo_tag: "edit-photo-tag",
      };
      conflictsBox.innerHTML = conflicts
        .map((cf) => {
          const inputId = fieldToInputId[cf.field];
          const currentVal = inputId ? (document.getElementById(inputId)?.value || "").trim() : "";
          return `
          <div class="item-box conflict" data-conflict-group="${escapeHtml(cf.field)}">
            <strong><span class="badge conflict">${escapeHtml(cf.field)}</span> ${escapeHtml(cf.message)}</strong>
            <div class="conflict-actions">
              ${(cf.values || [])
                .map((val) => {
                  const isActive = currentVal === String(val).trim();
                  return inputId
                    ? `<button type="button" class="conflict-pick-btn ${isActive ? "active" : ""}" data-conflict-field="${escapeHtml(cf.field)}" data-pick-field="${escapeHtml(inputId)}" data-pick-value="${escapeHtml(val)}">${isActive ? "✓ " : ""}Use "${escapeHtml(val)}"</button>`
                    : `<span class="badge">${escapeHtml(val)}</span>`;
                })
                .join("")}
            </div>
          </div>`;
        })
        .join("");

      conflictsBox.querySelectorAll("[data-pick-field]").forEach((btn) => {
        btn.addEventListener("click", (event) => {
          event.preventDefault();
          const fieldName = btn.getAttribute("data-conflict-field");
          const inputId = btn.getAttribute("data-pick-field");
          const chosen = btn.getAttribute("data-pick-value") || "";
          const inp = document.getElementById(inputId);
          if (inp) {
            inp.value = chosen;
            inp.classList.add("input-highlight");
            setTimeout(() => inp.classList.remove("input-highlight"), 1200);
            inp.focus();
          }
          // Update active checkmark state across this conflict group's buttons
          conflictsBox.querySelectorAll(`[data-conflict-field="${fieldName}"]`).forEach((other) => {
            const val = other.getAttribute("data-pick-value") || "";
            const selected = other === btn;
            other.classList.toggle("active", selected);
            other.textContent = `${selected ? "✓ " : ""}Use "${val}"`;
          });
          showModalToast(`Selected "${chosen}" for ${fieldName} — click Save & Mark Curated to apply.`);
        });
      });
      conflictsBox.hidden = false;
    } else {
      conflictsBox.hidden = true;
      conflictsBox.innerHTML = "";
    }
  }

  const mergeSelect = document.getElementById("merge-source-select");
  if (mergeSelect) {
    const others = state.dataset.contacts
      .filter((c) => c.id !== contactId)
      .sort((a, b) => String(a.display_name || "").localeCompare(String(b.display_name || "")));
    mergeSelect.innerHTML =
      `<option value="">Select duplicate contact…</option>` +
      others
        .map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.display_name)} — ${escapeHtml((c.emails || [])[0] || c.id)}</option>`)
        .join("");
  }
  const mergeBtn = document.getElementById("merge-contact-btn");
  if (mergeBtn) mergeBtn.disabled = !state.writable;
  if (mergeSelect) mergeSelect.disabled = !state.writable;

  modal.hidden = false;
  document.body.classList.add("modal-open");
  document.getElementById("edit-display-name").focus();
}

async function handleMergeContact() {
  const targetId = state.editingContactId;
  const mergeSelect = document.getElementById("merge-source-select");
  const sourceId = (mergeSelect?.value || "").trim();
  if (!state.writable) {
    showToast("Start the server with --local to merge contacts into identity_map.local.json.", true);
    return;
  }
  if (!targetId || !sourceId) {
    showToast("Choose a duplicate contact to merge first.", true);
    return;
  }
  try {
    await fetchJson(`/api/contacts/${encodeURIComponent(targetId)}/merge`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_contact_id: sourceId }),
    });
    await refreshAllViews();
    openContactEditor(targetId);
    showToast("Merged duplicate contact into rules/overrides/identity_map.local.json and rebuilt database.");
  } catch (err) {
    showModalToast(`Merge failed: ${err.message}`, true);
  }
}

async function saveContactEditor() {
  const contact = state.dataset.contacts.find((c) => c.id === state.editingContactId);
  if (!contact) return;

  const displayName = document.getElementById("edit-display-name").value.trim();
  const givenName = document.getElementById("edit-given-name").value.trim();
  const middleName = document.getElementById("edit-middle-name").value.trim();
  const familyName = document.getElementById("edit-family-name").value.trim();
  const nickname = document.getElementById("edit-nickname").value.trim();
  const nameOrder = document.getElementById("edit-name-order").value;
  const aliases = document
    .getElementById("edit-aliases")
    .value.split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const photoTag = document.getElementById("edit-photo-tag").value.trim();
  const isSelf = document.getElementById("edit-is-self").checked;

  const computedDisplay =
    displayName ||
    (nameOrder === "family_given"
      ? [familyName, middleName, givenName].filter(Boolean).join(" ")
      : [givenName, middleName, familyName].filter(Boolean).join(" "));

  if (!computedDisplay) {
    showModalToast("Display name or given/family name is required.", true);
    return;
  }

  const currentStatus = getContactStatus(contact);
  const nextStatus = currentStatus === "candidate" || currentStatus === "discovered" ? "curated" : currentStatus;

  const updatePayload = {
    status: nextStatus,
    display_name: computedDisplay,
    given_name: givenName,
    middle_name: middleName,
    family_name: familyName,
    nickname,
    name_order: nameOrder,
    aliases,
    photo_tag: photoTag || computedDisplay,
    is_self: isSelf,
  };

  if (state.writable) {
    try {
      const res = await fetchJson(`/api/contacts/${encodeURIComponent(contact.id)}/curation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updatePayload),
      });
      if (res.merged_into_self || res.graph_rebuilt) {
        closeContactEditor();
        await refreshAllViews();
        showToast(
          res.merged_into_self
            ? `Consolidated into your single 'Me' record (${(res.contact?.emails || []).length} linked emails).`
            : `Saved ${contact.display_name} and updated Relationship Graph.`
        );
        return;
      }
      Object.assign(contact, res.contact);
      showToast(
        currentStatus !== nextStatus
          ? `Saved ${contact.display_name} and promoted status to curated.`
          : `Saved structured name & aliases for ${contact.display_name} locally.`
      );
    } catch (err) {
      showModalToast(`Failed to save name: ${err.message}`, true);
      return;
    }
  } else {
    const editableFields = ["display_name", "given_name", "middle_name", "family_name", "nickname", "photo_tag"];
    const resolvedFields = editableFields.filter((f) => String(updatePayload[f] || "").trim());
    const remainingConflicts = (contact.conflicts || []).filter(
      (cf) => !resolvedFields.includes(cf.field)
    );
    const clearedCount = (contact.conflicts || []).length - remainingConflicts.length;
    Object.assign(contact, updatePayload, { conflicts: remainingConflicts });
    state.statusOverrides.set(contact.id, nextStatus);
    state.demoDirtyCount += 1;
    updateDemoUnsavedPill();
    if (clearedCount > 0) {
      showToast(
        `Browser preview: saved ${contact.display_name} and resolved ${clearedCount} conflict${clearedCount === 1 ? "" : "s"} (resets on reload).`
      );
    } else {
      showToast(
        currentStatus !== nextStatus
          ? `Preview updated: ${contact.display_name} promoted to curated (resets on reload).`
          : `Browser-only preview updated for ${contact.display_name} (resets on reload).`
      );
    }
  }

  closeContactEditor();
  renderOverview();
  renderContacts();
  await renderAudit();
  renderGraph();
  await renderStats();
  if (state.selectedNodeId === contact.id) {
    renderGraphDetail();
  }
}

function triggerJsonDownload(payload, filename) {
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function populateExportAccountSelect() {
  const container = document.getElementById("export-sources-list");
  if (!container) return;

  const accountMap = new Map();
  for (const r of state.dataset.ingestion_runs || []) {
    const acct = (r.account || "").trim();
    if (!acct) continue;
    const entry = accountMap.get(acct) || { files: 0, messages: 0, channel: r.channel || "email" };
    entry.files += 1;
    entry.messages += Number(r.new_unique_added || 0);
    accountMap.set(acct, entry);
  }

  const acctCounts = state.lastStats?.account_export_counts || {};
  const idMapCount = state.lastStats?.identity_map_people_count;
  const idMapBtn = document.getElementById("export-idmap-btn");
  if (idMapBtn) {
    idMapBtn.textContent =
      typeof idMapCount === "number"
        ? `Export Identity Map (${idMapCount})`
        : "Export Identity Map (JSON)";
  }

  const rows = [
    {
      account: "",
      title: "All sources & contacts",
      emailCount: state.dataset.summary?.unique_messages || 0,
      contactCount: state.dataset.contacts?.length || 0,
      meta: `${state.dataset.summary?.unique_messages || 0} unique messages · ${state.dataset.contacts?.length || 0} contacts`,
    },
    ...Array.from(accountMap.entries())
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([acct, info]) => ({
        account: acct,
        title: acct,
        emailCount: acctCounts[acct]?.emails ?? info.messages,
        contactCount: acctCounts[acct]?.contacts,
        meta: `${info.channel} · ${info.files} archive file${info.files === 1 ? "" : "s"} · ${info.messages} unique added`,
      })),
  ];

  container.innerHTML = rows
    .map(
      (r) => `
      <div class="item-box export-row">
        <div>
          <strong>${escapeHtml(r.title)}</strong>
          <div class="muted" style="margin:0.1rem 0 0;font-size:0.82rem;">${escapeHtml(r.meta)}</div>
        </div>
        <div class="import-actions">
          <button class="sync-btn on" type="button" data-export-kind="emails" data-export-account="${escapeHtml(r.account)}">Export Emails (${escapeHtml(r.emailCount)})</button>
          <button class="sync-btn on" type="button" data-export-kind="contacts" data-export-account="${escapeHtml(r.account)}">Export Contacts${typeof r.contactCount === "number" ? ` (${escapeHtml(r.contactCount)})` : ""}</button>
        </div>
      </div>`
    )
    .join("");

  container.querySelectorAll("[data-export-kind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      handleExportJson(btn.getAttribute("data-export-kind"), btn.getAttribute("data-export-account") || "");
    });
  });
}

async function handleExportJson(kind, accountOverride = "") {
  const account = (accountOverride || "").trim();
  const slug = account ? account.toLowerCase().replace(/[^a-z0-9._-]+/g, "-") : "all";

  if (state.writable) {
    const query = account ? `?account=${encodeURIComponent(account)}` : "";
    const url = `/api/export/${kind}${query}`;
    try {
      const res = await fetch(url);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.error || `HTTP ${res.status}`);
      }
      const data = await res.json();
      triggerJsonDownload(data, `prm-${kind}-${slug}.json`);
      showImportToast(`Exported ${data.count ?? 0} ${kind} record(s) to prm-${kind}-${slug}.json.`);
    } catch (err) {
      showImportToast(`Export failed: ${err.message}`, true);
    }
    return;
  }

  // Safe synthetic demo fallback for GitHub Pages / read-only preview
  const demoMessages = (state.dataset.demo_interactions || []).filter((item) => {
    if (item.channel !== "email") return false;
    if (!account) return true;
    return (item.accounts || []).includes(account);
  });
  const payload =
    kind === "contacts"
      ? {
          version: 1,
          exported_at: new Date().toISOString(),
          scope: account ? "account" : "all",
          account: account || null,
          count: state.dataset.contacts.length,
          contacts: state.dataset.contacts,
        }
      : {
          version: 1,
          exported_at: new Date().toISOString(),
          scope: account ? "account" : "all",
          account: account || null,
          count: demoMessages.length,
          notice: "Synthetic demo preview containing invented sample email messages only.",
          messages: demoMessages,
        };
  triggerJsonDownload(payload, `prm-demo-${kind}-${slug}.json`);
  showImportToast(`Downloaded demo ${kind} JSON preview (${payload.count} record${payload.count === 1 ? "" : "s"}).`);
}

function buildBarList(entries, formatLabel) {
  if (!entries.length) {
    return `<div class="item-box muted" style="margin:0;">No data available yet.</div>`;
  }
  const maxVal = Math.max(1, ...entries.map(([, val]) => Number(val || 0)));
  return entries
    .map(([label, val]) => {
      const pct = Math.max(2, Math.round((Number(val || 0) / maxVal) * 100));
      return `
      <div class="stat-bar-row">
        <span>${escapeHtml(label)}</span>
        <div class="stat-bar-track"><div class="stat-bar-fill" style="width:${pct}%"></div></div>
        <span class="stat-val">${escapeHtml(formatLabel ? formatLabel(val) : val)}</span>
      </div>`;
    })
    .join("");
}

function buildClientStats() {
  const contacts = state.dataset.contacts || [];
  const demoItems = state.dataset.demo_interactions || [];
  const channels = {};
  const emails = new Set();
  const phones = new Set();
  const breakdownMap = new Map();
  const domainCounts = new Map();
  const yearCounts = new Map();
  const accountExportCounts = {};
  let totalAliases = 0;
  let withAttachments = 0;

  for (const c of contacts) {
    for (const s of c.sources || []) channels[s] = (channels[s] || 0) + 1;
    for (const e of c.emails || []) {
      const addr = String(e).toLowerCase();
      emails.add(addr);
      const atIdx = addr.lastIndexOf("@");
      if (atIdx !== -1) {
        const domain = addr.slice(atIdx + 1);
        const cnt = Number((c.email_counts || {})[e] || (c.email_counts || {})[addr] || 1);
        domainCounts.set(domain, (domainCounts.get(domain) || 0) + cnt);
      }
    }
    for (const p of c.phones || []) phones.add(String(p));
    for (const sd of c.source_details || []) {
      const cat = sd.category || "other";
      const orig = sd.origin || "unknown";
      if (!breakdownMap.has(cat)) breakdownMap.set(cat, new Map());
      const catMap = breakdownMap.get(cat);
      const entry = catMap.get(orig) || { origin: orig, contacts: 0, interactions: 0 };
      entry.contacts += 1;
      entry.interactions += Number(sd.count || 0);
      catMap.set(orig, entry);
      if (cat === "email") {
        const acct = accountExportCounts[orig] || { emails: 0, contacts: 0 };
        acct.contacts += 1;
        accountExportCounts[orig] = acct;
      }
    }
    totalAliases += (c.aliases || []).length;
  }

  for (const item of demoItems) {
    if (Number(item.attachment_count || 0) > 0) withAttachments += 1;
    const yr = String(item.timestamp || "").slice(0, 4);
    if (/^\d{4}$/.test(yr)) {
      yearCounts.set(yr, (yearCounts.get(yr) || 0) + 1);
    }
  }

  for (const run of state.dataset.ingestion_runs || []) {
    const acct = (run.account || "").trim();
    if (!acct) continue;
    const entry = accountExportCounts[acct] || { emails: 0, contacts: 0 };
    entry.emails += Number(run.new_unique_added || 0);
    accountExportCounts[acct] = entry;
  }

  const sourceBreakdown = {};
  for (const [cat, catMap] of breakdownMap.entries()) {
    sourceBreakdown[cat] = Array.from(catMap.values()).sort(
      (a, b) => b.interactions - a.interactions || a.origin.localeCompare(b.origin)
    );
  }

  const byYear = {};
  for (const [yr, cnt] of Array.from(yearCounts.entries()).sort((a, b) => a[0].localeCompare(b[0]))) {
    byYear[yr] = cnt;
  }

  const topDomains = Array.from(domainCounts.entries())
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .slice(0, 8)
    .map(([domain, count]) => ({ domain, count }));

  const demoStats = state.dataset.demo_stats || null;
  const emailStats = demoStats?.emails || {
    unique_messages: state.dataset.summary?.unique_messages || 0,
    with_attachments: withAttachments,
    total_attachments: demoItems.reduce((sum, i) => sum + Number(i.attachment_count || 0), 0),
    by_year: byYear,
    by_account: {},
    top_domains: topDomains,
  };
  const storageStats = demoStats?.storage || {
    available: false,
    folders: {},
    email_archives: [],
    total_bytes: state.demoDatasetBytes || 0,
  };

  return {
    mode: state.mode,
    account_export_counts: demoStats?.account_export_counts || accountExportCounts,
    identity_map_people_count: demoStats?.identity_map_people_count,
    source_breakdown: demoStats?.source_breakdown || sourceBreakdown,
    contacts: {
      total: contacts.length,
      curated: contacts.filter((c) => getContactStatus(c) === "curated").length,
      candidate: contacts.filter((c) => getContactStatus(c) === "candidate").length,
      discovered: contacts.filter((c) => getContactStatus(c) === "discovered").length,
      ignored: contacts.filter((c) => getContactStatus(c) === "ignored").length,
      is_self_count: contacts.filter((c) => c.is_self).length,
      with_structured_name: contacts.filter((c) => c.given_name || c.family_name).length,
      with_nickname: contacts.filter((c) => c.nickname).length,
      with_aliases: contacts.filter((c) => (c.aliases || []).length > 0).length,
      with_photo_tag: contacts.filter((c) => c.photo_tag).length,
      with_phone: contacts.filter((c) => (c.phones || []).length > 0).length,
      with_multiple_emails: contacts.filter((c) => (c.emails || []).length > 1).length,
      iphone_synced: contacts.filter((c) => isIphoneSynced(c)).length,
      with_conflicts: contacts.filter((c) => (c.conflicts || []).length > 0).length,
      unique_email_addresses: emails.size,
      unique_phone_numbers: phones.size,
      total_aliases: totalAliases,
    },
    channels: demoStats?.channels || channels,
    emails: emailStats,
    storage: storageStats,
    top_contacts: [...contacts]
      .filter((c) => getContactStatus(c) !== "ignored")
      .sort((a, b) => (b.interaction_count || 0) - (a.interaction_count || 0))
      .slice(0, 10)
      .map((c) => ({
        display_name: c.display_name,
        interaction_count: c.interaction_count || 0,
        email_count: (c.emails || []).length,
        sources: c.sources || [],
        is_self: Boolean(c.is_self),
      })),
  };
}

async function renderStats() {
  let stats = null;
  if (state.mode === "local_private") {
    try {
      stats = await fetchJson("/api/stats");
    } catch {
      stats = buildClientStats();
    }
  } else {
    stats = buildClientStats();
  }
  state.lastStats = stats;

  const cs = stats.contacts;
  const em = stats.emails;
  const st = stats.storage;

  const kpis = [
    { label: "Unique Emails / Messages", value: em.unique_messages },
    { label: "Unique Email Addresses", value: cs.unique_email_addresses },
    { label: "Unique Phone Numbers", value: cs.unique_phone_numbers },
    { label: "Aliases Mapped", value: cs.total_aliases },
    { label: "With Attachments", value: em.with_attachments || 0 },
    {
      label: st.available
        ? state.mode === "local_private"
          ? "Workspace Size"
          : "Demo Pipeline Size"
        : "Loaded Demo JSON",
      value: st.available ? formatBytes(st.total_bytes) : st.total_bytes ? formatBytes(st.total_bytes) : "Demo",
    },
  ];

  document.getElementById("stats-kpi-grid").innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi">
        <div class="label">${escapeHtml(k.label)}</div>
        <div class="value">${escapeHtml(k.value)}</div>
      </div>`
    )
    .join("");

  const totalBase = Math.max(1, cs.total);
  document.getElementById("stats-names").innerHTML = buildBarList(
    [
      ["Curated", cs.curated],
      ["Candidates", cs.candidate],
      ["Discovered", cs.discovered],
      ["Filtered Noise", cs.ignored],
      ["Structured Name", cs.with_structured_name],
      ["With Nickname", cs.with_nickname],
      ["With Aliases", cs.with_aliases],
      ["With Photo Tag", cs.with_photo_tag],
      ["Multi-Email Merged", cs.with_multiple_emails],
      ["iPhone Opt-In", cs.iphone_synced],
      ["Self (is_self)", cs.is_self_count],
    ],
    (v) => `${v} (${Math.round((v / totalBase) * 100)}%)`
  );

  const channelEntries = Object.entries(stats.channels || {}).sort((a, b) => b[1] - a[1]);
  const breakdown = stats.source_breakdown || {};
  const breakdownHtml = Object.keys(breakdown).length
    ? `<strong style="margin-top:0.65rem;display:block;">Detailed Origins (Category → Source)</strong>` +
      Object.entries(breakdown)
        .map(
          ([cat, origins]) => `
          <div class="item-box">
            <strong>${escapeHtml(cat)}</strong>
            <div style="margin-top:0.35rem;" class="stack">
              ${buildBarList(
                origins.map((o) => [`${o.origin} (${o.contacts} contacts)`, o.interactions]),
                (v) => `${v} links`
              )}
            </div>
          </div>`
        )
        .join("")
    : "";
  document.getElementById("stats-channels").innerHTML = buildBarList(channelEntries) + breakdownHtml;

  const yearsEl = document.getElementById("stats-years");
  const yearNote = document.getElementById("stats-timeline-note");
  const yearEntries = Object.entries(em.by_year || {});
  const domainEntries = (em.top_domains || []).map((d) => [d.domain, d.count]);

  if (yearEntries.length || domainEntries.length) {
    yearNote.textContent =
      state.mode === "local_private"
        ? "Computed locally from parsed email archives (never published to GitHub Pages)."
        : state.dataset.demo_stats
          ? "Computed by Python pipeline from synthetic examples/raw/ archives."
          : "Sample timeline from invented demo interactions and domain counts from demo contacts.";
    yearsEl.innerHTML =
      (yearEntries.length ? `<strong>By Year</strong>` + buildBarList(yearEntries) : "") +
      (domainEntries.length ? `<strong style="margin-top:0.5rem;display:block;">Top Domains</strong>` + buildBarList(domainEntries) : "");
  } else {
    yearNote.textContent = "Per-year email timeline and domain stats appear when running locally with --local.";
    yearsEl.innerHTML = `<div class="item-box muted" style="margin:0;">No local parsed email archive stats in synthetic demo mode.</div>`;
  }

  const storageEl = document.getElementById("stats-storage");
  const storageNote = document.getElementById("stats-storage-note");
  if (st.available) {
    storageNote.textContent =
      state.mode === "local_private"
        ? `Total local data footprint: ${formatBytes(st.total_bytes)} across gitignored directories.`
        : `Synthetic demo pipeline footprint: ${formatBytes(st.total_bytes)} (built from examples/raw/ by scripts/build_demo.py).`;
    const folderRows = Object.entries(st.folders || {}).map(([k, v]) => [k, v]);
    const archiveHtml = (st.email_archives || [])
      .map(
        (a) => `
        <div class="item-box">
          <strong>${escapeHtml(a.file)}${a.account ? ` <span class="badge candidate">${escapeHtml(a.account)}</span>` : ""}</strong>
          <div class="muted" style="margin:0.15rem 0 0;">${formatBytes(a.size_bytes)} · ${escapeHtml(a.messages_seen)} seen · ${escapeHtml(a.new_unique_added)} new · ${escapeHtml(a.duplicates_merged)} dupes merged</div>
        </div>`
      )
      .join("");
    storageEl.innerHTML =
      buildBarList(folderRows, (v) => formatBytes(v)) +
      (archiveHtml ? `<strong style="margin-top:0.5rem;display:block;">Email Archive Files</strong>${archiveHtml}` : "");
  } else {
    const demoBytes = st.total_bytes || 0;
    const demoItems = (state.dataset.demo_interactions || []).length;
    storageNote.textContent =
      "No local disk or raw .mbox footprint in browser-only demo mode — showing fetched demo-dataset.json payload size.";
    storageEl.innerHTML =
      (demoBytes
        ? buildBarList([["demo-dataset.json (fetched)", demoBytes]], (v) => formatBytes(v))
        : "") +
      `<div class="item-box muted" style="margin:0;">Includes ${demoItems} invented sample interaction${demoItems === 1 ? "" : "s"} for modal previews. Run <code>python3 scripts/serve_local.py --local --reload</code> to measure actual local <code>data/</code> folder and <code>.mbox</code> archive sizes.</div>`;
  }

  document.getElementById("stats-top-contacts").innerHTML = buildBarList(
    (stats.top_contacts || []).map((c) => [
      `${c.display_name}${c.is_self ? " (Me)" : ""}${c.email_count > 1 ? ` · ${c.email_count} emails` : ""}`,
      c.interaction_count,
    ])
  );
}

async function refreshAllViews() {
  state.dataset = await loadDataset();
  state.statusOverrides.clear();
  state.iphoneOverrides.clear();
  state.demoDirtyCount = 0;
  updateDemoUnsavedPill();
  document.getElementById("dataset-notice").textContent = state.dataset.notice || "";
  renderOverview();
  renderContacts();
  await renderAudit();
  renderGraph();
  await renderStats();
  renderImports();
  populateExportAccountSelect();
  updateImportControls();
}

async function handleUploadMbox() {
  const fileInput = document.getElementById("import-mbox-files");
  const accountInput = document.getElementById("import-account-input");
  const uploadBtn = document.getElementById("import-upload-btn");
  const files = Array.from(fileInput?.files || []);
  const account = (accountInput?.value || "").trim();

  if (!state.writable) {
    showImportToast("Start the server with --local to import mbox files.", true);
    return;
  }
  if (!files.length) {
    showImportToast("Select at least one mbox backup file first.", true);
    return;
  }

  uploadBtn.disabled = true;
  let totalAdded = 0;
  let totalDupes = 0;
  let skipped = 0;
  const savedNames = [];

  try {
    for (const file of files) {
      showImportToast(`Importing ${file.name} (${Math.round(file.size / 1024)} KB)…`);
      const res = await fetch("/api/import/mbox/upload", {
        method: "POST",
        headers: {
          "Content-Type": "application/octet-stream",
          "X-PRM-Filename": encodeURIComponent(file.name),
          "X-PRM-Account": encodeURIComponent(account),
        },
        body: file,
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(`${file.name}: ${data.error || "HTTP " + res.status}`);
      }
      totalAdded += data.import?.new_unique_added || 0;
      totalDupes += data.import?.duplicates_merged || 0;
      skipped += data.import?.files_skipped || 0;
      savedNames.push(data.saved_as || file.name);
    }
    fileInput.value = "";
    await refreshAllViews();
    showImportToast(
      `Imported ${savedNames.length} file(s) (${savedNames.join(", ")}): ${totalAdded} new unique, ${totalDupes} duplicates merged, ${skipped} skipped.`
    );
  } catch (err) {
    showImportToast(`Import failed: ${err.message}`, true);
  } finally {
    uploadBtn.disabled = !state.writable;
  }
}

async function handleScanMboxFolder() {
  const accountInput = document.getElementById("import-account-input");
  const scanBtn = document.getElementById("import-scan-btn");
  const account = (accountInput?.value || "").trim();

  if (!state.writable) {
    showImportToast("Start the server with --local to scan data/raw/email/.", true);
    return;
  }

  scanBtn.disabled = true;
  try {
    showImportToast("Scanning data/raw/email/ (including extensionless mbox files)…");
    const data = await fetchJson("/api/import/mbox/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account }),
    });
    await refreshAllViews();
    const imp = data.import || {};
    showImportToast(
      `Scan complete: ${imp.files_processed || 0} processed, ${imp.files_skipped || 0} skipped, ${imp.new_unique_added || 0} new unique, ${imp.duplicates_merged || 0} duplicates merged.`
    );
  } catch (err) {
    showImportToast(`Scan failed: ${err.message}`, true);
  } finally {
    scanBtn.disabled = !state.writable;
  }
}

function renderImports() {
  document.getElementById("ingestion-list").innerHTML = (state.dataset.ingestion_runs || [])
    .map(
      (r) => `
      <div class="item-box">
        <strong>${escapeHtml(r.file)}</strong>
        <div>
          Channel: <span class="badge">${escapeHtml(r.channel)}</span>
          ${r.account ? `Account: <span class="badge candidate">${escapeHtml(r.account)}</span>` : ""}
          Status: <span class="badge curated">${escapeHtml(r.status)}</span>
        </div>
        <div class="muted" style="margin: 0.25rem 0 0;">
          Seen: ${escapeHtml(r.messages_seen)} · New unique: ${escapeHtml(r.new_unique_added)} · Duplicates merged: ${escapeHtml(r.duplicates_merged)}
        </div>
      </div>`
    )
    .join("");

  document.getElementById("rules-list").innerHTML = (state.dataset.active_rules || [])
    .map(
      (r) => `
      <div class="item-box">
        <strong><code>${escapeHtml(r.file)}</code></strong>
        <div class="muted" style="margin: 0.25rem 0 0;">${escapeHtml(r.scope)} — ${escapeHtml(r.summary)}</div>
      </div>`
    )
    .join("");

  const nameById = new Map(state.dataset.contacts.map((c) => [c.id, c.display_name]));
  document.getElementById("photo-list").innerHTML = (state.dataset.photo_events || [])
    .map(
      (p) => `
      <div class="item-box">
        <strong>${escapeHtml(p.photo_id)} · ${escapeHtml(p.location?.label || "Unknown location")}</strong>
        <div class="muted" style="margin: 0.2rem 0;">${escapeHtml(p.captured_at)} · Event: ${escapeHtml(p.event_group || "none")}</div>
        <div>
          ${(p.person_clusters || [])
            .map((pc) => `<span class="badge candidate">${escapeHtml(nameById.get(pc.contact_id) || pc.cluster_id)} (${Math.round((pc.confidence || 0) * 100)}%)</span>`)
            .join("")}
        </div>
      </div>`
    )
    .join("");
}

function wireNavigation() {
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.getAttribute("data-view");
      document.querySelectorAll(".tab").forEach((t) => {
        t.classList.toggle("active", t === tab);
        t.setAttribute("aria-selected", String(t === tab));
      });
      document.querySelectorAll(".view").forEach((v) => {
        v.classList.toggle("active", v.id === `view-${target}`);
      });
    });
  });

  document.getElementById("contact-search").addEventListener("input", (event) => {
    state.query = event.target.value;
    renderContacts();
  });

  document.querySelectorAll("#contact-filters .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      state.filter = chip.getAttribute("data-filter");
      document.querySelectorAll("#contact-filters .chip").forEach((c) => c.classList.toggle("active", c === chip));
      renderContacts();
    });
  });

async function handleReimportCompare() {
  if (!state.writable) {
    showImportToast("Start with --local to run Reimport & Compare.", true);
    return;
  }
  const btn = document.getElementById("reimport-compare-btn");
  const resultEl = document.getElementById("reimport-compare-result");
  if (btn) btn.disabled = true;
  try {
    showImportToast("Re-importing all archives from data/raw/email/ and comparing…");
    const res = await fetchJson("/api/import/mbox/reimport-compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const cmp = res.compare || {};
    await refreshAllViews();
    if (resultEl) {
      resultEl.innerHTML = `
        <div class="item-box">
          <strong>Reimport &amp; Compare Summary</strong>
          <div style="margin-top:0.3rem;">
            <span class="badge">Messages: ${escapeHtml(cmp.messages_before)} → ${escapeHtml(cmp.messages_after)}</span>
            <span class="badge curated">+${escapeHtml(cmp.messages_added)} added</span>
            <span class="badge ${cmp.messages_removed ? "conflict" : ""}">-${escapeHtml(cmp.messages_removed)} removed</span>
            <span class="badge">Contacts: ${escapeHtml(cmp.contacts_before)} → ${escapeHtml(cmp.contacts_after)}</span>
            <span class="badge">Dupes merged: ${escapeHtml(cmp.duplicates_before)} → ${escapeHtml(cmp.duplicates_after)}</span>
          </div>
        </div>`;
      resultEl.hidden = false;
    }
    showImportToast("Reimport & compare complete (raw backups and identity map untouched).");
  } catch (err) {
    showImportToast(`Reimport failed: ${err.message}`, true);
  } finally {
    if (btn) btn.disabled = !state.writable;
  }
}

async function handleResetDatabase() {
  if (!state.writable) {
    showImportToast("Start with --local to reset derived database files.", true);
    return;
  }
  const confirmVal = (document.getElementById("reset-confirm-input")?.value || "").trim();
  const clearDecisions = Boolean(document.getElementById("reset-clear-decisions")?.checked);
  if (confirmVal.toUpperCase() !== "RESET") {
    showImportToast('Type "RESET" in the confirmation field first.', true);
    return;
  }
  try {
    const res = await fetchJson("/api/database/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: confirmVal, clear_decisions: clearDecisions }),
    });
    document.getElementById("reset-confirm-input").value = "";
    await refreshAllViews();
    showImportToast(
      `Deleted ${res.removed_count} derived database file(s). Raw backups and identity_map.local.json preserved.`
    );
  } catch (err) {
    showImportToast(`Reset failed: ${err.message}`, true);
  }
}

  document.getElementById("dry-run-sync-btn").addEventListener("click", runDryRunSync);
  document.getElementById("import-upload-btn")?.addEventListener("click", handleUploadMbox);
  document.getElementById("import-scan-btn")?.addEventListener("click", handleScanMboxFolder);
  document.getElementById("reimport-compare-btn")?.addEventListener("click", handleReimportCompare);
  document.getElementById("reset-db-btn")?.addEventListener("click", handleResetDatabase);
  document.getElementById("interaction-mode-short")?.addEventListener("click", () => {
    state.interactionFullMode = false;
    reloadCurrentInteractionModal();
  });
  document.getElementById("interaction-mode-full")?.addEventListener("click", () => {
    state.interactionFullMode = true;
    reloadCurrentInteractionModal();
  });
  document.getElementById("export-idmap-btn")?.addEventListener("click", async () => {
    if (state.writable) {
      try {
        const res = await fetch("/api/export/identity-map");
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        triggerJsonDownload(data, "prm-identity-map.json");
        showImportToast(`Exported identity map (${(data.people || []).length} mapped person record(s)).`);
      } catch (err) {
        showImportToast(`Identity map export failed: ${err.message}`, true);
      }
      return;
    }
    triggerJsonDownload({ version: 1, people: [] }, "prm-demo-identity-map.json");
    showImportToast("Downloaded empty demo identity map template.");
  });
  document.getElementById("edit-save-btn")?.addEventListener("click", saveContactEditor);
  document.getElementById("merge-contact-btn")?.addEventListener("click", handleMergeContact);
  document.getElementById("edit-cancel-btn")?.addEventListener("click", closeContactEditor);
  document.getElementById("edit-close-btn")?.addEventListener("click", closeContactEditor);
  document.getElementById("contact-editor-modal")?.addEventListener("click", (event) => {
    if (event.target.id === "contact-editor-modal") closeContactEditor();
  });
  document.getElementById("graph-rebuild-btn")?.addEventListener("click", async () => {
    if (!state.writable) {
      showToast("Start with --local to rebuild the graph.", true);
      return;
    }
    const btn = document.getElementById("graph-rebuild-btn");
    if (btn) btn.disabled = true;
    try {
      await fetchJson("/api/graph/rebuild", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      await refreshAllViews();
      showToast("Relationship Graph and SQLite index rebuilt.");
    } catch (err) {
      showToast(`Graph rebuild failed: ${err.message}`, true);
    } finally {
      if (btn) btn.disabled = !state.writable;
    }
  });
  document.getElementById("graph-sort-select")?.addEventListener("change", (event) => {
    state.graphSort = event.target.value;
    renderGraphDetail();
  });
  document.getElementById("demo-unsaved-btn")?.addEventListener("click", openDemoChangesModal);
  document.getElementById("demo-changes-close-btn")?.addEventListener("click", closeDemoChangesModal);
  document.getElementById("demo-changes-cancel-btn")?.addEventListener("click", closeDemoChangesModal);
  document.getElementById("demo-changes-download-btn")?.addEventListener("click", () => {
    const exported = {
      ...state.dataset,
      contacts: state.dataset.contacts.map((c) => ({
        ...c,
        status: getContactStatus(c),
        sync_targets: isIphoneSynced(c)
          ? Array.from(new Set([...(c.sync_targets || []), "iphone"]))
          : (c.sync_targets || []).filter((t) => t !== "iphone"),
      })),
    };
    triggerJsonDownload(exported, "prm-demo-modified-dataset.json");
    showToast("Downloaded modified demo dataset JSON.");
  });
  document.getElementById("demo-changes-reset-btn")?.addEventListener("click", async () => {
    closeDemoChangesModal();
    await refreshAllViews();
    showToast("Reset synthetic demo to clean pipeline state.");
  });
  document.getElementById("demo-changes-modal")?.addEventListener("click", (event) => {
    if (event.target.id === "demo-changes-modal") closeDemoChangesModal();
  });
  document.getElementById("shared-close-btn")?.addEventListener("click", closeSharedInteractionsModal);
  document.getElementById("shared-done-btn")?.addEventListener("click", closeSharedInteractionsModal);
  document.getElementById("shared-interactions-modal")?.addEventListener("click", (event) => {
    if (event.target.id === "shared-interactions-modal") closeSharedInteractionsModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (state.editingContactId) closeContactEditor();
      closeSharedInteractionsModal();
      closeDemoChangesModal();
    }
  });
}

async function init() {
  initTheme();
  wireNavigation();
  try {
    await refreshAllViews();
  } catch (err) {
    const banner = document.getElementById("mode-banner");
    banner.textContent = `Dataset error: ${err.message}`;
    banner.className = "mode-banner demo";
  }
}

init();
