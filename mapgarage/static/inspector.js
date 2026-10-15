const $ = (selector) => document.querySelector(selector);
const digest = document.body.dataset.ecuId;
const state = { region: null, mode: "curve", sequence: 0, expectedSha: null };
const number = (value) =>
  value === null ? "—" : new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 5 }).format(value);
function el(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
function report(error) {
  $("#inspector-notice").hidden = false;
  $("#inspector-notice").textContent = error.message;
}
async function api(path) {
  const response = await fetch(path);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Lecture impossible.");
  return data;
}
function svgEl(tag, attrs = {}, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function loadRegion() {
  const sequence = ++state.sequence,
    button = $("#region-form button[type=submit]");
  button.disabled = true;
  $("#export-view").disabled = true;
  const params = new URLSearchParams(new FormData($("#region-form")));
  if (!$("#archive-choice").hidden) params.set("member", $("#source-member").value);
  try {
    const data = await api(`/api/ecu/${digest}/region?${params}`);
    if (sequence !== state.sequence) return;
    if (state.expectedSha && data.source_sha256 !== state.expectedSha)
      throw new Error("Les paramètres ne correspondent pas au fichier contenu dans cette archive.");
    state.expectedSha = null;
    state.region = data;
    $("#inspector-notice").hidden = true;
    $("#format-notice").hidden = !data.format_notice;
    $("#format-notice").textContent = data.format_notice || "";
    $("#region-summary").textContent =
      `0x${data.offset.toString(16).toUpperCase()} → 0x${data.end_offset.toString(16).toUpperCase()} · ${data.rows} × ${data.columns} valeurs · ${data.word_bytes * 8} bits · ${data.size_bytes.toLocaleString("fr-FR")} octets dans la source${data.member_name ? " · " + data.member_name : ""}`;
    $("#region-prev").disabled = data.offset < data.end_offset - data.offset;
    $("#region-next").disabled =
      data.end_offset + (data.end_offset - data.offset) > data.size_bytes;
    $("#export-view").disabled = false;
    $("#binary-hex").textContent = data.hex;
    render();
  } catch (error) {
    if (sequence === state.sequence) {
      report(error);
      state.region = null;
      $("#export-view").disabled = true;
      $("#region-prev").disabled = true;
      $("#region-next").disabled = true;
      $("#binary-curve").replaceChildren(
        el("p", "La zone sélectionnée n’a pas pu être lue.", "empty"),
      );
      $("#binary-table").replaceChildren();
      const canvas = $("#surface-canvas");
      canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    }
  } finally {
    if (sequence === state.sequence) button.disabled = false;
  }
}
function range() {
  const values = state.region.values.filter((v) => v !== null);
  const min = Math.min(...values),
    max = Math.max(...values);
  return values.length ? { min, max, span: max - min || 1 } : { min: 0, max: 1, span: 1 };
}
function renderCurve() {
  const data = state.region,
    bounds = range(),
    margin = Math.max(1, Math.abs(bounds.min) * 0.02);
  const min = bounds.min === bounds.max ? bounds.min - margin : bounds.min,
    max = bounds.min === bounds.max ? bounds.max + margin : bounds.max,
    span = max - min,
    width = 1000,
    height = 350,
    left = 80,
    right = 20,
    top = 20,
    bottom = 50;
  const x = (i) => left + (i / Math.max(1, data.values.length - 1)) * (width - left - right),
    y = (v) => height - bottom - ((v - min) / span) * (height - top - bottom);
  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    role: "img",
    "aria-label": "Valeurs binaires décodées selon leur position en mémoire",
  });
  for (let i = 0; i <= 4; i++) {
    const value = min + ((max - min) * i) / 4,
      cy = y(value);
    svg.append(
      svgEl("line", {
        x1: left,
        x2: width - right,
        y1: cy,
        y2: cy,
        stroke: "#303946",
        "stroke-dasharray": "3 5",
      }),
      svgEl(
        "text",
        { x: left - 12, y: cy + 4, fill: "#9ea9b7", "font-size": 11, "text-anchor": "end" },
        number(value),
      ),
    );
    const index = Math.round(((data.values.length - 1) * i) / 4);
    svg.append(
      svgEl(
        "text",
        { x: x(index), y: height - 24, fill: "#9ea9b7", "font-size": 11, "text-anchor": "middle" },
        "0x" + (data.offset + index * data.word_bytes).toString(16).toUpperCase(),
      ),
    );
  }
  let path = "",
    previous = false;
  data.values.forEach((value, index) => {
    if (value === null) {
      previous = false;
      return;
    }
    path += `${previous ? "L" : "M"}${x(index)},${y(value)} `;
    previous = true;
  });
  svg.append(
    svgEl("path", { d: path, fill: "none", stroke: "#e9ae54", "stroke-width": 1.8 }),
    svgEl(
      "text",
      { x: width - right, y: height - 4, fill: "#9ea9b7", "font-size": 11, "text-anchor": "end" },
      "ADRESSE DANS LE FICHIER · HEX",
    ),
  );
  $("#binary-curve").replaceChildren(svg);
}
function renderTable() {
  const data = state.region,
    { min, span } = range(),
    table = el("table"),
    head = el("tr");
  head.append(el("th", "Ligne / colonne"));
  for (let c = 0; c < data.columns; c++) head.append(el("th", c));
  table.append(head);
  for (let r = 0; r < data.rows; r++) {
    const row = el("tr");
    row.append(el("th", r));
    for (let c = 0; c < data.columns; c++) {
      const value = data.matrix[r][c],
        cell = el("td", number(value));
      if (value !== null)
        cell.style.background = `hsl(${190 - ((value - min) / span) * 150} 40% 25%)`;
      cell.title = `Adresse 0x${(data.offset + (r * data.columns + c) * data.word_bytes).toString(16).toUpperCase()}`;
      row.append(cell);
    }
    table.append(row);
  }
  $("#binary-table").replaceChildren(table);
}
function renderSurface() {
  const canvas = $("#surface-canvas"),
    ctx = canvas.getContext("2d"),
    data = state.region,
    { min, max, span } = range();
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (data.rows < 2 || data.columns < 2) {
    ctx.fillStyle = "#9ea9b7";
    ctx.font = "18px system-ui";
    ctx.fillText("La surface nécessite au moins 2 lignes et 2 colonnes.", 80, 200);
    return;
  }
  const angle = (Number($("#surface-rotation").value) * Math.PI) / 180;
  function project(r, c, value) {
    const x = (c / (data.columns - 1) - 0.5) * 500,
      z = (r / (data.rows - 1) - 0.5) * 320,
      rx = x * Math.cos(angle) - z * Math.sin(angle),
      rz = x * Math.sin(angle) + z * Math.cos(angle),
      height = ((value - min) / span) * 180;
    return { x: 500 + rx, y: 310 + rz * 0.43 - height, depth: rz };
  }
  const faces = [];
  for (let r = 0; r < data.rows - 1; r++)
    for (let c = 0; c < data.columns - 1; c++) {
      const raw = [
        data.matrix[r][c],
        data.matrix[r][c + 1],
        data.matrix[r + 1][c + 1],
        data.matrix[r + 1][c],
      ];
      if (raw.some((v) => v === null)) continue;
      const points = [
        project(r, c, raw[0]),
        project(r, c + 1, raw[1]),
        project(r + 1, c + 1, raw[2]),
        project(r + 1, c, raw[3]),
      ];
      faces.push({
        points,
        depth: points.reduce((s, p) => s + p.depth, 0) / 4,
        value: raw.reduce((s, v) => s + v, 0) / 4,
      });
    }
  faces.sort((a, b) => a.depth - b.depth);
  for (const face of faces) {
    ctx.beginPath();
    face.points.forEach((point, index) =>
      index ? ctx.lineTo(point.x, point.y) : ctx.moveTo(point.x, point.y),
    );
    ctx.closePath();
    ctx.fillStyle = `hsl(${190 - ((face.value - min) / span) * 150} 65% 50%)`;
    ctx.fill();
    ctx.strokeStyle = "#141e28aa";
    ctx.lineWidth = 0.7;
    ctx.stroke();
  }
  ctx.fillStyle = "#b6c1ce";
  ctx.font = "13px system-ui";
  ctx.fillText(
    `Z : ${number(min)} → ${number(max)} · ${data.rows} lignes × ${data.columns} colonnes`,
    40,
    445,
  );
}
function render() {
  for (const [mode, selector] of [
    ["curve", "#binary-curve"],
    ["table", "#binary-table"],
    ["surface", "#binary-surface"],
  ])
    $(selector).hidden = mode !== state.mode;
  if (!state.region) return;
  if (state.mode === "curve") renderCurve();
  if (state.mode === "table") renderTable();
  if (state.mode === "surface") renderSurface();
}
$("#region-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.expectedSha = null;
  loadRegion();
});
$("#source-member").addEventListener("change", () => {
  $("#offset").value = "0x0";
  state.expectedSha = null;
  loadRegion();
});
for (const button of document.querySelectorAll("[data-view]"))
  button.addEventListener("click", () => {
    state.mode = button.dataset.view;
    document
      .querySelectorAll("[data-view]")
      .forEach((b) => b.classList.toggle("active", b === button));
    render();
  });
$("#surface-rotation").addEventListener("input", () => {
  if (state.region) renderSurface();
});
for (const [selector, direction] of [
  ["#region-prev", -1],
  ["#region-next", 1],
])
  $(selector).addEventListener("click", () => {
    const data = state.region;
    $("#offset").value =
      "0x" + (data.offset + direction * (data.end_offset - data.offset)).toString(16);
    loadRegion();
  });
$("#export-view").addEventListener("click", () => {
  const data = state.region,
    definition = {
      version: 1,
      container_sha256: digest,
      source_sha256: data.source_sha256,
      member: $("#archive-choice").hidden ? null : $("#source-member").value,
      settings: Object.fromEntries(
        ["offset", "dtype", "endian", "rows", "columns", "factor", "bias"].map((key) => [
          key,
          data[key],
        ]),
      ),
    };
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(definition, null, 2)], { type: "application/json" }),
  );
  const link = el("a");
  link.href = url;
  link.download = `vue-${digest.slice(0, 12)}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$("#import-view").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  try {
    if (file.size > 32768) throw new Error("Paramètres JSON trop volumineux.");
    const definition = JSON.parse(await file.text());
    if (
      definition.version !== 1 ||
      definition.container_sha256 !== digest ||
      !/^([0-9a-f]{64})$/.test(definition.source_sha256)
    )
      throw new Error("Ces paramètres ne correspondent pas à cette lecture ECU.");
    if (definition.member !== null) {
      $("#source-member").value = String(definition.member);
      if ($("#source-member").value !== String(definition.member))
        throw new Error("Fichier d’archive absent.");
    }
    for (const field of ["offset", "dtype", "endian", "rows", "columns", "factor", "bias"]) {
      const value = definition.settings?.[field];
      if (!["string", "number"].includes(typeof value))
        throw new Error("Paramètre invalide : " + field);
      $("#region-form").elements[field].value = value;
    }
    state.expectedSha = definition.source_sha256;
    await loadRegion();
  } catch (error) {
    report(error);
  } finally {
    event.target.value = "";
  }
});
async function start() {
  const source = await api(`/api/ecu/${digest}/sources`);
  $("#source-kind").textContent =
    source.kind === "binary" ? "BINAIRE ORIGINAL" : `ARCHIVE ${source.kind.toUpperCase()}`;
  if (source.kind !== "binary") {
    $("#archive-choice").hidden = false;
    for (const entry of source.entries) {
      const option = new Option(
        `${entry.name} · ${entry.size_bytes.toLocaleString("fr-FR")} octets`,
        entry.id,
      );
      option.disabled = !entry.readable;
      $("#source-member").add(option);
    }
    const readable = source.entries
      .filter((entry) => entry.readable)
      .sort((a, b) => b.size_bytes - a.size_bytes)[0];
    if (!readable) throw new Error("Aucun fichier lisible dans l’archive.");
    $("#source-member").value = String(readable.id);
  }
  await loadRegion();
}
start().catch(report);
