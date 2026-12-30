/* 局域网在线协作工具 · 任务 / 表格 / 文档（原生 JS，兼容 Firefox） */
"use strict";

function genUid() {
  var s = "";
  for (var i = 0; i < 16; i++) s += Math.floor(Math.random() * 16).toString(16);
  return s;
}
var _uid = localStorage.getItem("collab_uid");
if (!_uid) { _uid = genUid(); localStorage.setItem("collab_uid", _uid); }

var state = {
  me: localStorage.getItem("collab_name") || "",
  uid: _uid,
  view: "tasks",
  lastView: "tasks",
  docs: [],
  current: null,
  tasks: [],
  selection: { r: 0, c: 0 },
  clip: null,
  undoStack: [],
  redoStack: [],
  selectedBlock: 0,
  online: [],
  flushTimer: null,
  saving: false
};

var $ = function (id) { return document.getElementById(id); };

// ---------- 工具 ----------
function toast(msg) {
  var t = $("toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(t._timer);
  t._timer = setTimeout(function () { t.classList.add("hidden"); }, 2000);
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, function (ch) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
  });
}
function colLetter(c) {
  var s = ""; c += 1;
  while (c > 0) { var rem = (c - 1) % 26; s = String.fromCharCode(65 + rem) + s; c = Math.floor((c - 1) / 26); }
  return s;
}
function fmtTime(ts) { return ts ? new Date(ts * 1000).toLocaleString() : ""; }

async function api(path, options) {
  options = options || {};
  var opt = { method: options.method || "GET", headers: { "Content-Type": "application/json" } };
  if (options.body) opt.body = JSON.stringify(options.body);
  var resp = await fetch(path, opt);
  var data;
  try { data = await resp.json(); } catch (e) { data = {}; }
  return data;
}

// ---------- 登录 ----------
function refreshMe() {
  $("meName").textContent = state.me || "—";
  $("meAvatar").textContent = (state.me || "?").charAt(0).toUpperCase();
}
function showLogin() { $("loginMask").classList.remove("hidden"); }
function enterApp() {
  $("loginMask").classList.add("hidden");
  loadDocs(); loadTasks(); refreshOnline();
}
function bindLogin() {
  $("loginBtn").onclick = function () {
    var name = $("nameInput").value.trim();
    if (!name) { toast("请输入名字"); return; }
    state.me = name;
    localStorage.setItem("collab_name", name);
    refreshMe(); enterApp();
  };
  $("nameInput").onkeydown = function (e) { if (e.key === "Enter") $("loginBtn").click(); };
  $("meBtn").onclick = function () {
    var name = prompt("修改名字", state.me);
    if (name && name.trim()) {
      state.me = name.trim();
      localStorage.setItem("collab_name", state.me);
      refreshMe(); heartbeat();
    }
  };
}

// ---------- 视图切换 ----------
function switchView(view) {
  state.view = view;
  state.lastView = view;
  $("viewTasks").classList.toggle("hidden", view !== "tasks");
  $("viewDocs").classList.toggle("hidden", view === "tasks");
  var btns = document.querySelectorAll(".seg-btn");
  for (var i = 0; i < btns.length; i++) {
    btns[i].classList.toggle("active", btns[i].dataset.view === view);
  }
}

/* 关于作者：就在本页弹出个人博客整站
   iframe 指向站内 /static/blog.html（图片全部内嵌），断网也能看完整站；
   第一次点开时才加载，关掉后保留，再点开是瞬时的。 */
var blogReady = false;
function openBlog() {
  var ov = $("blogOv");
  if (!ov) return;
  if (!blogReady) { $("blogFrame").src = "/static/blog.html"; blogReady = true; }
  ov.classList.add("on");
  ov.setAttribute("aria-hidden", "false");
  document.documentElement.style.overflow = "hidden";
  var ab = $("aboutBtn");
  if (ab) ab.classList.add("active");
}
function closeBlog() {
  var ov = $("blogOv");
  if (!ov || !ov.classList.contains("on")) return;
  ov.classList.remove("on");
  ov.setAttribute("aria-hidden", "true");
  document.documentElement.style.overflow = "";
  var ab = $("aboutBtn");
  if (ab) ab.classList.remove("active");
}

/* 内网不通外网：地址只复制，不跳转 */
function copyText(txt) {
  var ta = document.createElement("textarea");
  ta.value = txt;
  ta.setAttribute("readonly", "");
  ta.style.cssText = "position:fixed;top:-1000px;left:0;opacity:0";
  document.body.appendChild(ta);
  ta.select();
  ta.setSelectionRange(0, txt.length);
  var ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  document.body.removeChild(ta);
  toast(ok ? "已复制：" + txt : "请手动复制：" + txt);
}

// ---------- 底部状态条 ----------

// ---------- 任务 ----------
async function loadTasks() {
  var data = await api("/api/tasks");
  state.tasks = data.tasks || [];
  renderTasks();
}
function renderTasks() {
  var list = $("taskList");
  list.innerHTML = "";
  var active = state.tasks.filter(function (t) { return t.status !== "done"; }).length;
  if (state.tasks.length) {
    $("taskCount").textContent = active + " 项待办 · 共 " + state.tasks.length + " 项";
  } else {
    $("taskCount").textContent = "暂无任务";
  }
  if (!state.tasks.length) {
    list.innerHTML = '<div class="empty-tasks">还没有任务，发布第一条吧</div>';
    return;
  }
  state.tasks.forEach(function (t) {
    var done = t.status === "done";
    var item = document.createElement("div");
    item.className = "task-item" + (done ? " done" : "");

    var check = document.createElement("div");
    check.className = "task-check";

    var body = document.createElement("div");
    body.className = "task-body";
    var title = document.createElement("div");
    title.className = "task-title";
    title.textContent = t.title;
    body.appendChild(title);
    if (t.detail) {
      var detail = document.createElement("div");
      detail.className = "task-detail";
      detail.textContent = t.detail;
      body.appendChild(detail);
    }
    var foot = document.createElement("div");
    foot.className = "task-foot";
    var status = document.createElement("span");
    status.className = "pill " + (done ? "done" : "todo");
    status.textContent = done ? ((t.done_by || t.assignee || "发布者") + " 已完成") : "未完成";
    foot.appendChild(status);
    if (t.assignee) {
      var who = document.createElement("span");
      who.className = "pill assignee";
      who.textContent = "负责人：" + t.assignee;
      foot.appendChild(who);
    }
    if (t.linked_doc_id) {
      var link = document.createElement("button");
      link.className = "pill link";
      link.setAttribute("data-kind", t.doc_kind === "doc" ? "doc" : "sheet");
      link.textContent = t.doc_title || "打开文档";
      link.onclick = function () { openLinkedDoc(t); };
      foot.appendChild(link);
    }
    body.appendChild(foot);

    var actions = document.createElement("div");
    actions.className = "task-actions";
    var isOwner = !t.creator_uid || t.creator_uid === state.uid;
    if (!done && isOwner) {
      var doneBtn = document.createElement("button");
      doneBtn.className = "btn";
      doneBtn.textContent = "完成";
      doneBtn.onclick = function () { finishTask(t); };
      actions.appendChild(doneBtn);
    }
    if (t.creator_uid === state.uid || (!t.creator_uid && isOwner)) {
      var del = document.createElement("button");
      del.className = "btn danger";
      del.textContent = "删除";
      del.onclick = function () { removeTask(t); };
      actions.appendChild(del);
    }

    item.appendChild(check); item.appendChild(body); item.appendChild(actions);
    list.appendChild(item);
  });
}

function fillLinkSelect() {
  var sel = $("taskLink");
  if (!sel) return;
  var cur = sel.value;
  sel.innerHTML = '<option value="">关联文档（可选）</option>';
  state.docs.forEach(function (d) {
    var o = document.createElement("option");
    o.value = d.id;
    o.text = d.title + (d.kind === "doc" ? "（文档）" : "（表格）");
    sel.appendChild(o);
  });
  sel.value = cur;
}

async function addTask() {
  var title = $("taskTitle").value.trim();
  if (!title) { toast("先写任务标题"); return; }
  var detail = $("taskDetail").value.trim();
  var assignee = $("taskAssignee").value.trim();
  var linked = $("taskLink").value;
  var res = await api("/api/tasks", { method: "POST", body: { title: title, detail: detail, assignee: assignee, linked_doc_id: linked, uid: state.uid, name: state.me } });
  if (res.error) { toast(res.error); return; }
  $("taskTitle").value = ""; $("taskDetail").value = ""; $("taskAssignee").value = "";
  $("taskLink").value = "";
  $("taskTitle").focus();
  loadTasks();
}

function openLinkedDoc(t) {
  if (!t.linked_doc_id) return;
  switchView(t.doc_kind === "doc" ? "doc" : "sheet");
  openDoc(t.linked_doc_id);
}

async function finishTask(t) {
  var res = await api("/api/tasks/" + t.id, {
    method: "POST",
    body: { status: "done", uid: state.uid, name: state.me },
  });
  if (res && res.error) { toast(res.error); return; }
  loadTasks();
}

async function removeTask(t) {
  if (!confirm("删除任务「" + t.title + "」？")) return;
  await api("/api/tasks/" + t.id + "?uid=" + encodeURIComponent(state.uid), { method: "DELETE" });
  loadTasks();
}

// ---------- 文档列表 ----------
async function loadDocs() {
  var data = await api("/api/docs");
  state.docs = data.docs || [];
  renderChips();
  fillLinkSelect();
}
function renderChips() {
  var wrap = $("docChips");
  wrap.innerHTML = "";
  state.docs.forEach(function (d) {
    var chip = document.createElement("button");
    chip.className = "chip" + (state.current && state.current.id === d.id ? " active" : "");
    chip.setAttribute("data-kind", d.kind === "doc" ? "doc" : "sheet");
    chip.textContent = d.title;
    chip.onclick = function () { openDoc(d.id); };
    wrap.appendChild(chip);
  });
  var meta = document.getElementById("docMeta");
  if (meta) {
    var ns = 0, nd = 0;
    state.docs.forEach(function (d) { if (d.kind === "doc") nd++; else ns++; });
    meta.textContent = state.docs.length
      ? (state.docs.length + " 个文件 · 表格 " + ns + " / 文档 " + nd)
      : "暂无文件";
  }
}

async function createDoc(kind) {
  var title = prompt(kind === "doc" ? "文档标题：" : "表格标题：", "");
  var doc = await api("/api/docs", { method: "POST", body: { kind: kind, title: title || undefined } });
  await loadDocs();
  openDoc(doc.id);
}

async function openDoc(id) {
  var doc = await api("/api/docs/" + id);
  if (doc.error) { toast(doc.error); return; }
  state.current = doc;
  state.undoStack = []; state.redoStack = [];
  renderAll();
}

function setToolbarEnabled(enabled) {
  ["undoBtn", "redoBtn", "importBtn", "exportBtn", "lockBtn", "historyBtn"].forEach(function (id) {
    $(id).disabled = !enabled;
  });
}

function renderAll() {
  var doc = state.current;
  var t = document.getElementById("docsTitle");
  var e = document.getElementById("docsEyebrow");
  if (t) t.textContent = doc ? (doc.kind === "doc" ? "文档" : "表格") : "文档";
  if (e) e.textContent = doc ? (doc.kind === "doc" ? "DOCUMENT" : "SHEET") : "DOCUMENTS";
  var areaEl = document.querySelector(".area");
  if (areaEl) areaEl.classList.remove("paper");
  $("emptyTip").classList.toggle("hidden", !!doc);
  $("sheetHost").classList.add("hidden");
  $("docHost").classList.add("hidden");
  setToolbarEnabled(!!doc);
  $("cellAddr").hidden = true;
  renderChips();
  if (!doc) return;

  $("docTitle").value = doc.title;
  $("docKind").textContent = doc.kind === "doc" ? "Word 文档" : "Excel 表格";
  $("docKind").className = "pill assignee";
  $("lockTag").classList.toggle("hidden", !doc.locked);
  $("lockBtn").textContent = doc.locked ? "解锁" : "锁定";

  var isSheet = doc.kind === "sheet";
  if (areaEl) areaEl.classList.toggle("paper", !isSheet);
  $("addRow").hidden = !isSheet; $("delRow").hidden = !isSheet;
  $("addCol").hidden = !isSheet; $("delCol").hidden = !isSheet;
  $("cellAddr").hidden = !isSheet;
  $("docTools").classList.toggle("hidden", isSheet);

  if (isSheet) renderSheet(); else renderDoc();
}

// ---------- 变更与保存 ----------
function mutate(content, op, summary) {
  if (!state.current) return;
  state.undoStack.push(JSON.stringify(state.current.content));
  state.redoStack = [];
  state.current.content = content;
  renderAll();
  scheduleFlush(op, summary);
}
function scheduleFlush(op, summary) {
  clearTimeout(state.flushTimer);
  state.flushTimer = setTimeout(function () { flush(op, summary); }, 600);
}
async function flush(op, summary) {
  if (!state.current || state.saving) return;
  state.saving = true;
  try {
    var res = await api("/api/docs/" + state.current.id + "/save", {
      method: "POST",
      body: { content: state.current.content, base_version: state.current.version, op: op || "edit", summary: summary || "", name: state.me }
    });
    if (res.doc) state.current = res.doc;
    if (res.conflict) { await reloadCurrent(); toast("他人已修改，已同步"); }
  } catch (e) { toast(e.message); }
  finally { state.saving = false; }
}
async function reloadCurrent() {
  if (!state.current) return;
  state.current = await api("/api/docs/" + state.current.id);
  renderAll();
}
function undo() {
  if (!state.current || !state.undoStack.length) return;
  state.redoStack.push(JSON.stringify(state.current.content));
  state.current.content = JSON.parse(state.undoStack.pop());
  renderAll(); scheduleFlush("undo", "撤销");
}
function redo() {
  if (!state.current || !state.redoStack.length) return;
  state.undoStack.push(JSON.stringify(state.current.content));
  state.current.content = JSON.parse(state.redoStack.pop());
  renderAll(); scheduleFlush("redo", "重做");
}

// ---------- 表格 ----------
function activeSheet() { return state.current && state.current.kind === "sheet"; }

function updateAddr() {
  var addr = $("cellAddr");
  if (addr) addr.value = colLetter(state.selection.c) + (state.selection.r + 1);
}

function renderSheet() {
  var host = $("sheetHost");
  host.classList.remove("hidden");
  var content = state.current.content;
  var cells = content.cells || {};
  var rows = content.rows, cols = content.cols;
  var widths = content.col_widths || {};
  state.selection.r = Math.min(state.selection.r, rows - 1);
  state.selection.c = Math.min(state.selection.c, cols - 1);

  var html = '<table class="grid"><tr><th class="corner"></th>';
  for (var c = 0; c < cols; c++) {
    var w = widths[c] ? ' style="width:' + widths[c] + 'px"' : "";
    html += '<th' + w + '><span class="col-title">' + colLetter(c) +
      '</span><span class="col-resizer" data-col="' + c + '"></span></th>';
  }
  html += "</tr>";
  for (var r = 0; r < rows; r++) {
    html += '<tr><td class="head">' + (r + 1) + "</td>";
    for (var cc = 0; cc < cols; cc++) {
      var key = r + "," + cc;
      var val = cells[key] || "";
      var sel = state.selection.r === r && state.selection.c === cc ? " selected" : "";
      html += '<td class="cell' + sel + '" data-r="' + r + '" data-c="' + cc + '">' +
        '<div class="cell-text">' + esc(val) + "</div></td>";
    }
    html += "</tr>";
  }
  html += "</table>";
  host.innerHTML = html;

  updateAddr();
  bindSheetCells(host);
  bindResizers(host);
}

function bindSheetCells(host) {
  var tds = host.querySelectorAll("td.cell");
  for (var i = 0; i < tds.length; i++) {
    (function (td) {
      var r = parseInt(td.dataset.r), c = parseInt(td.dataset.c);
      td.onclick = function () { selectCell(r, c, host); };
      td.ondblclick = function () { enterEdit(td, r, c); };
    })(tds[i]);
  }
}

function selectCell(r, c, host) {
  state.selection = { r: r, c: c };
  host = host || $("sheetHost");
  var old = host.querySelectorAll("td.cell.selected");
  for (var k = 0; k < old.length; k++) old[k].classList.remove("selected");
  var td = host.querySelector('td.cell[data-r="' + r + '"][data-c="' + c + '"]');
  if (td) td.classList.add("selected");
  updateAddr();
}

function moveSel(dr, dc) {
  var content = state.current.content;
  var r = Math.max(0, Math.min(content.rows - 1, state.selection.r + dr));
  var c = Math.max(0, Math.min(content.cols - 1, state.selection.c + dc));
  state.selection = { r: r, c: c };
  renderSheet();
}

// ----- 复制 / 剪切 / 粘贴 -----
function copySelection() {
  if (!activeSheet()) return;
  var content = state.current.content;
  var val = (content.cells || {})[state.selection.r + "," + state.selection.c] || "";
  state.clip = [[val]];
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(val).catch(function () {});
  }
  toast("已复制");
}

function cutSelection() {
  copySelection();
  clearSelectionCell();
}

function clearSelectionCell() {
  if (!activeSheet() || state.current.locked) return;
  var content = state.current.content;
  var key = state.selection.r + "," + state.selection.c;
  var cells = JSON.parse(JSON.stringify(content.cells || {}));
  delete cells[key];
  mutate({ cells: cells, rows: content.rows, cols: content.cols, col_widths: content.col_widths }, "edit", "清空单元格");
}

function parseClipText(text) {
  return text.replace(/\r/g, "").split("\n").map(function (line) { return line.split("\t"); });
}

function pasteMatrix(matrix) {
  if (!activeSheet() || !matrix || !matrix.length) return;
  if (state.current.locked) { toast("文档已锁定，只读"); return; }
  var content = state.current.content;
  var cells = JSON.parse(JSON.stringify(content.cells || {}));
  var r0 = state.selection.r, c0 = state.selection.c;
  var rows = content.rows, cols = content.cols;
  matrix.forEach(function (row, ri) {
    row.forEach(function (val, ci) {
      var r = r0 + ri, c = c0 + ci;
      if (val == null) return;
      if (val === "") delete cells[r + "," + c]; else cells[r + "," + c] = val;
      if (r + 1 > rows) rows = r + 1;
      if (c + 1 > cols) cols = c + 1;
    });
  });
  mutate({ cells: cells, rows: rows, cols: cols, col_widths: content.col_widths }, "paste", "粘贴");
}

function pasteFromSystem(text) {
  state.clip = parseClipText(text);
  pasteMatrix(state.clip);
}

function pasteFromClip() {
  if (state.clip) pasteMatrix(state.clip);
}

// ----- 快捷键 -----
function onSheetKeydown(e) {
  if (!activeSheet()) return;
  var tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || e.target.isContentEditable) return;
  var mod = e.ctrlKey || e.metaKey;
  var k = e.key;
  if (mod && (k === "c" || k === "C")) { copySelection(); e.preventDefault(); return; }
  if (mod && (k === "x" || k === "X")) { cutSelection(); e.preventDefault(); return; }
  if (mod && (k === "v" || k === "V")) { pasteFromClip(); e.preventDefault(); return; }
  if (mod && (k === "z" || k === "Z")) { undo(); e.preventDefault(); return; }
  if (mod && (k === "y" || k === "Y")) { redo(); e.preventDefault(); return; }
  if (mod && (k === "a" || k === "A")) { e.preventDefault(); return; }
  if (k === "ArrowUp") { moveSel(-1, 0); e.preventDefault(); }
  else if (k === "ArrowDown") { moveSel(1, 0); e.preventDefault(); }
  else if (k === "ArrowLeft") { moveSel(0, -1); e.preventDefault(); }
  else if (k === "ArrowRight") { moveSel(0, 1); e.preventDefault(); }
  else if (k === "Enter") { enterEditCurrent(); e.preventDefault(); }
  else if (k === "Delete" || k === "Backspace") { clearSelectionCell(); e.preventDefault(); }
}

function enterEditCurrent() {
  var td = document.querySelector('td.cell[data-r="' + state.selection.r + '"][data-c="' + state.selection.c + '"]');
  if (td) enterEdit(td, state.selection.r, state.selection.c);
}

// ----- 列宽拖拽 -----
function bindResizers(host) {
  var rs = host.querySelectorAll(".col-resizer");
  for (var i = 0; i < rs.length; i++) {
    rs[i].onmousedown = function (e) { startResize(parseInt(this.dataset.col), e, this); };
  }
}

function startResize(col, e, handle) {
  var th = handle.parentNode;
  var startX = e.clientX;
  var startW = th.offsetWidth;
  var pending = {};
  e.preventDefault();
  function onMove(ev) {
    var w = Math.max(48, startW + (ev.clientX - startX));
    th.style.width = w + "px";
    pending[col] = w;
  }
  function onUp() {
    document.removeEventListener("mousemove", onMove);
    document.removeEventListener("mouseup", onUp);
    persistWidths(pending);
  }
  document.addEventListener("mousemove", onMove);
  document.addEventListener("mouseup", onUp);
}

function persistWidths(pending) {
  if (!activeSheet()) return;
  var content = state.current.content;
  var widths = JSON.parse(JSON.stringify(content.col_widths || {}));
  for (var k in pending) widths[k] = pending[k];
  mutate({ cells: content.cells, rows: content.rows, cols: content.cols, col_widths: widths }, "resize", "调整列宽");
}

function enterEdit(td, r, c) {
  if (state.current.locked) { toast("文档已锁定，只读"); return; }
  var content = state.current.content;
  var key = r + "," + c;
  var old = content.cells[key] || "";
  td.innerHTML = '<input value="' + esc(old) + '">';
  var input = td.querySelector("input");
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
  var done = function () {
    var val = input.value;
    var newCells = JSON.parse(JSON.stringify(content.cells || {}));
    if (val === "") delete newCells[key]; else newCells[key] = val;
    mutate({ cells: newCells, rows: content.rows, cols: content.cols, col_widths: content.col_widths }, "edit", "编辑单元格 " + colLetter(c) + (r + 1));
  };
  input.onblur = done;
  input.onkeydown = function (e) {
    if (e.key === "Enter") { input.blur(); moveSel(1, 0); }
    if (e.key === "Escape") renderSheet();
  };
}

function addRow() {
  var content = state.current.content;
  mutate({ cells: content.cells, rows: content.rows + 1, cols: content.cols, col_widths: content.col_widths }, "addRow", "插入行");
}
function delRow() {
  var content = state.current.content;
  if (content.rows <= 1) return;
  var r = state.selection.r, cells = {};
  Object.keys(content.cells || {}).forEach(function (k) {
    var p = k.split(","), rr = parseInt(p[0]), cc = parseInt(p[1]);
    if (rr === r) return;
    cells[(rr < r ? rr : rr - 1) + "," + cc] = content.cells[k];
  });
  mutate({ cells: cells, rows: content.rows - 1, cols: content.cols, col_widths: content.col_widths }, "delRow", "删除第 " + (r + 1) + " 行");
}
function addCol() {
  var content = state.current.content;
  mutate({ cells: content.cells, rows: content.rows, cols: content.cols + 1, col_widths: content.col_widths }, "addCol", "插入列");
}
function delCol() {
  var content = state.current.content;
  if (content.cols <= 1) return;
  var c = state.selection.c, cells = {}, widths = {};
  Object.keys(content.cells || {}).forEach(function (k) {
    var p = k.split(","), rr = parseInt(p[0]), cc = parseInt(p[1]);
    if (cc === c) return;
    cells[rr + "," + (cc < c ? cc : cc - 1)] = content.cells[k];
  });
  Object.keys(content.col_widths || {}).forEach(function (k) {
    var cc = parseInt(k);
    if (cc === c) return;
    widths[cc < c ? cc : cc - 1] = content.col_widths[k];
  });
  mutate({ cells: cells, rows: content.rows, cols: content.cols - 1, col_widths: widths }, "delCol", "删除第 " + colLetter(c) + " 列");
}

// ---------- 文档 ----------
function renderDoc() {
  var host = $("docHost");
  host.classList.remove("hidden");
  var blocks = state.current.content.blocks || [];
  host.innerHTML = "";
  blocks.forEach(function (b, i) {
    var div = document.createElement("div");
    div.className = "block " + (b.type || "p");
    div.contentEditable = "true";
    div.dataset.idx = i;
    div.dataset.placeholder = "输入正文，回车新建段落…";
    renderRich(div, b);
    div.onfocus = function () { state.selectedBlock = i; };
    div.oninput = function () { onBlockInput(i, div); };
    div.onkeydown = function (e) { onBlockKey(e, i); };
    div.onpaste = function (e) { pastePlain(e); };
    host.appendChild(div);
  });
}
function renderRich(div, b) {
  var fmt = b.fmt || {};
  var inner = esc(b.text || "");
  if (fmt.italic) inner = "<i>" + inner + "</i>";
  if (fmt.bold) inner = "<b>" + inner + "</b>";
  div.innerHTML = inner;
}
var blockTimer = null;
function onBlockInput(i, div) {
  var blocks = JSON.parse(JSON.stringify(state.current.content.blocks || []));
  blocks[i].text = div.textContent.replace(/\r/g, "");
  state.current.content.blocks = blocks;
  clearTimeout(blockTimer);
  blockTimer = setTimeout(function () { flush("edit", "编辑段落 #" + (i + 1)); }, 700);
}
function onBlockKey(e, i) {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); insertBlockAfter(i); }
  else if (e.key === "Backspace" && (e.currentTarget.textContent || "") === "") { e.preventDefault(); removeBlock(i); }
}
function pastePlain(e) {
  e.preventDefault();
  var clip = e.clipboardData || window.clipboardData;
  var text = clip ? clip.getData("text/plain") : "";
  if (text && document.execCommand) document.execCommand("insertText", false, text);
}
function insertBlockAfter(i) {
  var blocks = JSON.parse(JSON.stringify(state.current.content.blocks || []));
  blocks.splice(i + 1, 0, { type: "p", text: "", fmt: {} });
  state.selectedBlock = i + 1;
  mutate({ blocks: blocks }, "addBlock", "新增段落");
  setTimeout(function () {
    var nd = $("docHost").querySelector('[data-idx="' + (i + 1) + '"]');
    if (nd) nd.focus();
  }, 0);
}
function removeBlock(i) {
  var blocks = state.current.content.blocks || [];
  if (blocks.length <= 1) return;
  blocks.splice(i, 1);
  state.selectedBlock = Math.max(0, i - 1);
  mutate({ blocks: blocks }, "delBlock", "删除空段落");
}
function setBlockType(type) {
  if (!state.current || state.current.kind !== "doc") return;
  var blocks = JSON.parse(JSON.stringify(state.current.content.blocks || []));
  blocks[state.selectedBlock].type = type;
  mutate({ blocks: blocks }, "format", "设置段落格式");
}
function toggleFmt(key) {
  var blocks = JSON.parse(JSON.stringify(state.current.content.blocks || []));
  var b = blocks[state.selectedBlock];
  b.fmt = b.fmt || {};
  b.fmt[key] = !b.fmt[key];
  mutate({ blocks: blocks }, "format", "切换 " + key);
}
function addBlock() {
  var blocks = JSON.parse(JSON.stringify(state.current.content.blocks || []));
  blocks.push({ type: "p", text: "", fmt: {} });
  mutate({ blocks: blocks }, "addBlock", "新增段落");
}

// ---------- 历史 ----------
async function toggleHistory() {
  var panel = $("historyPanel");
  panel.classList.toggle("hidden");
  if (!panel.classList.contains("hidden")) loadHistory();
}
async function loadHistory() {
  if (!state.current) return;
  var data = await api("/api/docs/" + state.current.id + "/history");
  var list = $("historyList");
  list.innerHTML = "";
  (data.history || []).forEach(function (h) {
    var item = document.createElement("div");
    item.className = "history-item";
    var top = document.createElement("div");
    top.className = "h-top";
    top.innerHTML = "<span>#" + h.id + " " + esc(h.op) + "</span><span>" + esc(h.editor_name || "成员") + "</span>";
    var sum = document.createElement("div");
    sum.className = "h-summary";
    sum.textContent = (h.summary || "修改") + " · " + fmtTime(h.created_at);
    var acts = document.createElement("div");
    acts.className = "h-actions";
    var view = document.createElement("button"); view.className = "btn"; view.textContent = "预览";
    view.onclick = function () { previewSnapshot(h); };
    var restore = document.createElement("button"); restore.className = "btn primary"; restore.textContent = "恢复";
    restore.onclick = function () { doRestore(h.id); };
    acts.appendChild(view); acts.appendChild(restore);
    item.appendChild(top); item.appendChild(sum); item.appendChild(acts);
    list.appendChild(item);
  });
  if (!(data.history || []).length) list.innerHTML = '<div class="empty-tip">暂无历史版本</div>';
}
function previewSnapshot(h) {
  var blocks = h.snapshot.blocks;
  var text = blocks ? blocks.map(function (b) { return b.text || ""; }).join("\n")
    : Object.keys(h.snapshot.cells || {}).map(function (k) { return k + ": " + h.snapshot.cells[k]; }).join("\n");
  alert("版本 #" + h.id + "\n" + fmtTime(h.created_at) + "\n\n" + (text || "（空）"));
}
async function doRestore(hid) {
  if (!confirm("恢复到该历史版本？当前内容会被替换。")) return;
  await api("/api/docs/" + state.current.id + "/restore", { method: "POST", body: { history_id: hid, name: state.me } });
  await reloadCurrent(); loadHistory(); toast("已恢复历史版本");
}

// ---------- 导入 / 导出 / 锁定 ----------
function exportFile() {
  if (!state.current) return;
  var fmt = state.current.kind === "doc" ? "docx" : "xlsx";
  window.location.href = "/api/docs/" + state.current.id + "/export?fmt=" + fmt;
}
function importFile() {
  if (!state.current) return;
  $("fileInput").accept = state.current.kind === "doc" ? ".docx" : ".xlsx,.csv";
  $("fileInput").click();
}
function onFilePicked(file) {
  var ext = file.name.split(".").pop().toLowerCase();
  var reader = new FileReader();
  reader.onload = function () {
    var b64 = String(reader.result).split(",")[1];
    api("/api/docs/" + state.current.id + "/import", { method: "POST", body: { fmt: ext, data: b64, name: state.me } })
      .then(function (res) { if (res.doc) { state.current = res.doc; renderAll(); toast("导入完成"); } })
      .catch(function (e) { toast(e.message); });
  };
  reader.readAsDataURL(file);
}
async function toggleLock() {
  if (!state.current) return;
  var next = !state.current.locked;
  state.current = await api("/api/docs/" + state.current.id + "/meta", { method: "POST", body: { locked: next } });
  renderAll();
  toast(next ? "文档已锁定（只读）" : "文档已解锁");
}

// ---------- 在线 / 心跳 ----------
async function refreshOnline() {
  try {
    var data = await api("/api/online");
    state.online = data.online || [];
    var names = state.online.map(function (u) { return u.name || ""; }).filter(Boolean).join("、");
    $("onlineText").textContent = "在线 " + state.online.length + " 人" + (names ? "：" + names : "");
  } catch (e) {}
}
async function heartbeat() {
  try { await api("/api/heartbeat", { method: "POST", body: { name: state.me, uid: state.uid } }); } catch (e) {}
  refreshOnline();
}
async function pollDocs() {
  if (!state.current) return;
  try {
    var doc = await api("/api/docs/" + state.current.id);
    if (doc.version !== state.current.version) { state.current = doc; renderAll(); }
  } catch (e) {}
}

// ---------- 事件绑定 ----------
function bindEvents() {
  var segs = document.querySelectorAll(".seg-btn");
  for (var i = 0; i < segs.length; i++) {
    segs[i].onclick = function () { switchView(this.dataset.view); };
  }
  $("aboutBtn").onclick = openBlog;
  $("blogClose").onclick = closeBlog;
  var veil = document.querySelector(".blog-veil");
  if (veil) veil.onclick = closeBlog;
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" || e.keyCode === 27) closeBlog();
  });
  $("taskAdd").onclick = addTask;
  $("taskTitle").onkeydown = function (e) { if (e.key === "Enter") addTask(); };

  $("newSheet").onclick = function () { createDoc("sheet"); };
  $("newDoc").onclick = function () { createDoc("doc"); };
  $("undoBtn").onclick = undo;
  $("redoBtn").onclick = redo;
  $("addRow").onclick = addRow; $("delRow").onclick = delRow;
  $("addCol").onclick = addCol; $("delCol").onclick = delCol;
  $("addBlock").onclick = addBlock;
  $("boldBtn").onclick = function () { toggleFmt("bold"); };
  $("italicBtn").onclick = function () { toggleFmt("italic"); };
  var fmts = document.querySelectorAll("#docTools [data-fmt]");
  for (var j = 0; j < fmts.length; j++) {
    fmts[j].onclick = function () { setBlockType(this.dataset.fmt); };
  }
  $("exportBtn").onclick = exportFile;
  $("importBtn").onclick = importFile;
  $("lockBtn").onclick = toggleLock;
  $("historyBtn").onclick = toggleHistory;
  $("closeHistory").onclick = toggleHistory;
  $("fileInput").onchange = function () {
    if (this.files[0]) onFilePicked(this.files[0]);
    this.value = "";
  };
  $("docTitle").onchange = function () {
    if (!state.current) return;
    api("/api/docs/" + state.current.id + "/meta", { method: "POST", body: { title: $("docTitle").value } })
      .then(function (doc) { state.current = doc; loadDocs(); });
  };

  document.addEventListener("keydown", onSheetKeydown);
  document.addEventListener("paste", function (e) {
    if (!activeSheet()) return;
    var tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || e.target.isContentEditable) return;
    var text = e.clipboardData && e.clipboardData.getData("text/plain");
    if (text) { e.preventDefault(); pasteFromSystem(text); }
  });
}

// ---------- 启动 ----------
(function () {
  var q = new URLSearchParams(location.search);
  var uidParam = (q.get("uid") || "").toLowerCase();
  if (/^[a-z0-9]{2,32}$/.test(uidParam)) {
    localStorage.setItem("collab_uid", uidParam);
    state.uid = uidParam;
  }
  var nm = q.get("name");
  if (nm) { state.me = nm; localStorage.setItem("collab_name", nm); }
  var hm = location.hash.match(/doc=([a-z0-9]+)/);
  if (hm) setTimeout(function () { openDoc(hm[1]); }, 300);
  var v = q.get("view");
  if (v) state.view = v;
})();
bindLogin();
bindEvents();
refreshMe();
if (state.me) { enterApp(); switchView(state.view); } else showLogin();
setInterval(heartbeat, 10000);
setInterval(loadTasks, 2000);
setInterval(pollDocs, 1500);
