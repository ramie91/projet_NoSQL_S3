const $ = (selector) => document.querySelector(selector),
  digest = document.body.dataset.ecuId;
let currentCurve = null;
const statusLabels = {
  unknown: "Non identifié",
  probable: "Probable · nom/dossier",
  supported_by_content: "Indices présents dans le contenu",
  conflict: "Indices contradictoires",
};
const sourceLabels = {
  "filename/path": "Nom / chemin",
  file_content: "Contenu du fichier",
  definition_text: "Texte de définition",
};
const kindLabels = {
  family: "Famille ECU",
  bosch_reference: "Référence Bosch",
  software_reference: "Référence logicielle",
  vag_reference: "Référence VAG",
  hardware_declared: "HW indiqué",
  software_declared: "SW indiqué",
  a2l_epk: "EPK A2L",
  a2l_ecu: "ECU déclaré dans l’A2L",
};
const number = (value) =>
  new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 1 }).format(value);
function el(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function api(path, body) {
  const options = body
    ? {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": $('meta[name="csrf-token"]').content,
        },
        body: JSON.stringify(body),
      }
    : {};
  const response = await fetch(path, options),
    data = await response.json();
  if (!response.ok) throw new Error(data.error || "Analyse indisponible.");
  return data;
}
function report(error) {
  $("#analysis-notice").hidden = false;
  $("#analysis-notice").textContent = error.message;
}
function svgEl(tag, attrs, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}
function plot(selector, points, key, label, color) {
  const width = 580,
    height = 275,
    left = 58,
    right = 20,
    top = 20,
    bottom = 45,
    min = points[0].rpm,
    max = points.at(-1).rpm,
    yMax = Math.max(1, ...points.map((p) => p[key])) * 1.1;
  const x = (rpm) => left + ((rpm - min) / (max - min)) * (width - left - right),
    y = (value) => height - bottom - (value / yMax) * (height - top - bottom),
    svg = svgEl("svg", {
      viewBox: `0 0 ${width} ${height}`,
      role: "img",
      "aria-label": `${label}, simulation théorique selon le régime moteur`,
    });
  for (let i = 0; i <= 4; i++) {
    const value = (yMax * i) / 4,
      rpm = min + ((max - min) * i) / 4;
    svg.append(
      svgEl("line", {
        x1: left,
        x2: width - right,
        y1: y(value),
        y2: y(value),
        stroke: "#303946",
        "stroke-dasharray": "3 5",
      }),
      svgEl(
        "text",
        { x: left - 9, y: y(value) + 4, fill: "#9ea9b7", "font-size": 11, "text-anchor": "end" },
        number(value),
      ),
      svgEl(
        "text",
        { x: x(rpm), y: height - 22, fill: "#9ea9b7", "font-size": 11, "text-anchor": "middle" },
        Math.round(rpm),
      ),
    );
  }
  svg.append(
    svgEl("polyline", {
      points: points.map((p) => `${x(p.rpm)},${y(p[key])}`).join(" "),
      fill: "none",
      stroke: color,
      "stroke-width": 2.5,
      "stroke-dasharray": "6 3",
    }),
    svgEl(
      "text",
      { x: width - right, y: height - 3, fill: "#9ea9b7", "font-size": 10, "text-anchor": "end" },
      "RÉGIME · tr/min",
    ),
  );
  $(selector).replaceChildren(svg);
}
function showCurve(curve) {
  currentCurve = curve;
  $("#analysis-notice").hidden = true;
  $("#export-performance").disabled = !curve;
  if (!curve) {
    $("#curve-basis").textContent =
      "Puissance nominale absente ou ambiguë : aucune courbe automatique. Renseignez des valeurs vérifiées pour simuler une forme de courbe.";
    return;
  }
  curve.container_sha256 = digest;
  const labels = {
    filename_power_generic_engine_model:
      "Estimation générique à partir de la puissance indiquée dans le nom — confiance faible",
    manufacturer_nominal_specs_interpolation:
      "Interpolation de caractéristiques constructeur — association au fichier à confirmer",
    user_parameters: "Simulation à partir de vos paramètres — non vérifiée contre le firmware",
  };
  $("#curve-basis").textContent = labels[curve.basis];
  $("#curve-assumptions").replaceChildren(...curve.assumptions.map((text) => el("li", text)));
  const source = $("#curve-source");
  source.replaceChildren();
  if (curve.source?.url) {
    const link = el("a", curve.source.title);
    link.href = curve.source.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.className = "table-link";
    source.append("Source nominale : ", link);
  } else if (curve.source?.claim)
    source.textContent = `Source non vérifiée : ${curve.source.claim}, dans le nom ou le chemin.`;
  plot("#power-plot", curve.points, "power_ch", "Puissance en chevaux métriques", "#e9ae54");
  plot("#torque-plot", curve.points, "torque_nm", "Couple en newton-mètres", "#79d9b0");
  $("#curve-summary").textContent =
    `Maxima simulés : ${number(Math.max(...curve.points.map((p) => p.power_ch)))} ch · ${number(Math.max(...curve.points.map((p) => p.torque_nm)))} Nm. Ces maxima dépendent des hypothèses ci-dessus.`;
  for (const [key, value] of Object.entries(curve.parameters))
    $("#performance-form").elements[key].value = Number(value.toFixed(3));
}
async function start() {
  const data = await api(`/api/ecu/${digest}/analysis`),
    identity = data.identity;
  $("#identity-title").textContent = identity.family
    ? `${identity.manufacturer || "ECU"} · ${identity.family}`
    : "ECU à identifier";
  $("#identity-status").textContent = statusLabels[identity.status];
  const list = $("#identity-summary");
  for (const [label, value] of [
    ["Famille", identity.family || identity.family_candidates.join(" / ") || "Non identifiée"],
    ["Fabricant supposé", identity.manufacturer || "Non identifié"],
    ["SHA-256 du fichier", digest],
  ])
    list.append(el("dt", label), el("dd", value));
  for (const ref of identity.references.slice(0, 12))
    list.append(el("dt", kindLabels[ref.kind] || ref.kind), el("dd", ref.value));
  $("#identity-scan").textContent =
    `${number(identity.scanned_bytes / 1024)} Kio analysés${identity.scan_truncated ? " · début et fin du fichier, analyse partielle" : " · fichier complet"}.`;
  const table = el("table"),
    head = el("tr");
  table.className = "ecu-table";
  for (const label of ["Indice", "Valeur", "Source", "Position"]) head.append(el("th", label));
  table.append(head);
  for (const item of [...identity.evidence, ...identity.references]) {
    const row = el("tr");
    for (const value of [
      kindLabels[item.kind] || item.kind,
      item.value,
      sourceLabels[item.source] || item.source,
      item.offset === null ? "—" : "0x" + item.offset.toString(16).toUpperCase(),
    ])
      row.append(el("td", value));
    table.append(row);
  }
  $("#identity-evidence").replaceChildren(table);
  const related = $("#related-definitions");
  if (!data.related_definitions.length)
    related.textContent =
      "Aucune définition du catalogue ne partage une référence identifiée. La famille seule ne suffit pas pour associer un A2L.";
  for (const item of data.related_definitions) {
    const p = el("p"),
      link = el("a", item.filename);
    link.className = "table-link";
    link.href = `/ecu/${item.id}/analysis`;
    p.append(
      link,
      ` · références partagées : ${item.shared_references.join(", ")} · compatibilité non vérifiée`,
    );
    related.append(p);
  }
  showCurve(data.theoretical_curve);
  if (data.reference_candidates.length) {
    $("#reference-section").hidden = false;
    $("#reference-notice").textContent = data.reference_notice;
    for (const ref of data.reference_candidates)
      $("#engine-reference").add(new Option(ref.name, ref.id));
  }
}
$("#performance-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button");
  button.disabled = true;
  try {
    const parameters = Object.fromEntries(
      [...new FormData(event.target)].map(([key, value]) => [key, Number(value)]),
    );
    showCurve(await api(`/api/ecu/${digest}/performance`, { parameters }));
  } catch (error) {
    report(error);
  } finally {
    button.disabled = false;
  }
});
$("#apply-reference").addEventListener("click", async () => {
  const button = $("#apply-reference");
  button.disabled = true;
  try {
    showCurve(
      await api(`/api/ecu/${digest}/performance`, { reference_id: $("#engine-reference").value }),
    );
  } catch (error) {
    report(error);
  } finally {
    button.disabled = false;
  }
});
$("#export-performance").addEventListener("click", () => {
  if (!currentCurve) return;
  const url = URL.createObjectURL(
      new Blob([JSON.stringify(currentCurve, null, 2)], { type: "application/json" }),
    ),
    link = el("a");
  link.href = url;
  link.download = `simulation-${digest.slice(0, 12)}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
start().catch(report);
