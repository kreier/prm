const state = {
  dataset: null,
  writable: false,
  mode: "synthetic_demo",
  filter: "all",
  query: "",
  selectedNodeId: null,
  iphoneOverrides: new Map(),
  statusOverrides: new Map(),
};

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
      const data = await fetchJson(url);
      const effectiveMode = metaMode === "local_private" ? "local_private" : (data.dataset_mode || "synthetic_demo");
      state.mode = effectiveMode;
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
      contact.organization,
      contact.location,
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
      Object.assign(contact, res.contact);
      state.statusOverrides.delete(contact.id);
      state.iphoneOverrides.delete(contact.id);
      showToast(`Saved curation decision for ${contact.display_name} locally.`);
    } catch (err) {
      showToast(`Failed to save locally: ${err.message}`, true);
      return;
    }
  } else {
    state.statusOverrides.set(contact.id, newStatus);
    state.iphoneOverrides.set(contact.id, newStatus === "curated" && newIphoneOptIn);
    showToast(`Browser-only preview updated for ${contact.display_name} (demo mode).`);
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

  tbody.innerHTML = rows
    .map((c) => {
      const status = getContactStatus(c);
      const synced = isIphoneSynced(c);
      const canToggle = status === "curated";
      const conflicts = (c.conflicts || []).length;
      return `
      <tr>
        <td>
          <strong>${escapeHtml(c.display_name)}</strong><br/>
          <span class="muted">${escapeHtml((c.emails || [])[0] || "No email")}${c.location ? " · " + escapeHtml(c.location) : ""}</span>
        </td>
        <td>
          <select class="status-select" data-status-select="${escapeHtml(c.id)}" aria-label="Status for ${escapeHtml(c.display_name)}">
            ${["curated", "candidate", "discovered", "ignored"]
              .map((opt) => `<option value="${opt}" ${opt === status ? "selected" : ""}>${opt}</option>`)
              .join("")}
          </select>
        </td>
        <td>${(c.sources || []).map((s) => `<span class="badge">${escapeHtml(s)}</span>`).join("")}</td>
        <td><span class="badge ${escapeHtml(c.warmth || "low")}">${escapeHtml(c.warmth || "low")}</span> (${escapeHtml(c.interaction_count || 0)})</td>
        <td>
          <button
            class="sync-btn ${synced ? "on" : ""}"
            data-toggle-iphone="${escapeHtml(c.id)}"
            ${canToggle ? "" : "disabled title='Promote contact to curated first'"}
          >
            ${synced ? "Opted In" : "PRM Only"}
          </button>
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

function renderGraph() {
  const svg = document.getElementById("graph-svg");
  const visibleContacts = state.dataset.contacts.filter((c) => {
    const st = getContactStatus(c);
    return st !== "ignored" && st !== "discovered";
  });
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
      const active = state.selectedNodeId === e.source || state.selectedNodeId === e.target;
      const stroke = active ? "#2563eb" : "#cbd5e1";
      const width = Math.max(1.5, e.weight * 5);
      return `<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${stroke}" stroke-width="${width}" stroke-linecap="round" opacity="${active ? 0.95 : 0.75}" />`;
    })
    .join("");

  const nodesMarkup = visibleContacts
    .map((c) => {
      const p = positions.get(c.id);
      const isSelected = state.selectedNodeId === c.id;
      const fill = isIphoneSynced(c) ? "#0f766e" : getContactStatus(c) === "curated" ? "#2563eb" : "#64748b";
      return `
      <g class="graph-node" data-node-id="${escapeHtml(c.id)}" transform="translate(${p.x}, ${p.y})">
        <circle r="${isSelected ? 22 : 17}" fill="${fill}" stroke="${isSelected ? "#111827" : "#ffffff"}" stroke-width="${isSelected ? 3 : 2}" />
        <text text-anchor="middle" y="34">${escapeHtml(c.display_name.split(" ")[0])}</text>
      </g>`;
    })
    .join("");

  svg.innerHTML = edgesMarkup + nodesMarkup;

  svg.querySelectorAll("[data-node-id]").forEach((node) => {
    node.addEventListener("click", () => {
      state.selectedNodeId = node.getAttribute("data-node-id");
      renderGraph();
      renderGraphDetail();
    });
  });
}

function renderGraphDetail() {
  const container = document.getElementById("graph-detail");
  const contact = state.dataset.contacts.find((c) => c.id === state.selectedNodeId);
  if (!contact) return;

  const connected = (state.dataset.edges || []).filter(
    (e) => e.source === contact.id || e.target === contact.id
  );
  const nameById = new Map(state.dataset.contacts.map((c) => [c.id, c.display_name]));
  const status = getContactStatus(contact);

  container.innerHTML = `
    <div class="item-box">
      <strong>${escapeHtml(contact.display_name)}</strong>
      <div>${escapeHtml(contact.role || "")}${contact.organization ? " · " + escapeHtml(contact.organization) : ""}</div>
      <div class="muted" style="margin: 0.25rem 0 0;">${escapeHtml(contact.location || "Unknown")}</div>
      <div style="margin-top: 0.45rem;">
        <span class="badge ${escapeHtml(status)}">${escapeHtml(status)}</span>
        <span class="badge">${isIphoneSynced(contact) ? "Synced: iPhone" : "PRM Only"}</span>
      </div>
    </div>
    ${connected
      .map((e) => {
        const otherId = e.source === contact.id ? e.target : e.source;
        return `
        <div class="item-box">
          <strong>↔ ${escapeHtml(nameById.get(otherId) || otherId)}</strong>
          <div>${escapeHtml(e.label || "Shared interaction")}</div>
          <div style="margin-top: 0.3rem;">${e.channels.map((ch) => `<span class="badge">${escapeHtml(ch)}</span>`).join("")}</div>
        </div>`;
      })
      .join("")}`;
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

  if (!enabled && note) {
    note.innerHTML =
      "Read-only demo mode. To import real mbox backups (including extensionless files) from the web UI, restart locally with <code>python3 scripts/serve_local.py --local</code>.";
  }
}

async function refreshAllViews() {
  state.dataset = await loadDataset();
  state.statusOverrides.clear();
  state.iphoneOverrides.clear();
  document.getElementById("dataset-notice").textContent = state.dataset.notice || "";
  renderOverview();
  renderContacts();
  await renderAudit();
  renderGraph();
  renderImports();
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

  document.getElementById("dry-run-sync-btn").addEventListener("click", runDryRunSync);
  document.getElementById("import-upload-btn")?.addEventListener("click", handleUploadMbox);
  document.getElementById("import-scan-btn")?.addEventListener("click", handleScanMboxFolder);
}

async function init() {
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
