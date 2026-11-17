const $ = (selector) => document.querySelector(selector);
const digest = document.body.dataset.ecuId;
const state = {
  map: null,
  mode: "table",
  mapsPage: 1,
  dtcPage: 1,
  mapSequence: 0,
  listSequence: 0,
  dtcSequence: 0,
  profile: null,
  params: null,
  targetName: null,
  optionSequence: { definition: 0, compare: 0 },
  surfacePoints: [],
};
const number = (value) =>
  typeof value === "number"
    ? new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 5 }).format(value)
    : value === null || value === undefined
      ? "—"
      : String(value);
const hex = (value) =>
  Number.isInteger(value) ? `0x${value.toString(16).toUpperCase()}` : "Adresse non disponible";
function node(tag, text) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  return result;
}
function svgNode(tag, attrs = {}, text) {
  const result = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) result.setAttribute(key, value);
  if (text !== undefined) result.textContent = text;
  return result;
}
function report(error, success = false) {
  $("#calibration-notice").textContent = error.message || String(error);
  $("#calibration-notice").hidden = false;
  $("#calibration-notice").dataset.success = success;
}
async function api(url, options = {}) {
  const response = await fetch(url, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("Réponse de l’atelier indisponible. Réessayez après quelques instants.");
  }
  if (!response.ok) throw new Error(result.error || "Lecture impossible.");
  return result;
}
function parameters() {
  return new URLSearchParams({
    definition: $("#definition-id").value,
    base: $("#image-base").value,
    shift: $("#address-shift").value,
  });
}
function clearMap() {
  state.map = null;
  state.params = null;
  state.mapSequence++;
  state.surfacePoints = [];
  $("#map-export").hidden = true;
  $("#compare-map").disabled = true;
  $("#delta-label").hidden = true;
  $("#show-delta").checked = false;
  $("#map-table").replaceChildren(node("p", "Sélectionnez une carte dans la définition chargée."));
  $("#map-curve").replaceChildren();
  const canvas = $("#map-canvas");
  canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
  $("#map-title").textContent = "Sélectionnez une carte";
  $("#map-description").textContent = "";
  $("#map-metadata").textContent = "";
  $("#axis-description").textContent = "";
  $("#map-warning").hidden = true;
  $("#slice-label").hidden = true;
  $("#surface-bounds").textContent = "";
  $("#surface-probe").textContent = "Cliquez sur un point de la surface pour lire ses coordonnées.";
}
function sourceChanged() {
  clearMap();
  state.targetName = null;
  state.listSequence++;
  state.dtcSequence++;
  $("#save-definition-link").disabled = true;
  $("#load-definition").disabled = false;
  $("#load-calibration-dtcs").disabled = true;
  $("#map-list").replaceChildren(
    node("p", "Rechargez la définition pour appliquer ces paramètres."),
  );
  $("#matching-status").textContent = "PARAMÈTRES MODIFIÉS";
  $("#dtc-table").replaceChildren();
  $("#dtc-pagination").hidden = true;
  $("#dtc-summary").textContent = "";
  $("#dtc-search-form").hidden = true;
}

function comparisonChanged() {
  clearMap();
  $("#map-title").textContent = "Comparaison modifiée";
  $("#compare-summary").textContent =
    "Relancez la lecture pour appliquer la nouvelle source et ses adresses.";
  $("#compare-map").disabled = !state.targetName;
}
async function loadMaps(initial = false) {
  const sequence = ++state.listSequence,
    params = parameters();
  params.set("q", $("#map-query").value);
  params.set("kind", $("#map-kind").value);
  params.set("page", state.mapsPage);
  params.set("mapped", $("#only-mapped").checked ? "1" : "0");
  $("#load-definition").disabled = true;
  try {
    const data = await api(`/api/ecu/${digest}/calibration/maps?${params}`);
    if (sequence !== state.listSequence) return;
    $("#calibration-notice").hidden = true;
    const proof = data.provenance.matching;
    $("#matching-status").textContent =
      {
        epk_match: "EPK CONCORDANT",
        epk_mismatch: "EPK CONTRADICTOIRE",
        epk_unmapped: "EPK HORS IMAGE",
        unverified: "ASSOCIATION NON VALIDÉE",
      }[proof.status] || proof.status;
    $("#matching-notice").textContent = proof.notice;
    $("#definition-warnings").hidden = !data.warnings.length;
    $("#definition-warnings").textContent = data.warnings.join(" ");
    $("#calibration-proof").textContent = JSON.stringify(
      { ...data.provenance, image: data.image, warnings: data.warnings },
      null,
      2,
    );
    $("#memory-summary").textContent =
      `${data.image.format} · ${data.image.segments?.length || 0} segment(s) · ${data.characteristic_count.toLocaleString("fr-FR")} paramètres déclarés`;
    $("#save-definition-link").disabled = proof.status === "epk_mismatch";
    $("#load-calibration-dtcs").disabled =
      proof.status !== "epk_match" ||
      !state.profile ||
      (!state.profile.id.startsWith("bentley-") && !state.profile.id.startsWith("fiat-")) ||
      state.profile.definition_id !== $("#definition-id").value;
    $("#map-count").textContent = data.total.toLocaleString("fr-FR");
    const list = $("#map-list");
    list.replaceChildren();
    for (const item of data.items) {
      const button = node("button");
      button.className = `map-item${item.unsupported_reason ? " unsupported" : ""}${state.map?.name === item.name ? " active" : ""}`;
      button.append(
        node("strong", item.name),
        node("small", item.description || "Sans description"),
        node(
          "small",
          `${item.kind} · ${hex(item.address)}${!item.memory_address_present ? " · adresse absente" : ""}${item.unsupported_reason ? " · " + item.unsupported_reason : ""}`,
        ),
      );
      button.addEventListener("click", () => loadMap(item.name));
      list.append(button);
    }
    if (!data.items.length)
      list.append(node("p", "Aucun paramètre ne correspond à cette recherche."));
    $("#maps-page").textContent =
      `${state.mapsPage} / ${Math.max(1, Math.ceil(data.total / data.page_size))}`;
    $("#maps-prev").disabled = state.mapsPage <= 1;
    $("#maps-next").disabled = state.mapsPage * data.page_size >= data.total;
    if (initial && proof.status !== "epk_mismatch") {
      const preferred =
        state.profile?.map_names?.[0] ||
        data.items.find((item) => !item.unsupported_reason && item.memory_address_present)?.name;
      if (preferred) await loadMap(preferred);
    }
  } catch (error) {
    if (sequence === state.listSequence) report(error);
  } finally {
    if (sequence === state.listSequence) $("#load-definition").disabled = false;
  }
}
async function loadMap(name) {
  clearMap();
  state.targetName = name;
  const sequence = ++state.mapSequence,
    params = parameters();
  params.set("name", name);
  if ($("#compare-id").value) {
    params.set("other", $("#compare-id").value);
    params.set("other_base", $("#compare-base").value);
    params.set("other_shift", $("#compare-shift").value);
  }
  $("#map-title").textContent = `Lecture de ${name}…`;
  try {
    const data = await api(`/api/ecu/${digest}/calibration/map?${params}`);
    if (sequence !== state.mapSequence) return;
    state.map = data;
    state.params = params;
    $("#calibration-notice").hidden = true;
    $("#map-title").textContent = data.name;
    $("#map-description").textContent = data.description;
    $("#map-unit").textContent = data.unit || "Sans unité";
    $("#map-metadata").textContent =
      `${data.kind} · adresse ${hex(data.address)} · ${data.rows} × ${data.columns} valeurs · ${data.provenance.matching.status === "epk_match" ? "EPK concordant" : "Association non validée"}`;
    $("#map-warning").hidden = !data.warnings?.length;
    $("#map-warning").textContent = (data.warnings || []).join(" ");
    const slice = $("#map-slice");
    slice.replaceChildren();
    for (let row = 0; row < data.rows; row++) {
      const option = node(
        "option",
        `${number(data.axes[1]?.browser_values[row] ?? row)} ${data.axes[1]?.unit || ""}`,
      );
      option.value = row;
      slice.append(option);
    }
    $("#slice-label").hidden = data.rows < 2;
    $("#axis-description").textContent =
      data.axes
        .map(
          (axis, index) =>
            `${index ? "Y" : "X"} : ${axis.input_quantity || axis.name || "axe déclaré"}${axis.unit ? " · " + axis.unit : ""}`,
        )
        .join(" / ") +
      ` / Z : ${data.unit || "valeur déclarée"}. Carte de calibration, sans mesure de puissance.`;
    $("#map-export-json").href = `/api/ecu/${digest}/calibration/map/export?${params}&format=json`;
    $("#map-export-csv").href = `/api/ecu/${digest}/calibration/map/export?${params}&format=csv`;
    $("#map-export").hidden = false;
    $("#compare-map").disabled = false;
    $("#delta-label").hidden = !data.comparison;
    $("#compare-summary").textContent = data.comparison
      ? `${data.provenance.firmware_filename} (${data.provenance.firmware_id.slice(0, 12)}) ↔ ${data.comparison.other.firmware_filename} (${data.comparison.other.firmware_id.slice(0, 12)}). ${data.comparison.changed_count} valeur(s) physique(s) différente(s) sur ${data.values.length}. ${data.comparison.percent_unavailable_count} pourcentage(s) indisponible(s). EPK de l’autre lecture : ${data.comparison.other.matching.status}. Axes et unités identiques.`
      : "La comparaison exige les mêmes dimensions, axes et unités.";
    render();
    for (const button of $("#map-list").children)
      button.classList.toggle("active", button.querySelector("strong")?.textContent === data.name);
  } catch (error) {
    if (sequence === state.mapSequence) {
      clearMap();
      report(error);
    }
  }
}
function shownValues() {
  return $("#show-delta").checked && state.map.comparison
    ? state.map.comparison.browser_delta
    : state.map.browser_values;
}
function bounds(values) {
  const numeric = values.filter((value) => typeof value === "number" && Number.isFinite(value));
  let min = numeric.length ? Math.min(...numeric) : 0,
    max = numeric.length ? Math.max(...numeric) : 1;
  if (min === max) {
    min -= Math.abs(min) * 0.02 || 1;
    max += Math.abs(max) * 0.02 || 1;
  }
  return { min, max, span: max - min };
}
function renderTable() {
  const data = state.map,
    values = shownValues(),
    limits = bounds(values),
    table = node("table"),
    head = node("tr"),
    maxRows = Math.min(64, data.rows),
    maxColumns = Math.min(64, data.columns);
  head.append(node("th", `${data.axes[1]?.unit || "Y"} / ${data.axes[0]?.unit || "X"}`));
  for (let column = 0; column < maxColumns; column++)
    head.append(node("th", number(data.axes[0]?.browser_values[column] ?? column)));
  table.append(head);
  for (let row = 0; row < maxRows; row++) {
    const line = node("tr");
    line.append(node("th", number(data.axes[1]?.browser_values[row] ?? row)));
    for (let column = 0; column < maxColumns; column++) {
      const index = row * data.columns + column,
        value = values[index],
        cell = node("td", number(value));
      if (typeof value === "number" && Number.isFinite(value))
        cell.style.background = `hsl(${190 - ((value - limits.min) * 150) / limits.span} 40% 25%)`;
      cell.title = `Valeur brute : ${number(data.browser_raw_values[index])}${data.comparison ? " · autre : " + number(data.comparison.browser_values[index]) + " · écart : " + number(data.comparison.browser_delta[index]) : ""}`;
      line.append(cell);
    }
    table.append(line);
  }
  $("#map-table").replaceChildren(table);
  if (maxRows < data.rows || maxColumns < data.columns)
    $("#map-table").append(
      node("p", "Aperçu limité à 64 × 64 cellules. L’export conserve toutes les valeurs."),
    );
}
function renderCurve() {
  const data = state.map,
    row = Number($("#map-slice").value || 0),
    values = shownValues().slice(row * data.columns, (row + 1) * data.columns),
    xValues = data.axes[0]?.browser_values || [0];
  if (
    [...values, ...xValues].some((value) => typeof value !== "number" || !Number.isFinite(value))
  ) {
    $("#map-curve").replaceChildren(
      node(
        "p",
        "Catégories ou entiers dépassant la précision du navigateur : utilisez la table et l’export CSV.",
      ),
    );
    return;
  }
  const alternative =
    data.comparison && !$("#show-delta").checked
      ? data.comparison.browser_values.slice(row * data.columns, (row + 1) * data.columns)
      : null;
  if (alternative?.some((value) => typeof value !== "number" || !Number.isFinite(value))) {
    $("#map-curve").replaceChildren(
      node(
        "p",
        "La seconde lecture contient des entiers dépassant la précision du navigateur. Utilisez la table et l’export CSV.",
      ),
    );
    return;
  }
  const yBounds = bounds(alternative ? [...values, ...alternative] : values),
    xBounds = bounds(xValues);
  const x = (value) => 90 + ((value - xBounds.min) / xBounds.span) * 880,
    y = (value) => 300 - ((value - yBounds.min) / yBounds.span) * 270;
  const svg = svgNode("svg", {
    viewBox: "0 0 1000 360",
    role: "img",
    "aria-label": "Coupe de la carte avec ses abscisses physiques",
  });
  for (let tick = 0; tick <= 4; tick++) {
    const value = yBounds.min + (tick * yBounds.span) / 4,
      axis = xBounds.min + (tick * xBounds.span) / 4;
    svg.append(
      svgNode("line", {
        x1: 90,
        x2: 970,
        y1: y(value),
        y2: y(value),
        stroke: "#303946",
        "stroke-dasharray": "3 5",
      }),
      svgNode(
        "text",
        { x: 78, y: y(value) + 4, fill: "#9ea9b7", "font-size": 11, "text-anchor": "end" },
        number(value),
      ),
      svgNode(
        "text",
        { x: x(axis), y: 325, fill: "#9ea9b7", "font-size": 11, "text-anchor": "middle" },
        number(axis),
      ),
    );
  }
  for (const [series, color] of [
    [values, "#e9ae54"],
    [alternative, "#7acdbb"],
  ])
    if (series) {
      const path = series
        .map((value, index) => `${index ? "L" : "M"}${x(xValues[index])},${y(value)}`)
        .join(" ");
      svg.append(svgNode("path", { d: path, fill: "none", stroke: color, "stroke-width": 2 }));
      if (series.length === 1)
        svg.append(svgNode("circle", { cx: x(xValues[0]), cy: y(series[0]), r: 4, fill: color }));
    }
  svg.append(
    svgNode(
      "text",
      { x: 970, y: 350, fill: "#9ea9b7", "font-size": 12, "text-anchor": "end" },
      `${data.axes[0]?.input_quantity || "X"} · ${data.axes[0]?.unit || "sans unité"}`,
    ),
  );
  $("#map-curve").replaceChildren(svg);
}
function renderSurface() {
  const data = state.map,
    values = shownValues(),
    canvas = $("#map-canvas"),
    ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  state.surfacePoints = [];
  if (
    data.rows < 2 ||
    data.columns < 2 ||
    [...values, ...data.axes.flatMap((axis) => axis.browser_values)].some(
      (value) => typeof value !== "number" || !Number.isFinite(value),
    )
  ) {
    ctx.fillStyle = "#9ea9b7";
    ctx.font = "17px system-ui";
    ctx.fillText(
      "Surface indisponible : deux axes numériques et une précision compatible sont requis.",
      40,
      220,
    );
    return;
  }
  const zBounds = bounds(values),
    xValues = data.axes[0].values,
    yValues = data.axes[1].values,
    xBounds = bounds(xValues),
    yBounds = bounds(yValues),
    angle = (Number($("#map-rotation").value) * Math.PI) / 180;
  function point(row, column) {
    const px = ((xValues[column] - xBounds.min) / xBounds.span - 0.5) * 500,
      pz = ((yValues[row] - yBounds.min) / yBounds.span - 0.5) * 310,
      depth = px * Math.sin(angle) + pz * Math.cos(angle);
    return {
      x: 500 + px * Math.cos(angle) - pz * Math.sin(angle),
      y:
        320 +
        depth * 0.43 -
        ((values[row * data.columns + column] - zBounds.min) / zBounds.span) * 180,
      depth,
    };
  }
  const stepRows = Math.max(1, Math.ceil(data.rows / 65)),
    stepColumns = Math.max(1, Math.ceil(data.columns / 65)),
    faces = [];
  for (let row = 0; row < data.rows - 1; row += stepRows)
    for (let column = 0; column < data.columns - 1; column += stepColumns) {
      const nextRow = Math.min(row + stepRows, data.rows - 1),
        nextColumn = Math.min(column + stepColumns, data.columns - 1),
        points = [
          point(row, column),
          point(row, nextColumn),
          point(nextRow, nextColumn),
          point(nextRow, column),
        ],
        value =
          (values[row * data.columns + column] +
            values[row * data.columns + nextColumn] +
            values[nextRow * data.columns + nextColumn] +
            values[nextRow * data.columns + column]) /
          4;
      faces.push({ points, value, depth: points.reduce((sum, p) => sum + p.depth, 0) / 4 });
    }
  faces.sort((a, b) => a.depth - b.depth);
  for (const face of faces) {
    ctx.beginPath();
    face.points.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
    ctx.closePath();
    ctx.fillStyle = `hsl(${190 - ((face.value - zBounds.min) * 150) / zBounds.span} 60% 47%)`;
    ctx.fill();
    ctx.strokeStyle = "#141e28aa";
    ctx.stroke();
  }
  ctx.fillStyle = "#b6c1ce";
  ctx.font = "20px system-ui";
  ctx.fillText(
    `X : ${data.axes[0].unit || "sans unité"} · Y : ${data.axes[1].unit || "sans unité"} · Z : ${data.unit || "sans unité"}`,
    30,
    450,
  );
  $("#surface-bounds").textContent =
    `X (${data.axes[0].input_quantity || "axe déclaré"}) : ${number(Math.min(...xValues))} → ${number(Math.max(...xValues))} ${data.axes[0].unit}. Y (${data.axes[1].input_quantity || "axe déclaré"}) : ${number(Math.min(...yValues))} → ${number(Math.max(...yValues))} ${data.axes[1].unit}. Données Z : ${number(Math.min(...values))} → ${number(Math.max(...values))} ${data.unit}. Échelle Z : ${number(zBounds.min)} → ${number(zBounds.max)}.`;
  for (let row = 0; row < data.rows; row++)
    for (let column = 0; column < data.columns; column++)
      state.surfacePoints.push({
        ...point(row, column),
        row,
        column,
        value: values[row * data.columns + column],
      });
}
function render() {
  for (const mode of ["table", "curve", "surface"]) $("#map-" + mode).hidden = state.mode !== mode;
  for (const button of document.querySelectorAll("[data-mode]"))
    button.classList.toggle("active", button.dataset.mode === state.mode);
  if (!state.map) return;
  if (state.mode === "table") renderTable();
  else if (state.mode === "curve") renderCurve();
  else renderSurface();
}
async function loadDtcs() {
  const sequence = ++state.dtcSequence,
    params = parameters();
  params.set("q", $("#dtc-query").value);
  params.set("page", state.dtcPage);
  $("#load-calibration-dtcs").disabled = true;
  try {
    const data = await api(`/api/ecu/${digest}/calibration/dtcs?${params}`);
    if (sequence !== state.dtcSequence) return;
    $("#dtc-search-form").hidden = false;
    $("#dtc-summary").textContent =
      `${data.declared_count} constantes lues · ${data.failures.length} non lue(s). ${data.notice}`;
    const table = node("table"),
      head = node("tr");
    for (const label of ["Code OBD16", "Brut", "Adresse", "Constante / description"])
      head.append(node("th", label));
    table.append(head);
    for (const item of data.items) {
      const row = node("tr");
      row.append(
        node("td", item.display_code || "Valeur 0 / FFFF"),
        node("td", item.numeric_hex),
        node("td", hex(item.address)),
        node("td", `${item.name} · ${item.description}`),
      );
      table.append(row);
    }
    $("#dtc-table").replaceChildren(table);
    $("#dtc-pagination").hidden = false;
    $("#dtc-prev").disabled = state.dtcPage <= 1;
    $("#dtc-next").disabled = state.dtcPage * data.page_size >= data.total;
    const exportParams = parameters();
    $("#dtc-export-json").href =
      `/api/ecu/${digest}/calibration/dtcs/export?${exportParams}&format=json`;
    $("#dtc-export-csv").href =
      `/api/ecu/${digest}/calibration/dtcs/export?${exportParams}&format=csv`;
    $("#calibration-notice").hidden = true;
  } catch (error) {
    if (sequence === state.dtcSequence) report(error);
  } finally {
    if (sequence === state.dtcSequence) $("#load-calibration-dtcs").disabled = false;
  }
}
async function start() {
  try {
    const data = await api(`/api/ecu/${digest}/calibration`);
    state.profile = data.reference_pair;
    const saved = data.saved_link,
      requested = new URLSearchParams(location.search).get("definition");
    const selected = requested || saved?.definition_id || state.profile?.definition_id || "";
    await Promise.all([loadOptions("definition", selected), loadOptions("compare", "")]);
    if (saved && !requested) {
      $("#image-base").value = hex(saved.base_address);
      $("#address-shift").value = String(saved.address_shift);
    }
    for (const name of state.profile?.map_names || []) {
      const button = node("button", name);
      button.className = "secondary";
      button.addEventListener("click", () => loadMap(name));
      $("#reference-shortcuts").append(button);
    }
    if ($("#definition-id").value) await loadMaps(true);
    else
      report(
        new Error(
          "Choisissez une définition A2L pour cette lecture. Les sources disponibles sont listées ci-dessus.",
        ),
      );
  } catch (error) {
    report(error);
  }
}

async function loadOptions(mode, include = null) {
  const sequence = ++state.optionSequence[mode],
    definition = mode === "definition";
  const select = $(definition ? "#definition-id" : "#compare-id"),
    previous = include ?? select.value;
  const params = new URLSearchParams({
    kind: definition ? "a2l" : "firmware",
    q: $(definition ? "#definition-filter" : "#compare-filter").value,
  });
  if (previous) params.append("include", previous);
  const data = await api(`/api/calibration/catalog?${params}`);
  if (sequence !== state.optionSequence[mode]) return;
  select.replaceChildren();
  const empty = node("option", definition ? "Choisir une définition…" : "Aucun");
  empty.value = "";
  select.append(empty);
  const seen = new Set();
  for (const item of [...data.selected_items, ...data.items])
    if (!seen.has(item.id) && (definition || item.id !== digest)) {
      seen.add(item.id);
      const option = node("option", item.filename);
      option.value = item.id;
      select.append(option);
    }
  select.value = previous;
  $(definition ? "#definition-options-summary" : "#compare-options-summary").textContent =
    data.total > data.page_size
      ? `${data.page_size} premiers résultats sur ${data.total}. Affinez le filtre ; la sélection actuelle reste disponible.`
      : `${data.total} résultat(s).`;
}

function probeSurface(event) {
  if (!state.map || !state.surfacePoints.length) return;
  const canvas = $("#map-canvas"),
    rect = canvas.getBoundingClientRect(),
    x = ((event.clientX - rect.left) * canvas.width) / rect.width,
    y = ((event.clientY - rect.top) * canvas.height) / rect.height;
  let closest = null,
    distance = Infinity;
  for (const point of state.surfacePoints) {
    const candidate = (point.x - x) ** 2 + (point.y - y) ** 2;
    if (candidate < distance) {
      closest = point;
      distance = candidate;
    }
  }
  if (closest && distance <= 40 ** 2)
    $("#surface-probe").textContent =
      `Point (${closest.row}, ${closest.column}) · X = ${number(state.map.axes[0].values[closest.column])} ${state.map.axes[0].unit} · Y = ${number(state.map.axes[1].values[closest.row])} ${state.map.axes[1].unit} · Z = ${number(closest.value)} ${state.map.unit}`;
}
$("#definition-form").addEventListener("submit", (event) => {
  event.preventDefault();
  clearMap();
  state.mapsPage = 1;
  loadMaps(true);
});
for (const id of ["definition-id", "image-base", "address-shift"])
  $("#" + id).addEventListener("change", sourceChanged);
for (const mode of ["definition", "compare"]) {
  const search = () => loadOptions(mode).catch(report);
  $("#" + mode + "-search").addEventListener("click", search);
  $("#" + mode + "-filter").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      search();
    }
  });
}
$("#only-mapped").addEventListener("change", () => {
  state.mapsPage = 1;
  loadMaps();
});
$("#map-canvas").addEventListener("click", probeSurface);
$("#map-search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.mapsPage = 1;
  loadMaps();
});
$("#maps-prev").addEventListener("click", () => {
  state.mapsPage--;
  loadMaps();
});
$("#maps-next").addEventListener("click", () => {
  state.mapsPage++;
  loadMaps();
});
for (const button of document.querySelectorAll("[data-mode]"))
  button.addEventListener("click", () => {
    state.mode = button.dataset.mode;
    render();
  });
for (const id of ["map-slice", "show-delta", "map-rotation"])
  $("#" + id).addEventListener("input", render);
$("#compare-map").addEventListener("click", () => {
  if (state.targetName) loadMap(state.targetName);
});
for (const id of ["compare-id", "compare-base", "compare-shift"])
  $("#" + id).addEventListener("change", comparisonChanged);
$("#save-definition-link").addEventListener("click", async () => {
  try {
    await api(`/api/ecu/${digest}/calibration/link`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content,
      },
      body: JSON.stringify({
        definition_id: $("#definition-id").value,
        base_address: $("#image-base").value,
        address_shift: $("#address-shift").value,
      }),
    });
    report(new Error("Association mémorisée avec ses sources et la preuve EPK."), true);
  } catch (error) {
    report(error);
  }
});
$("#load-calibration-dtcs").addEventListener("click", () => {
  state.dtcPage = 1;
  loadDtcs();
});
$("#dtc-search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.dtcPage = 1;
  loadDtcs();
});
$("#dtc-prev").addEventListener("click", () => {
  state.dtcPage--;
  loadDtcs();
});
$("#dtc-next").addEventListener("click", () => {
  state.dtcPage++;
  loadDtcs();
});
start();
