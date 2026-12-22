"use strict";
const $ = id => document.getElementById(id);
function tag(name, cls = "", text) {
  const node = document.createElement(name);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = text;
  return node;
}
function btn(label, onClick, cls = "") {
  const el = tag("button", cls, label);
  el.type = "button";
  el.onclick = protect(onClick);
  return el;
}
let timer, home, active, dirty = false;
const chosen = new Set();
const storageKey = cfg.kind + "-session";
function message(text, error = false) {
  clearTimeout(timer);
  $("notice").textContent = text;
  $("notice").className = error ? "alert" : "";
  $("notice").hidden = !text;
  if (text) timer = setTimeout(() => message(""), error ? 8500 : 3900);
}
function protect(fn) {
  return async ev => {
    ev.preventDefault();
    const el = ev.currentTarget;
    if (el.tagName === "BUTTON") el.disabled = true;
    try { await fn(ev); } catch (e) { message(e.message, true); }
    finally { if (el.tagName === "BUTTON") el.disabled = false; }
  };
}
async function request(path, method = "GET", data, binary = false) {
  const headers = {};
  const token = sessionStorage.getItem(storageKey);
  if (token) headers.Authorization = "Bearer " + token;
  const form = data instanceof FormData;
  if (data && !form) headers["Content-Type"] = "application/json";
  const res = await fetch("/api/" + path, { method, headers, body: form ? data : JSON.stringify(data) });
  if (res.status === 401) {
    sessionStorage.removeItem(storageKey);
    $("login").hidden = false;
    $("space").hidden = true;
  }
  if (!res.ok) {
    const problem = await res.json().catch(() => null);
    throw new Error(problem?.detail || "Сервер не смог выполнить запрос. Код " + res.status);
  }
  return binary ? res.blob() : res.json();
}
async function download(path, name) {
  if (dirty) throw new Error("Сохраните изменения перед скачиванием.");
  const blob = await request(path, "GET", undefined, true);
  const a = tag("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
function mayLeave() {
  return !dirty || confirm("Оставить несохранённые изменения и выйти из редактора?");
}
window.onbeforeunload = e => { if (dirty) { e.preventDefault(); e.returnValue = true; } };
function view(section, tab) {
  dirty = false;
  $("apiKey").value="";
  message("");
  for (const id of ["list", "result", "create", "rooms", "aiPanel"]) $(id).hidden = id !== section;
  for (const id of ["history", "new", "sessions", "settings"]) $(id).classList.toggle("current", id === tab);
  window.scrollTo(0, 0);
}
function hero(title, text, ...buttons) {
  const header = tag("div", "bar hero"), intro = tag("div"), menu = tag("div", "menu");
  intro.append(tag("h1", "", title), tag("p", "", text));
  menu.append(...buttons);
  header.append(intro, menu);
  return header;
}
function library() {
  $("library").replaceChildren();
  $("selected").textContent = "Выбрано " + chosen.size;
  for (const file of home.library) {
    const row = tag("div", "bar file"), label = tag("label", "check"), input = tag("input");
    input.type = "checkbox"; input.checked = chosen.has(file.id);
    input.onchange = () => {
      if (input.checked && chosen.size >= 6) {
        input.checked = false;
        return message("Можно выбрать до шести материалов.", true);
      }
      if (input.checked) chosen.add(file.id); else chosen.delete(file.id);
      $("selected").textContent = "Выбрано " + chosen.size;
    };
    const name = tag("span", "", file.name);
    name.append(tag("small", "", file.chars.toLocaleString("ru") + " знаков"));
    label.append(input, name);
    const remove = btn("×", async () => {
      if (!confirm("Удалить из архива " + file.name + "? В сохранённых работах останутся цитаты.")) return;
      await request("sources/" + file.id, "DELETE");
      chosen.delete(file.id);
      await refresh();
    }, "quiet danger");
    remove.setAttribute("aria-label", "Удалить " + file.name);
    row.append(label, remove);
    $("library").append(row);
  }
}
function engineChanged() {
  const cloud = $("engine").value !== "local";
  const campus=$("engine").value==="campus";
  $("provider").textContent=campus?"локальную модель "+home.model+" ("+home.base+")":$("engine").value==="orca"?"OrcaRouter":"Vultr";
  if (product.engine) product.engine(cloud,campus);
  $("consent").checked = false;
  $("badge").textContent = campus?"Локальный ИИ":cloud?"Внешний ИИ":"На этом компьютере";
  $("need").hidden = !cloud || home.engines.includes($("engine").value);
  $("warning").hidden = !cloud || !$("need").hidden;
  $("consent").required = !$("warning").hidden;
  $("generate").disabled = !$("need").hidden;
}
async function refresh() {
  const first=!home;
  home = await request("home");
  if(first)$("engine").value=home.default;
  for (const id of chosen) if (!home.library.some(f => f.id === id)) chosen.delete(id);
  library();
  engineChanged();
  $("login").hidden = true;
  $("logout").hidden = $("space").hidden = false;
}
$("login").onsubmit = protect(async () => {
  const data = await request("login", "POST", { password: $("password").value });
  $("password").value = "";
  sessionStorage.setItem(storageKey, data.token);
  await refresh();
  message("");
});
$("logout").onclick = protect(async () => {
  if (!mayLeave()) return;
  await request("logout", "POST");
  dirty = false;
  sessionStorage.removeItem(storageKey);
  location.reload();
});
$("upload").onchange = protect(async () => {
  const files = Array.from($("upload").files);
  $("upload").value = "";
  try {
    for (const file of files) {
      const body = new FormData();
      body.append("file", file);
      const data = await request("sources", "POST", body);
      if (chosen.size < 6) chosen.add(data.id);
    }
    message("Файлы в архиве. Проверьте выбор источников.");
  } finally { await refresh(); }
});
$("engine").onchange = engineChanged;
$("example").onclick = () => {
  if (($("notes").value || chosen.size || $("title").value) && !confirm("Заменить параметры и выбор файлов учебным примером? Архив сохранится.")) return;
  $("brief").reset();
  $("engine").value=home.default;
  chosen.clear();
  library();
  $("count").value = cfg.count;
  $("minutes").value = cfg.minutes;
  $("title").value = "Помогают ли подсказки ИИ учиться?";
  $("notes").value = home.example;
  engineChanged();
};
$("brief").onsubmit = protect(async () => {
  const action = $("generate");
  action.disabled = true;
  action.textContent = "Подготовка…";
  try {
    const data = await request("work", "POST", {
      ...(product.options ? product.options() : {}),
      title: $("title").value, audience: $("group").value, notes: $("notes").value, sources: [...chosen],
      count: +$("count").value, minutes: +$("minutes").value, engine: $("engine").value, consent: $("consent").checked
    });
    editor(data);
  } finally {
    action.textContent = product.action;
    engineChanged();
  }
});
function fmt(seconds) {
  return new Date(seconds * 1000).toLocaleString("ru", { dateStyle: "medium", timeStyle: "short" });
}
async function historyView() {
  await refresh();
  view("list", "history");
  const rows = tag("div", "stack");
  for (const item of home.works) {
    const row = tag("div", "bar card history");
    const open = btn(item.title, async () => editor(await request("work/" + item.id)), "rowlink");
    open.append(tag("small", "", fmt(item.created) + " · Версия " + item.revision));
    row.append(open, btn("Удалить", async () => {
      if (!confirm("Удалить эту работу вместе с её фрагментами?")) return;
      await request("work/" + item.id, "DELETE");
      await historyView();
    }, "quiet danger"));
    rows.append(row);
  }
  $("list").replaceChildren(hero("Мои работы", home.works.length ? "Откройте сохранённую версию для правки или скачивания." : "Здесь появятся созданные материалы.",
    btn("К подготовке", () => view("create", "new"), "soft")), rows);
}
function changed() {
  dirty = true;
  $("save").textContent = "Сохранить правки";
  $("save").disabled = false;
}
function field(name, item, key, max, rows = 0, onChange = null) {
  const label = tag("label", "", name), inp = tag(rows ? "textarea" : "input");
  if (rows) inp.rows = rows;
  if (typeof item[key] === "number") {
    inp.type = "number"; inp.min = 1; inp.max = max;
  } else inp.maxLength = max;
  inp.value = item[key];
  inp.oninput = () => {
    item[key] = inp.type === "number" ? +inp.value : inp.value;
    changed();
    if (onChange) onChange();
  };
  label.append(inp);
  return label;
}
function evidence(item) {
  const details = tag("details");
  const summary = tag("summary"), quote = tag("blockquote"), sel = tag("select");
  sel.setAttribute("aria-label", "Опорный фрагмент");
  for (const f of active.facts) sel.add(new Option("[" + f.ref + "] " + f.text.slice(0, 60), f.ref));
  sel.value = item.ref;
  function show() {
    const f = active.facts.find(r => r.ref === item.ref);
    summary.textContent = "Источник [" + f.ref + "]  " + f.name + " · " + f.location;
    quote.textContent = f.text;
  }
  sel.onchange = () => { item.ref = +sel.value; show(); changed(); };
  show();
  details.append(summary, quote, sel);
  return details;
}
function editor(data) {
  active = data;
  view("result", "history");
  const opt = data.options, grid = tag("div", "grid"), items = tag("div", "stack"), side = tag("aside", "stack sticky");
  const path = "work/" + data.id;
  const save = btn("Сохранено", async () => {
    const updated = await request(path, "PUT", { revision: data.revision, result: data.result });
    editor(updated);
    message("Правки сохранены. Файлы обновлены.");
  }, "primary");
  save.id = "save"; save.disabled = true;
  const subtitle = opt.audience + "  ·  " + opt.minutes + " мин  ·  " + (opt.engine === "local" ? "Локальная обработка" : opt.engine==="campus"?"Локальный ИИ":"DeepSeek 1214") + "  ·  Версия " + data.revision;
  const header = hero(data.title, subtitle, btn("Мои работы", () => mayLeave() && historyView()), save);
  data.result.items.forEach((item, index) => {
    const card = tag("article", "card stack");
    card.append(tag("div", "tag", cfg.item + " " + (index + 1) + "  /  " + opt.count));
    product.edit(card, item, index);
    if (item.ref) card.append(evidence(item));
    items.append(card);
  });
  const files = tag("div", "card stack");
  files.append(tag("h2", "", "Скачать материалы"));
  for (const [file, name] of product.files) {
    files.append(btn(name + " · " + file.split(".").pop().toUpperCase(), () => download(path + "/file/" + file, file)));
  }
  files.append(btn("Весь комплект · ZIP", () => download(path + "/file/bundle.zip", "bundle.zip"), "soft"));
  const trace = tag("div", "card stack guide");
  trace.append(tag("h2", "", "Этапы работы"));
  for (const line of data.trace) trace.append(tag("div", "small", line));
  trace.append(tag("b", "small", "Перед занятием сверьте содержание с источниками."));
  if (product.publish) side.append(product.publish(data));
  if (product.appearance) side.append(product.appearance(data));
  side.append(files, trace);
  grid.append(items, side);
  $("result").replaceChildren(header, grid);
}
$("new").onclick = () => { if (mayLeave()) view("create", "new"); };
$("history").onclick = protect(() => mayLeave() && historyView());
if (product.rooms) {
  $("sessions").hidden = false;
  $("sessions").onclick = protect(() => mayLeave() && product.rooms());
}
for (const name of ["unit", "intro", "sub", "hint"]) $(name).textContent = cfg[name];
Object.assign($("count"), { value: cfg.count, min: cfg.min, max: cfg.max });
$("minutes").value = cfg.minutes;
$("generate").textContent = product.action;
for (const [file, label] of product.files) {
  const row = tag("div", "check");
  row.append(tag("span", "pill", file.split(".").pop().toUpperCase()), label);
  $("benefits").append(row);
}
if (product.init) product.init();
if (sessionStorage.getItem(storageKey)) refresh().catch(e => message(e.message, true));
