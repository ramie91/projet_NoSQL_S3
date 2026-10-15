const $ = (selector) => document.querySelector(selector);
let page = 1,
  requestId = 0,
  modelRequest = 0;
const labels = { full_bdm: "Full BDM", bdm: "BDM", obd: "OBD", unspecified: "Non précisée" };
const assetLabels = {
  binary: "Données binaires",
  archive: "Archive",
  definition: "Définition de calibration",
  project: "Projet propriétaire",
  firmware_text: "Firmware texte",
};
function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
async function api(path) {
  const response = await fetch(path);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Chargement impossible.");
  return data;
}
function report(error) {
  $("#vehicle-notice").hidden = false;
  $("#vehicle-notice").textContent = error.message;
}
function size(bytes) {
  return bytes >= 1e6 ? `${(bytes / 1e6).toFixed(2)} Mo` : `${(bytes / 1000).toFixed(1)} Ko`;
}
async function loadModels() {
  const id = ++modelRequest,
    make = $("#vehicle-make").value,
    select = $("#vehicle-model");
  select.replaceChildren(new Option(make ? "Tous les modèles" : "Choisissez une marque", ""));
  select.disabled = true;
  if (make) {
    const models = await api(`/api/ecu/vehicles?make=${encodeURIComponent(make)}`);
    if (id !== modelRequest) return;
    for (const model of models)
      select.add(new Option(`${model.name} (${model.count})`, model.name));
    select.disabled = false;
  }
  page = 1;
  await loadFiles();
}
async function loadFiles() {
  const id = ++requestId;
  const make = $("#vehicle-make").value,
    model = $("#vehicle-model").value;
  const params = new URLSearchParams({
    make,
    model,
    read_type: $("#vehicle-reading").value,
    q: $("#vehicle-search").value,
    page,
  });
  const data = await api(`/api/ecu?${params}`);
  if (id !== requestId) return;
  $("#vehicle-notice").hidden = true;
  $("#vehicle-title").textContent =
    [make, model].filter(Boolean).join(" · ") || "Toutes les lectures";
  $("#vehicle-total").textContent = `${data.total.toLocaleString("fr-FR")} fichier(s)`;
  const list = $("#vehicle-list");
  list.replaceChildren();
  for (const record of data.items) {
    const row = element("tr"),
      name = element("td", record.filename),
      origin = element("small", record.source_path || record.source_group);
    name.append(element("small", assetLabels[record.asset_type] || "Fichier ECU"), origin);
    const action = element("td"),
      download = element("a", "Télécharger ↗");
    download.href = `/api/ecu/${record.id}/download`;
    download.className = "table-link";
    const analysis = element("a", "ID ECU & courbes théoriques");
    analysis.href = `/ecu/${record.id}/analysis`;
    analysis.className = "table-link";
    action.append(analysis, element("br"));
    name.append(
      element(
        "small",
        record.ecu_identity?.family
          ? `ECU probable : ${record.ecu_identity.family}`
          : "ECU non identifié",
      ),
    );
    if (record.viewer_available !== false) {
      const view = element("a", "Ouvrir le visualiseur");
      view.href = `/ecu/${record.id}`;
      view.className = "table-link";
      action.append(view, element("br"));
    } else {
      const info = element("small", "Téléchargement seul");
      info.title = record.asset_notice || "Téléchargement disponible";
      info.className = "muted";
      action.append(info, element("br"));
    }
    action.append(download);
    row.append(
      name,
      element(
        "td",
        `${record.vehicle_make || "Marque non identifiée"} / ${record.vehicle_model || "Modèle non identifié"}`,
      ),
      element("td", labels[record.read_type]),
      element("td", size(record.size_bytes)),
      action,
    );
    list.append(row);
  }
  if (!list.children.length) {
    const row = element("tr"),
      cell = element("td", "Aucune lecture pour ces filtres.");
    cell.colSpan = 5;
    row.append(cell);
    list.append(row);
  }
  $("#vehicle-page").textContent = `Page ${page} / ${Math.max(1, Math.ceil(data.total / 50))}`;
  $("#vehicle-prev").disabled = page === 1;
  $("#vehicle-next").disabled = page * 50 >= data.total;
}
$("#vehicle-make").addEventListener("change", () => loadModels().catch(report));
for (const selector of ["#vehicle-model", "#vehicle-reading"])
  $(selector).addEventListener("change", () => {
    page = 1;
    loadFiles().catch(report);
  });
$("#vehicle-form").addEventListener("submit", (event) => {
  event.preventDefault();
  page = 1;
  loadFiles().catch(report);
});
$("#vehicle-prev").addEventListener("click", () => {
  page--;
  loadFiles().catch(report);
});
$("#vehicle-next").addEventListener("click", () => {
  page++;
  loadFiles().catch(report);
});
async function start() {
  const makes = await api("/api/ecu/vehicles");
  for (const make of makes)
    $("#vehicle-make").add(new Option(`${make.name} (${make.count})`, make.name));
  await loadFiles();
}
start().catch(report);
