const audit = window.feedCatalog?.plan_audit;
const el = (id) => document.getElementById(id);
const fmt = new Intl.NumberFormat("ru-RU");
const pageSize = 24;
let page = 1;

function item(result) {
  const panel = document.createElement("article");
  panel.className = "audit-item";
  if (result.file) {
    const link = document.createElement("a");
    link.href = "plans/" + result.file;
    link.target = "_blank";
    link.rel = "noopener";
    const preview = document.createElement("img");
    preview.src = link.href;
    preview.alt = "Открыть JPG планировки";
    preview.loading = "lazy";
    link.append(preview);
    panel.append(link);
  }
  const description = document.createElement("p");
  description.textContent = result.error || result.width + " × " + result.height + " px";
  const source = document.createElement("a");
  source.href = result.source;
  source.target = "_blank";
  source.rel = "noopener";
  source.textContent = "Исходный SVG ↗";
  panel.append(description, source);
  return panel;
}

function render() {
  const filter = el("audit-filter").value;
  const rows = audit.files.filter((row) => filter === "all" || Boolean(row.error) === (filter === "error"));
  const pages = Math.ceil(rows.length / pageSize);
  const offset = (page - 1) * pageSize;
  el("audit-results").replaceChildren(...rows.slice(offset, offset + pageSize).map(item));
  el("audit-count").textContent = rows.length
    ? fmt.format(offset + 1) + "–" + fmt.format(Math.min(offset + pageSize, rows.length)) + " из " + fmt.format(rows.length)
    : "Планировок с таким результатом нет";
  el("audit-pagination").hidden = pages <= 1;
  el("audit-prev").disabled = page === 1;
  el("audit-next").disabled = page >= pages;
  el("audit-page").textContent = page + " / " + pages;
}

if (audit) {
  el("audit-summary").textContent = fmt.format(audit.passed) + " из " + fmt.format(audit.total) + " файлов прошли проверку";
  el("audit-filter").addEventListener("change", () => { page = 1; render(); });
  el("audit-prev").addEventListener("click", () => { page -= 1; render(); });
  el("audit-next").addEventListener("click", () => { page += 1; render(); });
  render();
} else {
  el("audit-summary").textContent = "Отчет появится после подготовки планировок.";
  el("audit-filter").disabled = true;
}
