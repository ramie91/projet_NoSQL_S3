const $ = (selector) => document.querySelector(selector);
const digest = document.body.dataset.ecuId;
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
    const response = await fetch(
      `/api/ecu/${digest}/diagnostics?${new URLSearchParams({ q: $("#diagnostics-query").value, page })}`,
    );
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Description indisponible.");
    if (current !== sequence) return;
    $("#diagnostics-notice").hidden = true;
    $("#diagnostics-count").textContent =
      `${data.dtc_count} DTC · ${data.selector_count} sélecteur(s)`;
    $("#diagnostics-summary").textContent =
      `${data.notice} ${data.reference_count} référence(s) à des DTC.`;
    const table = node("table"),
      head = node("tr");
    for (const label of ["Code affiché", "Code numérique", "Description", "Variante / identifiant"])
      head.append(node("th", label));
    table.append(head);
    for (const item of data.items) {
      const row = node("tr");
      row.append(
        node("td", item.display_code || "Non déclaré"),
        node("td", `${item.numeric_code} · ${item.numeric_hex}`),
        node("td", item.description || item.short_name),
        node("td", `${item.layer} · ${item.id}${item.is_selector ? " · sélecteur générique" : ""}`),
      );
      table.append(row);
    }
    $("#diagnostics-table").replaceChildren(
      data.items.length
        ? table
        : node(
            "p",
            "Aucun DTC défini directement dans cette sélection. Des définitions peuvent se trouver dans des fichiers référencés.",
          ),
    );
    $("#diagnostics-page").textContent =
      `${data.total} résultat(s) · page ${page} / ${Math.max(1, Math.ceil(data.total / data.page_size))}`;
    $("#diagnostics-prev").disabled = page <= 1;
    $("#diagnostics-next").disabled = page * data.page_size >= data.total;
  } catch (error) {
    if (current === sequence) {
      $("#diagnostics-notice").textContent = error.message;
      $("#diagnostics-notice").hidden = false;
    }
  }
}
$("#diagnostics-search").addEventListener("submit", (event) => {
  event.preventDefault();
  page = 1;
  load();
});
$("#diagnostics-prev").addEventListener("click", () => {
  page--;
  load();
});
$("#diagnostics-next").addEventListener("click", () => {
  page++;
  load();
});
load();
