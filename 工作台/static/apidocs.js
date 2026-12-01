/* 接口文档页：读 GET /api/openapi.json，画成按分组折叠的接口列表，并提供「试一试」。
   清单本身在 工作台/apidoc.py；这里不写死任何接口。
   不提供在线调用的四类：会驱动实体设备 / 长连接视频流 / 二进制上传 / 整体覆盖配置。 */
"use strict";
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const I = n => `<i data-lucide="${n}"></i>`;
const icons = () => window.lucide && lucide.createIcons();
const LIMIT = 40000;                       // 响应正文最多显示这么多字符
const FLAGS = [["x-danger", "danger", "实体设备"], ["x-writes", "writes", "写入"], ["x-config", "writes", "覆盖配置"],
               ["x-stream", "info", "视频流"], ["x-binary", "info", "二进制上传"], ["x-download", "info", "附件"], ["x-page", "info", "页面"]];
const P = new URLSearchParams(location.search);
let SPEC, OPS = [], filter = { q: "", method: "" };
const ctx = { task: P.get("task") || localStorage.getItem("lingmu.task") || "TRAIN", tasks: [], event: "", asset: "", revision: null, device: null };
const picked = {};                         // 接口 id → 已选图片的 data URL

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.add("show");
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove("show"), 1800);
}

// JSON 上色：先转义再匹配，字符串优先，数字不会误伤字符串里的内容
function paint(value) {
  const s = esc(typeof value === "string" ? value : JSON.stringify(value, null, 2));
  return s.replace(/&quot;(?:\\.|(?!&quot;)[^\\])*&quot;(\s*:)?|\b(?:true|false|null)\b|-?\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b/g, (m, colon) => {
    if (m.startsWith("&quot;")) return colon ? `<span class="k">${m.slice(0, -colon.length)}</span>${colon}` : `<span class="s">${m}</span>`;
    return `<span class="${/^[tfn]/.test(m) ? "b" : "n"}">${m}</span>`;
  });
}
const block = (html, raw) => `<div class="prewrap"><button class="copy" data-copy="${esc(raw)}">复制</button><pre>${html}</pre></div>`;
const slug = op => "op-" + (op.method + op.path).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/-$/, "");

function flatten(spec) {
  const out = [];
  for (const [path, item] of Object.entries(spec.paths))
    for (const [method, op] of Object.entries(item)) {
      const o = { ...op, path, method: method.toUpperCase(), tag: op.tags[0] };
      o.id = slug(o);
      o.params = (op.parameters || []).filter(p => p.in !== "header");
      const body = op.requestBody?.content?.["application/json"];
      o.schema = body?.schema; o.sample = body?.example;
      o.hay = (path + " " + op.summary + " " + op.description + " " + o.tag).toLowerCase();
      out.push(o);
    }
  return out;
}

// 试调用的默认值：尽量换成当前库里真实存在的编号，点了就能通
function seed(op, name, fallback) {
  if (name === "task" && ctx.task) return ctx.task;
  if (name === "event" && ctx.event) return ctx.event;
  if (name === "asset" && ctx.asset) return ctx.asset;
  if (name === "id" && op.path === "/api/event" && ctx.event) return ctx.event;
  if (name === "id" && op.path.startsWith("/media/") && ctx.asset) return ctx.asset;
  if (name === "revision" && ctx.revision != null) return ctx.revision;
  if (name === "profile" && ctx.device) return ctx.device;
  return fallback;
}
function sampleBody(op) {
  const out = {};
  for (const [k, v] of Object.entries(op.sample || {})) out[k] = seed(op, k, v);
  if (op["x-image"]) out.image = "（在下方选一张图片，发送时自动填入）";
  return out;
}

function curl(op, url, body) {
  const q = s => "'" + String(s).replace(/'/g, "'\\''") + "'";
  let cmd = "curl -s " + (op.method === "POST" ? "-X POST " : "") + q(SPEC.servers[0].url + url);
  if (op.method === "POST") {
    cmd += " \\\n  -H 'X-Workstation: local'";
    if (op["x-binary"]) cmd += " \\\n  --data-binary @文件路径";
    else cmd += " \\\n  -H 'Content-Type: application/json' \\\n  -d " + q(body ?? "{}");
  }
  return cmd;
}
const defaultUrl = op => {
  let path = op.path; const qs = new URLSearchParams();
  for (const p of op.params) {
    const v = seed(op, p.name, p.example ?? "");
    if (p.in === "path") path = path.replace("{" + p.name + "}", encodeURIComponent(v || p.name));
    else if (p.required && v !== "") qs.set(p.name, v);
  }
  return path + (qs.toString() ? "?" + qs : "");
};

function fieldTable(rows, where) {
  return `<div class="tablewrap"><table><thead><tr><th>名称</th><th>类型</th><th>必填</th><th>说明</th></tr></thead><tbody>${rows.map(r =>
    `<tr><td><code>${esc(r.name)}</code></td><td><span class="type">${esc(r.type)}</span></td><td>${r.required ? '<span class="req">必填</span>' : '<span class="opt">可选</span>'}</td><td>${esc(r.desc)}${where && r.where === "path" ? "（写在路径里）" : ""}</td></tr>`).join("")}</tbody></table></div>`;
}

function tryBox(op) {
  const off = (cls, text, extra = "") => `<div class="try off ${cls}"><div class="try-head"><strong>在线调用</strong></div><p>${text}</p>${extra}</div>`;
  if (op["x-page"]) return off("", "这是浏览器页面，不是数据接口。", `<p><a href="${esc(defaultUrl(op))}" target="_blank" rel="noopener">在新标签打开 ${esc(op.path)}</a></p>`);
  if (op["x-danger"]) return off("danger", "这个接口会让升降机构、底盘或机器人真的动起来，文档页不提供在线调用。请到工作台的「设备控制」页，在现场确认周围安全后操作。");
  if (op["x-stream"]) return off("", "这是长连接视频流，没法在这里显示返回内容。请到工作台的「实时画面」页查看。");
  if (op["x-config"]) return off("", "这个接口会把现有配置整份覆盖，为免误点冲掉现场调好的配置，文档页不提供在线调用。请到工作台的「设备控制」或「数据演示」页修改。");
  if (op["x-binary"]) return off("", "请求体是文件的原始二进制，请在工作台对应页面上传，或用下面的命令行：", block(esc(curl(op, defaultUrl(op))), curl(op, defaultUrl(op))));
  return `<div class="try" data-try="${op.id}"><div class="try-head"><strong>在线调用</strong><button class="btn ghost" data-open-try="${op.id}">${I("play")}试一试</button></div><div class="try-form" hidden></div></div>`;
}

function tryForm(op) {
  const fields = op.params.map(p => `<label class="field">${esc(p.name)}${p.required ? " *" : ""}<input data-param="${esc(p.name)}" data-in="${p.in}" value="${esc(seed(op, p.name, p.example ?? ""))}" placeholder="${esc(p.description)}" spellcheck="false"></label>`).join("");
  const body = op.method === "POST" ? `<label class="field">请求体（JSON）<textarea class="body" data-body spellcheck="false">${esc(JSON.stringify(sampleBody(op), null, 2))}</textarea></label>` : "";
  const pick = op["x-image"] ? `<div class="pick" data-pick><label class="btn ghost">${I("image")}选择图片<input type="file" accept="image/*" data-file hidden></label>${ctx.asset ? `<button class="btn ghost" data-sample-image>用素材 ${esc(ctx.asset)}</button>` : ""}<span class="note" data-picked>还没选图片</span></div>` : "";
  const warn = op["x-writes"] ? `<div class="warn">这个接口会往当前数据库里写数据（新建或追加记录），发送前请确认参数。</div>` : "";
  return `${warn}${fields ? `<div class="fields">${fields}</div>` : ""}${body}${pick}
    <div class="run"><button class="btn big" data-run="${op.id}">${I("send")}发送请求</button><span class="status" data-status></span></div>
    <div class="result" data-result></div>`;
}

function opBody(op) {
  const params = op.params.map(p => ({ name: p.name, type: p.schema.type, required: p.required, desc: p.description, where: p.in }));
  const props = Object.entries(op.schema?.properties || {}).map(([name, s]) => ({ name, type: s.type, required: (op.schema.required || []).includes(name), desc: s.description }));
  const ok = op.responses["200"], media = Object.entries(ok.content || {})[0] || ["", {}];
  const example = media[1].example;
  const errs = Object.keys(op.responses).filter(k => k !== "200").map(k => {
    const r = SPEC.components.responses[op.responses[k].$ref.split("/").pop()];
    return `<span class="code err"><b>${k}</b>${esc(r.description)}</span>`;
  }).join("");
  const sample = op.method === "POST" && !op["x-binary"] ? JSON.stringify(op.sample ?? {}, null, 2) : "";
  return `${op.description ? `<p>${esc(op.description)}</p>` : ""}
    ${params.length ? `<section><h3>${op.method === "GET" ? "参数" : "地址栏参数"}</h3>${fieldTable(params, true)}</section>` : ""}
    ${op.method === "POST" && op["x-binary"] ? `<section><h3>请求体</h3><p class="note">文件的原始二进制（application/octet-stream），不是表单。</p></section>` : ""}
    ${props.length ? `<section><h3>请求体（JSON 对象）</h3>${fieldTable(props)}</section>` : ""}
    ${sample && sample !== "{}" ? `<section><h3>请求示例</h3>${block(paint(sample), sample)}</section>` : ""}
    <section><h3>返回</h3><div class="codes"><span class="code ok"><b>200</b>${esc(media[0])}</span>${errs}</div><p class="note" style="margin:8px 0 0">${esc(ok.description)}</p>
      ${example ? block(paint(example), JSON.stringify(example, null, 2)) : ""}</section>
    ${tryBox(op)}`;
}

function opRow(op) {
  const flags = FLAGS.filter(([k]) => op[k]).map(([, cls, label]) => `<span class="flag ${cls}">${label}</span>`).join("");
  return `<article class="op" id="${op.id}" data-op="${op.id}"><button class="op-head" aria-expanded="false" aria-controls="${op.id}-body">
    <span class="method ${op.method.toLowerCase()}">${op.method}</span><span class="path">${esc(op.path)}</span><span class="sum">${esc(op.summary)}</span>
    <span class="flags">${flags}</span><span class="chev">${I("chevron-down")}</span></button><div class="op-body" id="${op.id}-body" hidden></div></article>`;
}

function intro() {
  const g = SPEC["x-guards"] || [];
  const demo = `curl -s -X POST ${SPEC.servers[0].url}/api/review \\\n  -H 'Content-Type: application/json' -H 'X-Workstation: local' \\\n  -d '{"event":"DEMO-001","actor":"值班员","status":"已处理","revision":6,"note":"已复核"}'`;
  return `<section class="card intro" id="rules"><h1>${esc(SPEC.info.title)}</h1><p>${esc(SPEC.info.description)}</p>
    <h2>通用规则</h2><p class="lede">每个请求都要过这几道关，不通过就直接返回错误。</p>
    <div class="tablewrap"><table><thead><tr><th>关卡</th><th>规则</th><th>不通过时</th></tr></thead><tbody>${g.map(x => `<tr><td>${esc(x.gate)}</td><td>${esc(x.rule)}</td><td><code>${esc(x.fail)}</code></td></tr>`).join("")}</tbody></table></div>
    <h2 style="margin-top:var(--sp-5)">命令行示例</h2><p class="lede">页面里的请求会自动带上 <code>X-Workstation: local</code>；用 curl 或其它工具调写接口要自己加。</p>${block(esc(demo), demo)}</section>`;
}

function mqtt() {
  const m = SPEC["x-mqtt"]; if (!m) return "";
  const payload = JSON.stringify(m.payload, null, 2);
  return `<section class="card" id="mqtt"><h2>MQTT 报文（板卡侧）</h2><p class="lede">${esc(m.note)}</p>
    <div class="tablewrap"><table><tbody>
      <tr><td>Broker</td><td><code>${esc(m.broker)}</code></td></tr><tr><td>发布主题</td><td><code>${esc(m.topic)}</code></td></tr>
      <tr><td>服务端订阅</td><td><code>${esc(m.subscribe)}</code></td></tr><tr><td>QoS / retain</td><td><code>${m.qos}</code> / <code>${m.retain}</code></td></tr></tbody></table></div>
    <h3 style="margin:var(--sp-4) 0 6px;font-size:var(--fs-sm);color:var(--gray-600)">报文示例</h3>${block(paint(payload), payload)}
    <h3 style="margin:var(--sp-4) 0 6px;font-size:var(--fs-sm);color:var(--gray-600)">校验规则</h3><ul style="margin:0;padding-left:20px;font-size:var(--fs-sm)">${m.rules.map(r => `<li>${esc(r)}</li>`).join("")}</ul></section>`;
}

function draw() {
  const tags = SPEC.tags.map(t => ({ ...t, ops: OPS.filter(o => o.tag === t.name), id: "tag-" + SPEC.tags.indexOf(t) }));
  $("#docs").innerHTML = intro() + tags.map(t => `<section class="group" id="${t.id}" data-group><div class="group-head"><h2>${esc(t.name)}</h2><span>${t.ops.length} 个</span></div><p class="lede">${esc(t.description)}</p>${t.ops.map(opRow).join("")}</section>`).join("")
    + `<p class="none" id="none" hidden>没有匹配的接口，换个关键词试试。</p>` + mqtt();
  $("#toc").innerHTML = `<a href="#rules">通用规则</a><hr>` + tags.map(t => `<a href="#${t.id}" data-toc="${t.id}">${esc(t.name)}<b>${t.ops.length}</b></a>`).join("") + `<hr><a href="#mqtt">MQTT 报文</a>`;
  $("#count").textContent = `${OPS.length} 个接口 · ${tags.length} 个分组`;
  $("#base").textContent = SPEC.servers[0].url;
  icons();
}

function applyFilter() {
  const q = filter.q.trim().toLowerCase();
  let shown = 0;
  for (const op of OPS) {
    const hit = (!q || op.hay.includes(q)) && (!filter.method || op.method === filter.method);
    $("#" + op.id).hidden = !hit; shown += hit;
  }
  for (const g of $$("[data-group]")) {
    const n = $$(".op:not([hidden])", g).length;
    g.hidden = !n; $(`[data-toc="${g.id}"]`)?.classList.toggle("dim", !n);
  }
  $("#none").hidden = shown > 0;
}

function toggle(op, force) {
  const el = $("#" + op.id), body = $(".op-body", el), open = force ?? body.hidden;
  if (open && !body.dataset.ready) { body.innerHTML = opBody(op); body.dataset.ready = "1"; icons(); }
  body.hidden = !open; el.classList.toggle("open", open); $(".op-head", el).setAttribute("aria-expanded", open);
  if (open) history.replaceState(null, "", "#" + op.id);
}

async function run(op, box) {
  const btn = $("[data-run]", box), status = $("[data-status]", box), result = $("[data-result]", box);
  let path = op.path; const qs = new URLSearchParams();
  for (const i of $$("[data-param]", box)) {
    const v = i.value.trim();
    if (i.dataset.in === "path") path = path.replace("{" + i.dataset.param + "}", encodeURIComponent(v));
    else if (v !== "") qs.set(i.dataset.param, v);
  }
  const url = path + (qs.toString() ? "?" + qs : ""), init = { method: op.method, cache: "no-store" };
  let shown = null;
  if (op.method === "POST") {
    let body;
    try { body = JSON.parse($("[data-body]", box).value || "{}"); } catch (e) { status.innerHTML = `<b class="bad">!</b>请求体不是合法的 JSON：${esc(e.message)}`; return; }
    if (op["x-image"]) {
      if (picked[op.id]) body.image = picked[op.id];
      else if (!/^data:|^[A-Za-z0-9+/=]{100,}/.test(String(body.image || ""))) { status.innerHTML = `<b class="bad">!</b>请先选一张图片`; return; }
    }
    init.headers = { "Content-Type": "application/json", "X-Workstation": "local" };
    init.body = JSON.stringify(body);
    shown = JSON.stringify(op["x-image"] ? { ...body, image: "<图片 base64，约 " + Math.round(String(body.image).length / 1024) + " KB>" } : body);
  }
  btn.disabled = true; status.textContent = "请求中…"; result.innerHTML = "";
  const t0 = performance.now();
  try {
    const r = await fetch(url, init), blob = await r.blob(), ms = Math.round(performance.now() - t0);
    const type = (r.headers.get("Content-Type") || "").split(";")[0], size = blob.size;
    status.innerHTML = `<b class="${r.ok ? "" : "bad"}">${r.status}</b>${ms} ms · ${esc(type || "未知类型")} · ${size < 1024 ? size + " B" : (size / 1024).toFixed(1) + " KB"}`;
    let out = "";
    if (type.startsWith("image/")) out = `<img alt="返回的图片" src="${URL.createObjectURL(blob)}">`;
    else if (type.includes("json") || type.startsWith("text/")) {
      let txt = (await blob.text()).replace(/^﻿/, ""), raw = txt, note = "";
      if (type.includes("json")) { try { txt = raw = JSON.stringify(JSON.parse(txt), null, 2); } catch { /* 原样显示 */ } }
      if (txt.length > LIMIT) { note = `<p class="note">返回共 ${txt.length} 个字符，这里只显示前 ${LIMIT} 个；「复制」拿到的是完整内容。</p>`; txt = txt.slice(0, LIMIT) + "\n…"; }
      out = block(type.includes("json") ? paint(txt) : esc(txt), raw) + note;
    } else out = `<p class="note">返回的是二进制内容，这里不展开显示。</p>`;
    const cmd = curl(op, url, shown);
    result.innerHTML = `<section><h3>返回内容</h3>${out}</section><section><h3>等价的命令行</h3>${block(esc(cmd), cmd)}</section>`;
  } catch (e) {
    status.innerHTML = `<b class="bad">×</b>请求没有发出去：${esc(e.message)}（工作台可能已停止）`;
  } finally { btn.disabled = false; }
}

function pickImage(op, box, dataUrl, label) {
  picked[op.id] = dataUrl;
  $("[data-picked]", box).innerHTML = `<img alt="" src="${dataUrl}"> ${esc(label)}`;
}
const toDataUrl = blob => new Promise((ok, bad) => { const f = new FileReader(); f.onload = () => ok(f.result); f.onerror = bad; f.readAsDataURL(blob); });

// 取当前库里的真实编号，给「试一试」当默认值
async function loadCtx() {
  const j = async u => { const r = await fetch(u, { cache: "no-store" }); if (!r.ok) throw new Error(u); return r.json(); };
  try {
    let s; try { s = await j("/api/state?task=" + encodeURIComponent(ctx.task)); } catch { ctx.task = "TRAIN"; s = await j("/api/state?task=TRAIN"); }
    ctx.tasks = s.tasks; ctx.task = s.task.id;
    ctx.event = (s.events.find(e => e.asset) || s.events[0] || {}).id || "";
    ctx.asset = (s.assets.find(a => (a.mime || "").startsWith("image/")) || s.assets[0] || {}).id || "";
    ctx.revision = null;
    if (ctx.event) { const d = await j("/api/event?id=" + encodeURIComponent(ctx.event)); ctx.revision = d.history.at(-1)?.id ?? null; }
    const c = await j("/api/config"); ctx.device = c.device; $("#build").textContent = "版本 " + c.build;
  } catch { /* 取不到就用清单里的示例值 */ }
  $("#task").innerHTML = (ctx.tasks.length ? ctx.tasks : [{ id: ctx.task, title: ctx.task }]).map(t => `<option value="${esc(t.id)}" ${t.id === ctx.task ? "selected" : ""}>${esc(t.title)}（${esc(t.id)}）</option>`).join("");
  $("#ctxNote").textContent = ctx.event ? `示例值取自该任务：线索 ${ctx.event}${ctx.asset ? "，素材 " + ctx.asset : ""}。` : "该任务下还没有线索，示例值用清单里的默认值。";
  $("#back").href = "/?task=" + encodeURIComponent(ctx.task);
}

document.addEventListener("click", async e => {
  const t = e.target.closest("[data-copy],[data-open-try],[data-run],[data-sample-image],[data-method],.op-head");
  if (!t) return;
  if (t.dataset.copy != null) { try { await navigator.clipboard.writeText(t.dataset.copy); toast("已复制"); } catch { toast("复制失败，请手动选择"); } return; }
  if (t.dataset.method != null) { filter.method = t.dataset.method; $$(".chip").forEach(c => c.classList.toggle("active", c === t)); return applyFilter(); }
  const op = OPS.find(o => o.id === t.closest("[data-op]")?.dataset.op);
  if (!op) return;
  if (t.classList.contains("op-head")) return toggle(op);
  const box = t.closest("[data-try]");
  if (t.dataset.openTry) { const form = $(".try-form", box); if (!form.dataset.ready) { form.innerHTML = tryForm(op); form.dataset.ready = "1"; icons(); } form.hidden = !form.hidden; t.lastChild.textContent = form.hidden ? "试一试" : "收起"; return; }
  if (t.dataset.sampleImage != null) { try { const r = await fetch("/media/" + encodeURIComponent(ctx.asset)); pickImage(op, box, await toDataUrl(await r.blob()), "素材 " + ctx.asset); } catch { toast("读取素材失败"); } return; }
  if (t.dataset.run) return run(op, box);
});
document.addEventListener("change", async e => {
  if (e.target.matches("[data-file]") && e.target.files[0]) {
    const f = e.target.files[0], op = OPS.find(o => o.id === e.target.closest("[data-op]").dataset.op);
    if (f.size > 12 * 1024 * 1024) return toast("图片不能超过 12 MB");
    pickImage(op, e.target.closest("[data-try]"), await toDataUrl(f), f.name);
  }
  if (e.target.id === "task") {       // 换任务：示例值跟着换，已展开的面板重画
    ctx.task = e.target.value; await loadCtx();
    for (const el of $$(".op-body[data-ready]")) { delete el.dataset.ready; const op = OPS.find(o => o.id === el.parentElement.id); if (!el.hidden) { el.innerHTML = opBody(op); el.dataset.ready = "1"; } }
    icons(); toast("示例值已切换到 " + ctx.task);
  }
});
$("#q").addEventListener("input", e => { filter.q = e.target.value; applyFilter(); });

(async () => {
  try {
    const r = await fetch("/api/openapi.json", { cache: "no-store" });
    if (!r.ok) throw new Error(r.status);
    SPEC = await r.json();
  } catch {
    $("#docs").innerHTML = `<p class="none">读不到接口清单（/api/openapi.json）。如果刚更新过程序，请重启工作台后再打开本页。</p>`; icons(); return;
  }
  OPS = flatten(SPEC);
  await loadCtx();
  draw();
  const target = OPS.find(o => "#" + o.id === location.hash);
  if (target) { toggle(target, true); $("#" + target.id).scrollIntoView(); }
})();
