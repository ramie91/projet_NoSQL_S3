const $ = (selector) => document.querySelector(selector);
let page = 1,
  sequence = 0;
function node(tag, text) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  return result;
}
async function load() {
  const current = ++sequence;
  try {
    const kind = $("#catalog-kind").value;
    const response = await fetch(
      `/api/calibration/catalog?${new URLSearchParams({ kind, q: $("#catalog-query").value, page })}`,
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Catalogue indisponible.");
    if (current !== sequence) return;
    $("#catalog-notice").hidden = true;
    const pairs = $("#reference-pairs");
    pairs.replaceChildren();
    for (const pair of data.reference_pairs) {
      const link = node("a");
      link.className = "reference-pair";
      link.href = `/ecu/${pair.firmware_id}/calibration?definition=${pair.definition_id}`;
      link.append(
        node("strong", pair.title),
        node(
          "small",
          pair.map_names.length
            ? pair.map_names.join(" · ")
            : "Explorer les paramètres décrits dans l’A2L",
        ),
      );
      pairs.append(link);
    }
    if (!pairs.children.length)
      pairs.append(
        node(
          "p",
          "Aucune paire de référence n’est encore présente. Importez vos lectures et leurs définitions depuis l’atelier.",
        ),
      );
    const body = $("#calibration-catalog-items");
    body.replaceChildren();
    for (const item of data.items) {
      const row = node("tr"),
        actions = node("td"),
        link = node(
          "a",
          kind === "odx"
            ? "Lire les DTC déclarés ↗"
            : kind === "a2l"
              ? "Télécharger la définition ↗"
              : "Ouvrir la calibration ↗",
        );
      link.className = "table-link";
      link.href =
        kind === "odx"
          ? `/ecu/${item.id}/diagnostics`
          : kind === "a2l"
            ? `/api/ecu/${item.id}/download`
            : `/ecu/${item.id}/calibration`;
      actions.append(link);
      row.append(
        node("td", item.filename),
        node(
          "td",
          `${(item.size_bytes / 1024).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} Kio`,
        ),
        actions,
      );
      body.append(row);
    }
    if (!data.items.length) {
      const row = node("tr"),
        cell = node("td", "Aucune source trouvée.");
      cell.colSpan = 3;
      row.append(cell);
      body.append(row);
    }
    $("#catalog-page").textContent =
      `${data.total} fichiers · page ${page} / ${Math.max(1, Math.ceil(data.total / data.page_size))}`;
    $("#catalog-prev").disabled = page <= 1;
    $("#catalog-next").disabled = page * data.page_size >= data.total;
  } catch (error) {
    if (current === sequence) {
      $("#catalog-notice").textContent = error.message;
      $("#catalog-notice").hidden = false;
    }
  }
}
$("#calibration-catalog-form").addEventListener("submit", (event) => {
  event.preventDefault();
  page = 1;
  load();
});
$("#catalog-kind").addEventListener("change", () => {
  page = 1;
  load();
});
$("#catalog-prev").addEventListener("click", () => {
  page--;
  load();
});
$("#catalog-next").addEventListener("click", () => {
  page++;
  load();
});
load();
