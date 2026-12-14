const catalog = window.feedCatalog;
const byId = (id) => document.getElementById(id);
const format = new Intl.NumberFormat("ru-RU");
const compare = new Intl.Collator("ru", { numeric: true }).compare;
const pageSize = 25;
const statusLabels = { free: "Свободно", booked: "Бронь" };
let selected, downloadUrl, page = 1;

function node(tag, value, className) {
  const element = document.createElement(tag);
  if (value !== undefined) element.textContent = value;
  if (className) element.className = className;
  return element;
}

function externalLink(title, href) {
  const link = node("a", title);
  link.href = href;
  link.target = "_blank";
  link.rel = "noopener";
  return link;
}

function included(project) {
  return (project.counts.free || 0) + (project.counts.booked || 0);
}

function showPlan(row) {
  const image = byId("plan-image");
  const error = byId("plan-error");
  error.hidden = true;
  image.hidden = false;
  image.onerror = () => {
    image.hidden = true;
    error.hidden = false;
  };
  image.src = row.plan;
  byId("plan-source").href = row.planSource || row.plan;
  byId("plan-title").textContent = "Помещение № " + row.number;
  byId("plan-dialog").showModal();
}

function lotRow(row, objects) {
  const tr = node("tr");
  const lot = node("td");
  const number = node(row.plan ? "button" : "strong", "№ " + row.number);
  if (row.plan) {
    number.type = "button";
    number.setAttribute("aria-label", "Планировка помещения № " + row.number);
    number.addEventListener("click", () => showPlan(row));
  }
  lot.append(number, node("small", "Корпус " + row.building));
  const house = node("td");
  if (objects.has(row.object)) {
    house.append(externalLink(row.object, objects.get(row.object).portal));
  } else {
    house.textContent = "·";
  }
  const exportStatus = node("td");
  exportStatus.append(node("span", row.reason ? catalog.reasons[row.reason] : statusLabels[row.status],
    row.reason ? "tag" : "tag export"));
  tr.append(lot, house, node("td", row.entrance || "·"), node("td", row.floor ?? "·"),
    node("td", row.area ? format.format(row.area) + " м²" : "·"),
    node("td", row.price ? format.format(row.price) + " ₽" : "·"), exportStatus);
  return tr;
}

function filterLots() {
  const query = byId("query").value.trim().toLowerCase();
  const building = byId("building").value;
  const status = byId("status").value;
  const sort = byId("sort").value;
  const rows = selected.rows.filter((row) => {
    if ((query && !row.number.toLowerCase().includes(query)) || (building && building !== row.building)) return false;
    if (status === "all") return true;
    if (status === "excluded") return Boolean(row.reason);
    return !row.reason && (status === "in" || status === row.status);
  });
  rows.sort((a, b) => (sort === "number" ? compare(a.number, b.number) : (a[sort] ?? Infinity) - (b[sort] ?? Infinity))
    || compare(a.building, b.building) || a.id - b.id);

  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  page = Math.min(page, pages);
  const offset = (page - 1) * pageSize;
  const objects = new Map(selected.objects.map((object) => [object.id, object]));
  byId("lots").replaceChildren(...rows.slice(offset, offset + pageSize).map((row) => lotRow(row, objects)));
  byId("result-count").textContent = rows.length
    ? format.format(offset + 1) + "–" + format.format(Math.min(offset + pageSize, rows.length)) + " из " + format.format(rows.length)
    : "0 помещений";
  byId("empty").hidden = Boolean(rows.length);
  byId("pagination").hidden = pages <= 1;
  byId("prev").disabled = page === 1;
  byId("next").disabled = page === pages;
  byId("page").textContent = page + " / " + pages;
}

function showProject(project, navigate) {
  selected = project;
  byId("inventory").hidden = false;
  for (const card of byId("project-list").children) {
    card.setAttribute("aria-current", String(card.dataset.project === project.key));
  }
  byId("project-title").textContent = project.name;
  byId("address").textContent = project.address;
  const count = included(project);
  byId("project-coverage").textContent = format.format(count) + " из " + format.format(project.rows.length) + " лотов в XML";
  if (downloadUrl) URL.revokeObjectURL(downloadUrl);
  const open = byId("open-xml");
  const download = byId("download-xml");
  open.hidden = download.hidden = !project.file;
  if (project.file) {
    open.href = "feeds/" + project.file;
    downloadUrl = URL.createObjectURL(new Blob([catalog.xml[project.file]], { type: "application/xml" }));
    download.href = downloadUrl;
    download.download = project.file;
  } else {
    downloadUrl = null;
    open.removeAttribute("href");
    download.removeAttribute("href");
  }

  byId("sources").hidden = !project.objects.length;
  byId("sources").open = false;
  byId("source-list").replaceChildren(...project.objects.map((object) => {
    const row = node("li");
    row.append(externalLink("ЕИСЖС № " + object.id, object.portal), " · ",
      externalLink("ПД № " + object.declaration + " от " + object.date, object.pdf));
    return row;
  }));

  const buildings = [...new Set(project.rows.map((row) => row.building))].sort(compare);
  byId("building").replaceChildren(new Option("Все корпуса", ""), ...buildings.map((value) => new Option(value, value)));
  byId("query").value = "";
  byId("status").value = "all";
  byId("sort").value = "number";
  page = 1;
  filterLots();
  if (navigate) {
    history.replaceState(null, "", "#" + project.key);
    byId("project-title").focus({ preventScroll: true });
    byId("inventory").scrollIntoView();
  }
}

function projectCard(project) {
  const card = node("button", undefined, project.cover ? "project-card" : "project-card text-only");
  card.type = "button";
  card.dataset.project = project.key;
  if (project.cover) {
    const cover = node("img", undefined, "cover");
    cover.loading = "lazy";
    cover.decoding = "async";
    cover.alt = "";
    cover.src = project.cover;
    card.append(cover);
  }
  const label = node("span", undefined, "project-label");
  const name = node("strong", project.name);
  const arrow = node("span", "↘");
  arrow.setAttribute("aria-hidden", "true");
  name.append(arrow);
  const count = included(project);
  const coverage = node("small", !count ? "Требуется сверка" :
    format.format(count) + " из " + format.format(project.rows.length) + " в XML",
    count ? "coverage" : "coverage pending");
  label.append(name);
  if (project.project_class) label.append(node("small", project.project_class, "project-class"));
  label.append(coverage);
  card.append(label);
  card.addEventListener("click", () => showProject(project, true));
  return card;
}

function init() {
  if (!catalog) {
    byId("load-error").hidden = false;
    return;
  }
  const projects = catalog.projects;
  const exported = projects.reduce((total, project) => total + included(project), 0);
  const inventory = projects.reduce((total, project) => total + project.rows.length, 0);
  const date = new Intl.DateTimeFormat("ru-RU", { dateStyle: "long", timeStyle: "short", timeZone: "Europe/Moscow" });
  const sourceDate = catalog.source_updated || catalog.generated;
  byId("updated").textContent = (catalog.source_updated ? "Данные каталога от " : "Выгрузка от ")
    + date.format(new Date(sourceDate)) + " МСК";
  byId("project-count").textContent = format.format(projects.length) + " проектов · " + format.format(inventory) + " лотов";
  for (const [label, value] of [["XML-фидов", projects.filter((project) => project.file).length],
    ["Лотов в XML", exported], ["Вне XML", inventory - exported]]) {
    const stat = node("div");
    stat.append(node("dt", label), node("dd", format.format(value)));
    byId("stats").append(stat);
  }

  byId("project-list").replaceChildren(...projects.map(projectCard));
  const projectFromHash = () => projects.find((project) => "#" + project.key === location.hash);
  showProject(projectFromHash() || projects[0], false);
  byId("hero-project").addEventListener("click", (event) => {
    event.preventDefault();
    const project = projects.find((entry) => entry.key === "assambleya");
    if (project) showProject(project, true);
  });
  window.addEventListener("hashchange", () => {
    const project = projectFromHash();
    if (project) showProject(project, false);
  });

  byId("filters").addEventListener("submit", (event) => event.preventDefault());
  byId("filters").addEventListener("input", () => {
    page = 1;
    filterLots();
  });
  byId("prev").addEventListener("click", () => {
    page -= 1;
    filterLots();
  });
  byId("next").addEventListener("click", () => {
    page += 1;
    filterLots();
  });
}
init();
