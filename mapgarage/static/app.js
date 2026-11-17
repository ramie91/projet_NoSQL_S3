const $ = (selector) => document.querySelector(selector);
const state = { cartos: [], selected: null, metric: "power_hp", comments: new Map(), request: 0 };
const colors = ["#e9ae54", "#79d9b0"];
let socket;
let noticeTimer;
function notice(message, error = false) {
  const box = $("#notice");
  box.textContent = message;
  box.hidden = false;
  box.classList.toggle("error", error);
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => (box.hidden = true), 10000);
}
async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": $('meta[name="csrf-token"]').content,
      ...options.headers,
    },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Impossible de terminer cette action.");
  return data;
}
function el(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}
async function refresh() {
  state.cartos = await api("/api/cartos");
  $("#carto-count").textContent = state.cartos.length;
  $("#car-count").textContent = new Set(
    state.cartos.map((c) => `${c.make}|${c.model}|${c.year}|${c.engine}`),
  ).size;
  renderList();
  const previous = $("#compare").value;
  $("#compare").replaceChildren(new Option("Aucune comparaison", ""));
  const selected = state.cartos.find((c) => c.id === state.selected);
  // Comparaison limitée à la même voiture / motorisation.
  for (const c of state.cartos)
    if (
      c.id !== state.selected &&
      selected &&
      ["make", "model", "year", "engine"].every((k) => c[k] === selected[k])
    )
      $("#compare").add(new Option(`${c.name} · ${c.version}`, c.id));
  $("#compare").value = previous;
  if (!$("#compare").value) $("#compare").value = "";
  renderChart();
}
function renderList() {
  const list = $("#carto-list");
  list.replaceChildren();
  const query = $("#search").value.toLowerCase();
  for (const c of state.cartos.filter((c) =>
    `${c.make} ${c.model} ${c.name} ${c.version}`.toLowerCase().includes(query),
  )) {
    const button = el(
      "button",
      undefined,
      "carto-card" + (c.id === state.selected ? " selected" : ""),
    );
    button.type = "button";
    button.append(
      el("span", `${c.make} ${c.model} · ${c.year}`, "car"),
      el("span", c.name, "name"),
      el(
        "span",
        `${c.version} · ${c.redis_synced ? "Synchronisée" : "Redis en attente"}`,
        "version",
      ),
    );
    button.addEventListener("click", () => selectCarto(c.id).catch((e) => notice(e.message, true)));
    list.append(button);
  }
  if (!list.children.length)
    list.append(
      el(
        "p",
        query ? "Aucun résultat." : "Le garage est vide. Ajoutez votre première cartographie.",
        "muted small",
      ),
    );
}
async function selectCarto(id) {
  state.selected = id;
  state.comments.clear();
  $("#comment-form button").disabled = true;
  const currentRequest = ++state.request;
  await refresh();
  if (socket?.connected) await watch(id);
  const comments = await api(`/api/cartos/${id}/comments`);
  if (currentRequest !== state.request) return;
  for (const comment of comments) state.comments.set(comment.id, comment);
  renderComments();
  $("#comment-form button").disabled = false;
}
function watch(id) {
  return new Promise((resolve, reject) =>
    socket.timeout(5000).emit("watch_carto", { id }, (error, reply) => {
      if (error) return reject(new Error("Connexion temps réel interrompue. Réessayez."));
      if (reply?.error) return reject(new Error(reply.error));
      resolve();
    }),
  );
}
function svgElement(tag, attrs = {}, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}
function renderChart() {
  const selected = state.cartos.find((c) => c.id === state.selected);
  if (!selected) return;
  $("#chart-title").textContent = `${selected.make} ${selected.model} · ${selected.engine}`;
  const compared = state.cartos.find((c) => c.id === $("#compare").value);
  const series = [selected, ...(compared ? [compared] : [])];
  const points = series.flatMap((c) => c.points);
  const xMin = Math.min(...points.map((p) => p.rpm)),
    xMax = Math.max(...points.map((p) => p.rpm));
  const yMax = Math.max(1, ...points.map((p) => p[state.metric])) * 1.12;
  const width = 740,
    height = 290,
    left = 60,
    right = 20,
    top = 15,
    bottom = 45;
  const x = (value) => left + ((value - xMin) / (xMax - xMin || 1)) * (width - left - right);
  const y = (value) => height - bottom - (value / yMax) * (height - top - bottom);
  const svg = svgElement("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": `Comparaison ${state.metric === "power_hp" ? "puissance en chevaux" : "couple en newton-mètres"}, régime en tours par minute`,
  });
  for (let i = 0; i <= 4; i++) {
    const value = (yMax * i) / 4,
      cy = y(value);
    svg.append(
      svgElement("line", {
        x1: left,
        x2: width - right,
        y1: cy,
        y2: cy,
        stroke: "#303946",
        "stroke-dasharray": "3 5",
      }),
      svgElement(
        "text",
        { x: left - 12, y: cy + 4, fill: "#9ea9b7", "font-size": 11, "text-anchor": "end" },
        Math.round(value),
      ),
    );
    const rpm = xMin + ((xMax - xMin) * i) / 4;
    svg.append(
      svgElement(
        "text",
        { x: x(rpm), y: height - 20, fill: "#9ea9b7", "font-size": 11, "text-anchor": "middle" },
        Math.round(rpm),
      ),
    );
  }
  svg.append(
    svgElement(
      "text",
      { x: width - right, y: height - 3, fill: "#9ea9b7", "font-size": 10, "text-anchor": "end" },
      "RÉGIME · tr/min",
    ),
  );
  $("#legend").replaceChildren();
  series.forEach((carto, index) => {
    svg.append(
      svgElement("polyline", {
        points: carto.points.map((p) => `${x(p.rpm)},${y(p[state.metric])}`).join(" "),
        fill: "none",
        stroke: colors[index],
        "stroke-width": 3,
        "stroke-linejoin": "round",
      }),
    );
    for (const p of carto.points) {
      const circle = svgElement("circle", {
        cx: x(p.rpm),
        cy: y(p[state.metric]),
        r: 3,
        fill: colors[index],
      });
      circle.append(
        svgElement(
          "title",
          {},
          `${p.rpm} tr/min : ${p[state.metric]} ${state.metric === "power_hp" ? "ch" : "Nm"}`,
        ),
      );
      svg.append(circle);
    }
    const label = el("span", `${carto.name} · ${carto.version}`);
    label.style.setProperty("--legend-color", colors[index]);
    $("#legend").append(label);
  });
  $("#chart").replaceChildren(svg);
  $("#chart-summary").textContent = series
    .map(
      (c) =>
        `${c.name} : ${Math.max(...c.points.map((p) => p[state.metric]))} ${state.metric === "power_hp" ? "ch" : "Nm"} au maximum`,
    )
    .join(" · ");
}
function renderComments() {
  const list = $("#comment-list");
  list.replaceChildren();
  const records = [...state.comments.values()]
    .sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true }))
    .slice(-100);
  for (const c of records) {
    const item = el("div", undefined, "comment");
    const date = el("time", new Date(c.created_at).toLocaleString("fr-FR"));
    item.append(el("strong", c.author), date, el("p", c.body));
    list.append(item);
  }
  if (!records.length)
    list.append(el("p", "Aucun commentaire. Lancez la discussion !", "muted small"));
  list.scrollTop = list.scrollHeight;
}
$("#search").addEventListener("input", renderList);
$("#compare").addEventListener("change", renderChart);
document.querySelectorAll("[data-metric]").forEach((button) =>
  button.addEventListener("click", () => {
    state.metric = button.dataset.metric;
    document
      .querySelectorAll("[data-metric]")
      .forEach((b) => b.classList.toggle("active", b === button));
    renderChart();
  }),
);
$("#json-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 256 * 1024) throw new Error("Fichier trop volumineux (maximum 256 Ko).");
    const data = JSON.parse(await file.text());
    $("#points").value = JSON.stringify(Array.isArray(data) ? data : data.points, null, 2);
  } catch (error) {
    notice("Import JSON invalide : " + error.message, true);
  } finally {
    event.target.value = "";
  }
});
$("#carto-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const data = Object.fromEntries(new FormData(event.target));
    data.year = Number(data.year);
    data.points = JSON.parse(data.points);
    const result = await api("/api/cartos", { method: "POST", body: JSON.stringify(data) });
    event.target.reset();
    await selectCarto(result.id);
    notice(result.pending ? result.message : "Cartographie enregistrée dans MongoDB et Redis.");
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
});
$("#comment-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = state.selected;
  if (!id) return;
  const button = event.target.querySelector("button");
  button.disabled = true;
  try {
    const result = await api(`/api/cartos/${id}/comments`, {
      method: "POST",
      body: JSON.stringify(Object.fromEntries(new FormData(event.target))),
    });
    if (id === state.selected) {
      state.comments.set(result.id, result);
      renderComments();
      $("#comment-body").value = "";
    }
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = !state.selected;
  }
});
$("#load-demo").addEventListener("click", async () => {
  const button = $("#load-demo");
  button.disabled = true;
  try {
    const points = [
      { rpm: 1500, torque_nm: 180, power_hp: 38 },
      { rpm: 2500, torque_nm: 280, power_hp: 100 },
      { rpm: 3500, torque_nm: 320, power_hp: 159 },
      { rpm: 4500, torque_nm: 310, power_hp: 199 },
      { rpm: 5500, torque_nm: 270, power_hp: 211 },
      { rpm: 6500, torque_nm: 210, power_hp: 194 },
    ];
    const base = {
      make: "Volkswagen",
      model: "Golf GTI",
      year: 2020,
      engine: "2.0 TSI",
      description: "Données fictives pour la démonstration du projet.",
    };
    let id;
    for (const [name, version, factor] of [
      ["Référence · démo", "v1", 1],
      ["Comparaison · démo", "v2", 1.08],
    ]) {
      const existing = state.cartos.find(
        (c) =>
          c.name === name &&
          c.version === version &&
          c.make === base.make &&
          c.model === base.model,
      );
      if (existing) {
        id ??= existing.id;
        continue;
      }
      const result = await api("/api/cartos", {
        method: "POST",
        body: JSON.stringify({
          ...base,
          name,
          version,
          points: points.map((p) => ({
            ...p,
            torque_nm: Math.round(p.torque_nm * factor),
            power_hp: Math.round(p.power_hp * factor),
          })),
        }),
      });
      id ??= result.id;
      if (result.pending) notice(result.message);
    }
    await selectCarto(id);
    const other = state.cartos.find((c) => c.name === "Comparaison · démo" && c.id !== id);
    if (other) {
      $("#compare").value = other.id;
      renderChart();
    }
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
});
if (typeof io === "function") {
  socket = io();
  socket.on("connect", async () => {
    $("#connection").textContent = "● Atelier connecté";
    $("#connection").classList.add("online");
    try {
      if (state.selected) await selectCarto(state.selected);
      else await refresh();
    } catch (e) {
      notice(e.message, true);
    }
  });
  socket.on("disconnect", () => {
    $("#connection").textContent = "○ Reconnexion…";
    $("#connection").classList.remove("online");
  });
  socket.on("connect_error", () => {
    $("#connection").textContent = "○ Temps réel indisponible";
  });
  socket.on("carto_created", () => refresh().catch((e) => notice(e.message, true)));
  socket.on("comment_added", (comment) => {
    if (comment.carto_id !== state.selected) return;
    state.comments.set(comment.id, comment);
    renderComments();
  });
} else {
  $("#connection").textContent = "Client Socket.IO indisponible";
}
refresh().catch((error) => notice(error.message, true));
// Le rafraîchissement récupère aussi les écritures différées et les notifications manquées.
setInterval(() => refresh().catch(() => {}), 15000);

const ecuState = { page: 1, request: 0 };
const readLabels = {
  full_bdm: "Full BDM indiqué",
  bdm: "BDM indiqué",
  obd: "OBD indiqué",
  unspecified: "Non précisé",
};
const assetLabels = {
  binary: "Données binaires",
  archive: "Archive",
  definition: "Définition de calibration",
  project: "Projet propriétaire",
  firmware_text: "Firmware texte",
};
const formatBytes = (bytes) => {
  const format = (value) =>
    new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(value);
  if (bytes >= 1e8) return `${format(bytes / 1e9)} Go`;
  if (bytes >= 1e6) return `${format(bytes / 1e6)} Mo`;
  if (bytes >= 1000) return `${format(bytes / 1000)} Ko`;
  return `${bytes} octets`;
};
async function loadEcu() {
  const requestId = ++ecuState.request;
  const params = new URLSearchParams({
    q: $("#ecu-search").value,
    read_type: $("#ecu-type").value,
    page: ecuState.page,
  });
  const [catalog, stats] = await Promise.all([api(`/api/ecu?${params}`), api("/api/ecu/stats")]);
  if (requestId !== ecuState.request) return;
  $("#ecu-count").textContent = stats.count.toLocaleString("fr-FR");
  $("#ecu-bytes").textContent = formatBytes(stats.total_bytes);
  $("#ecu-types").textContent =
    `${stats.read_types.full_bdm || 0} Full BDM · ${stats.read_types.bdm || 0} BDM · ${stats.read_types.obd || 0} OBD`;
  const list = $("#ecu-list");
  list.replaceChildren();
  for (const record of catalog.items) {
    const row = el("tr"),
      name = el("td", record.filename);
    name.append(
      el(
        "small",
        `${assetLabels[record.asset_type] || "Fichier ECU"} · ${record.redis_synced ? "MongoDB + Redis synchronisés" : "Événement Redis en attente"}`,
      ),
    );
    const actions = el("td"),
      button = el("button", "Consulter", "secondary");
    button.type = "button";
    button.addEventListener("click", () =>
      showEcu(record.id).catch((error) => notice(error.message, true)),
    );
    actions.append(button);
    row.append(
      name,
      el("td", record.source_group),
      el("td", readLabels[record.read_type]),
      el("td", formatBytes(record.size_bytes)),
      actions,
    );
    list.append(row);
  }
  if (!catalog.items.length) {
    const row = el("tr"),
      cell = el(
        "td",
        stats.count
          ? "Aucun fichier ne correspond aux filtres."
          : "Catalogue vide. Importez l’échantillon avec la commande du README ou ajoutez une lecture.",
      );
    cell.colSpan = 5;
    row.append(cell);
    list.append(row);
  }
  $("#ecu-page-info").textContent =
    `${catalog.total.toLocaleString("fr-FR")} résultat(s) · page ${catalog.page}/${Math.max(1, Math.ceil(catalog.total / 50))}`;
  $("#ecu-prev").disabled = ecuState.page <= 1;
  $("#ecu-next").disabled = ecuState.page * 50 >= catalog.total;
}
async function showEcu(id) {
  const data = await api(`/api/ecu/${id}`);
  $("#ecu-detail-name").textContent = data.filename;
  const metadata = $("#ecu-metadata");
  metadata.replaceChildren();
  for (const [label, value] of [
    ["Nature", assetLabels[data.asset_type] || "Fichier ECU"],
    ["Lecture", readLabels[data.read_type]],
    ["Provenance", data.source_path || data.source_group],
    ["Taille", `${data.size_bytes.toLocaleString("fr-FR")} octets`],
    ["SHA-256", data.sha256],
    ["Import", new Date(data.created_at).toLocaleString("fr-FR")],
  ])
    metadata.append(el("dt", label), el("dd", value));
  if (data.asset_notice) metadata.append(el("dt", "Utilisation"), el("dd", data.asset_notice));
  metadata.append(el("dt", "ECU probable"), el("dd", data.ecu_identity?.family || "Non identifié"));
  $("#ecu-analysis").href = `/ecu/${id}/analysis`;
  $("#ecu-calibrate").href = `/ecu/${id}/calibration`;
  $("#ecu-calibrate").hidden =
    !["binary", "firmware_text"].includes(data.asset_type) || data.size_bytes > 16 * 1024 * 1024;
  $("#ecu-diagnostics").href = `/ecu/${id}/diagnostics`;
  $("#ecu-diagnostics").hidden = !/\.odx(?:-[a-z])?$/i.test(data.filename);
  $("#ecu-header").textContent = data.header_hex;
  $("#ecu-download").href = `/api/ecu/${id}/download`;
  $("#ecu-inspect").href = `/ecu/${id}`;
  $("#ecu-inspect").hidden = data.viewer_available === false;
  $("#ecu-detail").hidden = false;
}
$("#ecu-close").addEventListener("click", () => ($("#ecu-detail").hidden = true));
$("#ecu-search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  ecuState.page = 1;
  loadEcu().catch((error) => notice(error.message, true));
});
$("#ecu-type").addEventListener("change", () => {
  ecuState.page = 1;
  loadEcu().catch((error) => notice(error.message, true));
});
$("#ecu-prev").addEventListener("click", () => {
  ecuState.page--;
  loadEcu().catch((error) => notice(error.message, true));
});
$("#ecu-next").addEventListener("click", () => {
  ecuState.page++;
  loadEcu().catch((error) => notice(error.message, true));
});
$("#ecu-upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  button.disabled = true;
  try {
    const data = new FormData(event.target),
      file = data.get("file");
    if (file.size > 16 * 1024 * 1024) throw new Error("Fichier trop volumineux : maximum 16 Mo.");
    const response = await fetch("/api/ecu", {
      method: "POST",
      headers: { "X-CSRF-Token": $('meta[name="csrf-token"]').content },
      body: data,
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Échec de l’import.");
    event.target.reset();
    ecuState.page = 1;
    await loadEcu();
    await showEcu(result.id);
    notice(
      result.pending
        ? result.message
        : result.duplicate
          ? "Ce fichier est déjà présent (SHA-256 identique)."
          : "Fichier ECU enregistré dans MongoDB, événement enregistré dans Redis.",
    );
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
});
if (socket)
  socket.on("ecu_imported", () => loadEcu().catch((error) => notice(error.message, true)));
loadEcu().catch((error) => notice(error.message, true));
setInterval(() => loadEcu().catch(() => {}), 15000);
