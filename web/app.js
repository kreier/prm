const state = {
  dataset: null,
  filter: "all",
  query: "",
  selectedNodeId: null,
  iphoneOverrides: new Map(),
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status} for ${url}`);
  }
  return res.json();
}

async function loadDataset() {
  const banner = document.getElementById("mode-banner");
  const candidates = ["/api/dataset", "./data/demo-dataset.json", "../examples/curated/demo-dataset.json"];

  let metaMode = null;
  try {
    const meta = await fetchJson("/api/meta");
    metaMode = meta.mode;
  } catch {
    metaMode = "synthetic_demo";
  }

  for (const url of candidates) {
    try {
      const data = await fetchJson(url);
      const effectiveMode = metaMode === "local_private" ? "local_private" : (data.dataset_mode || "synthetic_demo");
      if (effectiveMode === "local_private") {
        banner.textContent = "Local Private Data (127.0.0.1 only)";
        banner.className = "mode-banner local";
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

function isIphoneSynced(contact) {
  if (state.iphoneOverrides.has(contact.id)) {
    return state.iphoneOverrides.get(contact.id);
  }
  return (contact.sync_targets || []).includes("iphone");
}

function renderOverview() {
  const { summary, contacts } = state.dataset;
  const syncedNow = contacts.filter((c) => isIphoneSynced(c)).length;

  const kpis = [
    { label: "Unique Messages", value: summary.unique_messages },
    { label: "Total Contacts", value: contacts.length },
    { label: "Curated Master", value: summary.curated_count },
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
  const heldBack = contacts.filter((c) => !isIphoneSynced(c) && c.status !== "ignored");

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

  switch (state.filter) {
    case "curated":
      return contact.status === "curated";
    case "iphone":
      return isIphoneSynced(contact);
    case "candidate":
      return contact.status === "candidate";
    case "conflicts":
      return (contact.conflicts || []).length > 0;
    case "discovered":
      return contact.status === "discovered";
    case "ignored":
      return contact.status === "ignored";
    default:
      return true;
  }
}

function renderContacts() {
  const rows = state.dataset.contacts.filter(matchesFilter);
  const tbody = document.getElementById("contacts-tbody");

  tbody.innerHTML = rows
    .map((c) => {
      const synced = isIphoneSynced(c);
      const canToggle = c.status === "curated";
      const conflicts = (c.conflicts || []).length;
      return `
      <tr>
        <td>
          <strong>${escapeHtml(c.display_name)}</strong><br/>
          <span class="muted">${escapeHtml((c.emails || [])[0] || "No email")}${c.location ? " · " + escapeHtml(c.location) : ""}</span>
        </td>
        <td><span class="badge ${escapeHtml(c.status)}">${escapeHtml(c.status)}</span></td>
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
      state.iphoneOverrides.set(id, !isIphoneSynced(contact));
      renderOverview();
      renderContacts();
    });
  });
}

function renderGraph() {
  const svg = document.getElementById("graph-svg");
  const visibleContacts = state.dataset.contacts.filter((c) => c.status !== "ignored" && c.status !== "discovered");
  const cx = 320;
  const cy = 200;
  const radius = 142;

  const positions = new Map();
  visibleContacts.forEach((c, idx) => {
    const angle = (idx / visibleContacts.length) * Math.PI * 2 - Math.PI / 2;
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
      const fill = isIphoneSynced(c) ? "#0f766e" : c.status === "curated" ? "#2563eb" : "#64748b";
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

  container.innerHTML = `
    <div class="item-box">
      <strong>${escapeHtml(contact.display_name)}</strong>
      <div>${escapeHtml(contact.role || "")}${contact.organization ? " · " + escapeHtml(contact.organization) : ""}</div>
      <div class="muted" style="margin: 0.25rem 0 0;">${escapeHtml(contact.location || "Unknown")}</div>
      <div style="margin-top: 0.45rem;">
        <span class="badge ${escapeHtml(contact.status)}">${escapeHtml(contact.status)}</span>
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

function renderImports() {
  document.getElementById("ingestion-list").innerHTML = (state.dataset.ingestion_runs || [])
    .map(
      (r) => `
      <div class="item-box">
        <strong>${escapeHtml(r.file)}</strong>
        <div>Channel: <span class="badge">${escapeHtml(r.channel)}</span> Status: <span class="badge curated">${escapeHtml(r.status)}</span></div>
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
}

async function init() {
  wireNavigation();
  try {
    state.dataset = await loadDataset();
    document.getElementById("dataset-notice").textContent = state.dataset.notice || "";
    renderOverview();
    renderContacts();
    renderGraph();
    renderImports();
  } catch (err) {
    const banner = document.getElementById("mode-banner");
    banner.textContent = `Dataset error: ${err.message}`;
    banner.className = "mode-banner demo";
  }
}

init();
