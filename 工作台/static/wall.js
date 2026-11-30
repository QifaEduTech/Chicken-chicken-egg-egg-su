"use strict";
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));
const esc = x => String(x ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[c]));
const empty = (s, hint = "") => `<div class="empty"><b>${esc(s)}</b>${hint ? `<span>${esc(hint)}</span>` : ""}</div>`;
// 画布和 SVG 的颜色从 wall.css 的变量取，保证和面板同一套色
const cssVar = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
const C = {
  teal: cssVar("--teal", "#10d9a0"), cyan: cssVar("--cyan", "#38bdf8"), amber: cssVar("--amber", "#f59e0b"), red: cssVar("--red", "#f43f5e"),
  axis: cssVar("--axis", "#7aa0c7"), grid: cssVar("--grid", "rgba(56,189,248,0.13)")
};
const fmtTime = s => {
  try { return new Date(s).toLocaleString("zh-CN", { hour12: false }); }
  catch { return String(s || ""); }
};
const nowHMS = () => new Date().toLocaleTimeString("zh-CN", { hour12: false });

let task = new URLSearchParams(location.search).get("task") || "TRAIN";
let assets = [], liveFeeds = [], current = "", seq = 0, stopLive = null;
let demoStep = 0;       // 0=待命 1=巡场 2=视听告警+播报 3=双人隔离 4=15天智能体溯源
let voiceEnabled = true;
let lastSpoken = "";
let patrolTimer = null;
let patrolPos = 10;
let patrolDir = 1;
let customLogs = [];
let baseState = null;

const CAGES = ["1-1", "1-2", "1-3", "1-4", "2-1", "2-2", "2-3", "2-4"];

// 近15天环境模拟/聚合曲线（夜间温差 ℃ 与 氨气峰值 ppm，后5天出现明显局部波动）
const TREND_DAYS = Array.from({ length: 15 }, (_, i) => {
  const d = new Date(Date.now() - (14 - i) * 86400000);
  return `${d.getMonth() + 1}/${d.getDate()}`;
});
const TREND_TEMP_DIFF = [2.1, 2.3, 1.9, 2.4, 2.2, 2.5, 2.6, 2.8, 3.1, 3.4, 4.6, 5.4, 5.9, 6.2, 6.5];
const TREND_NH3 =       [7.2, 7.8, 7.5, 8.1, 8.0, 8.6, 9.1, 9.5, 10.4, 11.8, 14.5, 16.8, 18.2, 19.4, 20.1];

/* ==================== 实时时钟 ==================== */
function updateClock() {
  const el = $("#clock");
  if (el) el.textContent = nowHMS();
}
updateClock();
setInterval(updateClock, 1000);

/* ==================== 中文语音播报（优先播放真实神经语音 MP3） ==================== */
let alertAudio = null;
function stopVoice() {
  if (alertAudio) {
    try { alertAudio.pause(); alertAudio.currentTime = 0; } catch {}
  }
  if ("speechSynthesis" in window) {
    try { window.speechSynthesis.cancel(); } catch {}
  }
}

function speak(text) {
  lastSpoken = text;
  if (!voiceEnabled) return;
  stopVoice();
  try {
    alertAudio = new Audio("/alert_voice.mp3?v=" + Date.now());
    alertAudio.play().catch(() => {
      if ("speechSynthesis" in window) {
        const u = new SpeechSynthesisUtterance(text);
        u.lang = "zh-CN";
        u.rate = 1.05;
        window.speechSynthesis.speak(u);
      }
    });
  } catch { /* ignore */ }
}

/* ==================== 听觉声纹 Canvas 动效 ==================== */
let audioPhase = 0;
function drawAudioWave() {
  const canvas = $("#audioCanvas");
  if (canvas) {
    const ctx = canvas.getContext("2d");
    const w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    // 基准参考线
    ctx.strokeStyle = C.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();

    const isAlert = demoStep === 2;
    const isPatrol = demoStep >= 1;
    const bars = 46;
    const gap = w / bars;

    for (let i = 0; i < bars; i++) {
      const x = i * gap + gap * 0.2;
      const bw = Math.max(3, gap * 0.52);
      const base = isPatrol ? 0.25 : 0.12;
      const wave = Math.abs(Math.sin(audioPhase + i * 0.38)) * (isPatrol ? 0.35 : 0.14);
      // 咳嗽告警脉冲峰
      const spike = isAlert && i >= 16 && i <= 26
        ? Math.abs(Math.sin(audioPhase * 2.2 + i * 0.7)) * 0.58 + 0.22
        : 0;
      const amp = Math.min(0.95, base + wave + spike);
      const bh = Math.max(4, amp * (h - 14));
      const y = (h - bh) / 2;

      if (isAlert && i >= 16 && i <= 26) {
        ctx.fillStyle = C.red;
      } else if (demoStep >= 3) {
        ctx.fillStyle = C.cyan;
      } else {
        ctx.fillStyle = C.teal;
      }
      ctx.fillRect(x, y, bw, bh);
    }
    audioPhase += isAlert ? 0.18 : (isPatrol ? 0.09 : 0.04);
  }
  requestAnimationFrame(drawAudioWave);
}
requestAnimationFrame(drawAudioWave);

/* ==================== 近15天环境波动趋势 SVG 图 ==================== */
function renderTrendChart(highlightAnomaly) {
  const host = $("#trendChart");
  if (!host) return;
  const W = 420, H = 136;
  const padL = 28, padR = 12, padT = 12, padB = 22;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const xAt = i => padL + (i / (TREND_DAYS.length - 1)) * plotW;
  const yTemp = v => padT + plotH - (v / 8.0) * plotH;      // 0..8 ℃
  const yNh3  = v => padT + plotH - (v / 24.0) * plotH;     // 0..24 ppm

  const tempPts = TREND_TEMP_DIFF.map((v, i) => `${xAt(i).toFixed(1)},${yTemp(v).toFixed(1)}`).join(" ");
  const nh3Pts  = TREND_NH3.map((v, i) => `${xAt(i).toFixed(1)},${yNh3(v).toFixed(1)}`).join(" ");

  const anomX1 = xAt(10).toFixed(1);
  const anomW  = (xAt(14) - xAt(10)).toFixed(1);

  const gridY = [0.25, 0.5, 0.75, 1].map(r => {
    const y = (padT + plotH * r).toFixed(1);
    return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${C.grid}" stroke-dasharray="3 3"/>`;
  }).join("");

  const xLabels = [0, 4, 9, 14].map(i =>
    `<text x="${xAt(i).toFixed(1)}" y="${H - 5}" text-anchor="middle" fill="${C.axis}" font-size="11">${TREND_DAYS[i]}</text>`
  ).join("");

  const bandOpacity = highlightAnomaly ? "0.28" : "0.13";
  const bandStroke = highlightAnomaly ? "rgba(244,63,94,0.85)" : "rgba(244,63,94,0.35)";

  host.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-label="近15天环境波动趋势图">
      <defs>
        <linearGradient id="tempFill" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${C.cyan}" stop-opacity="0.32"/>
          <stop offset="100%" stop-color="${C.cyan}" stop-opacity="0.02"/>
        </linearGradient>
      </defs>
      ${gridY}
      <rect x="${anomX1}" y="${padT}" width="${anomW}" height="${plotH}"
            fill="rgba(244,63,94,${bandOpacity})" stroke="${bandStroke}" stroke-width="1" rx="3"/>
      <text x="${(Number(anomX1) + Number(anomW) / 2).toFixed(1)}" y="${padT + 14}"
            text-anchor="middle" fill="#fda4af" font-size="11" font-weight="700">近5天异常波动</text>
      <polygon points="${xAt(0)},${padT + plotH} ${tempPts} ${xAt(14)},${padT + plotH}" fill="url(#tempFill)"/>
      <polyline points="${tempPts}" fill="none" stroke="${C.cyan}" stroke-width="2.2" stroke-linejoin="round"/>
      <polyline points="${nh3Pts}"  fill="none" stroke="${C.amber}" stroke-width="2" stroke-dasharray="4 2.5" stroke-linejoin="round"/>
      ${highlightAnomaly ? `<circle cx="${xAt(14)}" cy="${yTemp(TREND_TEMP_DIFF[14])}" r="4.5" fill="${C.cyan}" stroke="#fff" stroke-width="1.5"/>
                            <circle cx="${xAt(14)}" cy="${yNh3(TREND_NH3[14])}" r="4.5" fill="${C.amber}" stroke="#fff" stroke-width="1.5"/>` : ""}
      ${xLabels}
      <text x="4" y="${padT + 9}" fill="${C.axis}" font-size="11">高</text>
      <text x="4" y="${padT + plotH}" fill="${C.axis}" font-size="11">低</text>
    </svg>`;
}

/* ==================== 立体笼位态势渲染 ==================== */
function renderCages() {
  const grid = $("#cageGrid");
  if (!grid) return;

  grid.innerHTML = CAGES.map(id => {
    let cls = "cage";
    let tag = "正常";
    if (id === "1-2") {
      if (demoStep === 2) { cls += " cough"; tag = "咳嗽告警"; }
      else if (demoStep >= 3) { cls += " isolated"; tag = "已移入隔离笼"; }
    } else if (id === "2-2") {
      if (demoStep === 2) { cls += " infertile"; tag = "绝产告警"; }
      else if (demoStep >= 3) { cls += " isolated"; tag = "已移入淘汰笼"; }
    }
    return `<div class="${cls}"><div class="c-id">${id}号笼</div><div class="c-tag">${tag}</div></div>`;
  }).join("");

  const coughBox = $("#isoCoughBox");
  const infBox = $("#isoInfertileBox");
  if (demoStep >= 3) {
    coughBox.classList.add("active-cough");
    infBox.classList.add("active-infertile");
    $("#isoCoughCount").textContent = "1";
    $("#isoInfertileCount").textContent = "1";
    $("#isoCoughTags").innerHTML = `<span class="iso-chip">1-2号笼 · 嵌入式复核</span>`;
    $("#isoInfertileTags").innerHTML = `<span class="iso-chip">2-2号笼 · PCB复核</span>`;
  } else {
    coughBox.classList.remove("active-cough");
    infBox.classList.remove("active-infertile");
    $("#isoCoughCount").textContent = "0";
    $("#isoInfertileCount").textContent = "0";
    $("#isoCoughTags").innerHTML = `<span class="empty-tag">暂无转入</span>`;
    $("#isoInfertileTags").innerHTML = `<span class="empty-tag">暂无转入</span>`;
  }
}

/* ==================== 巡诊小车移动动画 ==================== */
function setPatrolMotion(running) {
  if (patrolTimer) { clearInterval(patrolTimer); patrolTimer = null; }
  const node = $("#robotNode");
  if (!node) return;
  if (!running) {
    if (demoStep === 0) node.style.left = "8%";
    return;
  }
  patrolTimer = setInterval(() => {
    patrolPos += patrolDir * 24;
    if (patrolPos >= 90) { patrolPos = 90; patrolDir = -1; }
    if (patrolPos <= 10) { patrolPos = 10; patrolDir = 1; }
    node.style.left = patrolPos + "%";
  }, 1500);
}

/* ==================== 联调步骤切换（核心编排） ==================== */
function pushLog(action, actor, detail, alertRow = false) {
  customLogs.unshift({ action, actor, detail, stamp: nowHMS(), alertRow });
  if (customLogs.length > 10) customLogs.pop();
}

function applyDemoStep(step) {
  demoStep = step;

  // 更新顶部步骤条与底部按钮状态
  $$(".step-item").forEach(btn => {
    const s = Number(btn.dataset.step);
    btn.classList.toggle("active", s === step);
    btn.classList.toggle("done", step > 0 && s < step);
  });
  $$(".demo-btn[data-demo]").forEach(btn => {
    const s = Number(btn.dataset.demo);
    btn.classList.toggle("active", s > 0 && s === step);
  });

  const banner = $("#alertBanner");
  const overlay = $("#visionOverlay");
  const audioBadge = $("#audioBadge");
  const audioStatus = $("#audioStatusText");
  const patrolState = $("#patrolState");
  const trendSummary = $("#trendSummary");
  const agentBadge = $("#agentBadge");

  if (step === 0) {
    customLogs = [];
    setPatrolMotion(false);
    banner.classList.add("hidden");
    overlay.classList.add("hidden");
    audioBadge.className = "badge ok"; audioBadge.textContent = "平稳监测中";
    audioStatus.textContent = "频谱平稳 · 无异常咳嗽";
    patrolState.className = "badge ok"; patrolState.textContent = "巡检待命";
    trendSummary.className = "trend-summary";
    trendSummary.textContent = "近15天环境曲线已接入，支持智能体溯源交叉验证";
    agentBadge.className = "badge info"; agentBadge.textContent = "待触发";
    resetAgentCards();
  }

  if (step === 1) {
    setPatrolMotion(true);
    banner.classList.add("hidden");
    overlay.classList.add("hidden");
    audioBadge.className = "badge info"; audioBadge.textContent = "实时采集中";
    audioStatus.textContent = "麦克风阵列实时监测风机背景下的咳嗽频段…";
    patrolState.className = "badge info"; patrolState.textContent = "手动巡场中 · 急停就绪";
    pushLog("启动全链路设备巡场", "智能体/嵌入式", "SSH 校验通过，双路影像与音频流实时回传");
  }

  if (step === 2) {
    setPatrolMotion(false);
    $("#robotNode").style.left = "38%";
    banner.classList.remove("hidden");
    overlay.classList.remove("hidden");
    $("#alertTitle").textContent = "语音播报告警 · 发现 2 处异常笼位";
    $("#alertDetail").textContent = "1-2号笼听觉捕捉异常咳嗽声（94.6%）｜ 2-2号笼视觉识别鸡冠萎缩/蜡黄鸡喙（96.2%），请现场人员立刻核查！";
    audioBadge.className = "badge danger"; audioBadge.textContent = "咳嗽告警！";
    audioStatus.textContent = "命中异常咳嗽声纹 · 锁定 1-2 号笼";
    patrolState.className = "badge danger"; patrolState.textContent = "发现2处异常 · 语音播报中";
    pushLog("视听双检命中 2 处问题鸡", "计算机视觉/听觉", "1-2号笼疑似咳嗽鸡 · 2-2号笼疑似绝产鸡", true);
    speak("注意！系统监测到两处异常：1-2号笼发现疑似咳嗽鸡，2-2号笼发现疑似绝产鸡，请现场人员立刻前往复核处置！");
  }

  if (step === 3) {
    setPatrolMotion(false);
    banner.classList.add("hidden");
    overlay.classList.add("hidden");
    audioBadge.className = "badge ok"; audioBadge.textContent = "已核查隔离";
    audioStatus.textContent = "1-2号笼病鸡已转入隔离观察笼";
    patrolState.className = "badge ok"; patrolState.textContent = "双人复核完成 · 已分类隔离";
    pushLog("1-2号笼咳嗽鸡已移入隔离观察笼", "嵌入式开发工程师", "人工复核确认呼吸道异常，已阻断同排传染");
    pushLog("2-2号笼绝产鸡已移入待淘汰分群笼", "PCB设计与制作工程师", "人工复核确认蜡黄喙/冠萎缩，杜绝饲料空耗");
  }

  if (step === 4) {
    setPatrolMotion(false);
    banner.classList.add("hidden");
    overlay.classList.add("hidden");
    audioBadge.className = "badge ok"; audioBadge.textContent = "已入档溯源";
    patrolState.className = "badge ok"; patrolState.textContent = "全链路贯通 · 溯源完成";
    trendSummary.className = "trend-summary highlight";
    trendSummary.textContent = "溯源定位：近5天夜间温差升至 6.5℃、氨气峰值达 20.1 ppm，局部通风不足是主要诱因！";
    agentBadge.className = "badge ok"; agentBadge.textContent = "交叉验证完成";
    fillAgentCards();
    pushLog("多智能体完成近15天环境溯源研判", "场长主智能体", "输出整改派工单与安全复核红线，整条链路闭环");
  }

  renderTrendChart(step >= 4);
  renderCages();
  renderKPIs();
  renderActivity();
}

function resetAgentCards() {
  ["cardEnv", "cardBio", "cardMaster"].forEach(id => $("#" + id)?.classList.remove("lit"));
  $("#envState").textContent = "待命";
  $("#bioState").textContent = "待命";
  $("#masterState").textContent = "待命";
  $("#envBody").textContent = "等待现场复核确认后，自动拉取近15天温湿度、氨气与二氧化碳历史曲线进行波动复盘。";
  $("#bioBody").textContent = "等待挂载咳嗽音频、鸡冠/鸡喙视觉证据及专业知识库，研判环境应激关联与相邻笼位风险。";
  $("#masterBody").textContent = "两路子智能体完成后，在时空维度交叉验证并输出环境异常等级、整改派工单与安全复核红线。";
  $("#safetyBar").classList.add("hidden");
}

function fillAgentCards() {
  $("#cardEnv").classList.add("lit");
  $("#envState").textContent = "15天复盘完成";
  $("#envBody").innerHTML = "汇总问题笼位所在区域<strong>近15天</strong>温湿度、氨气与CO₂曲线：近5天夜间温差波动扩大至 <strong>6.5℃</strong>，氨气峰值升至 <strong>20.1 ppm</strong>，判定存在<strong>局部通风不足与夜间温控失衡</strong>隐患。";

  $("#cardBio").classList.add("lit");
  $("#bioState").textContent = "证据关联完成";
  $("#bioBody").innerHTML = "结合 1-2 号笼咳嗽声纹、2-2 号笼鸡冠萎缩/蜡黄喙视觉证据及知识库：环境应激与两处异常高度相关，<strong>预警同排 1-1、1-3、2-1、2-3 相邻笼位</strong>存在潜在感染与产蛋下滑风险。";

  $("#cardMaster").classList.add("lit");
  $("#masterState").textContent = "异常等级：二级预警";
  $("#masterBody").innerHTML = `
    <div><strong>综合研判：</strong>近15天局部环境波动与两处问题鸡高度关联，已生成整改派工单：</div>
    <ol class="ag-list">
      <li>隔离观察笼 1-2 号鸡由兽医 2 小时内重点复查；</li>
      <li>立即排查并优化该区夜间通风与温控策略，守住不升温、不增氨底线；</li>
      <li>未来 48 小时加强同排相邻笼位视听重点巡检并归档。</li>
    </ol>`;
  $("#safetyBar").classList.remove("hidden");
}

/* ==================== 影像播放器（完整保留原相机与回放能力） ==================== */
function show(id) {
  stopLive?.(); stopLive = null;
  const side = liveFeeds.find(([key]) => id === `live-${key}`)?.[0];
  $("#feedType").textContent = side ? "现场实时" : "档案回放";
  if (side) {
    current = id;
    $("#viewer").innerHTML = `<video autoplay muted playsinline></video><p class="sub" role="status"></p><button type="button" class="hdr-btn small">重连</button>`;
    const status = $("#viewer [role=status]");
    stopLive = playRobotCamera($("#viewer video"), side, task, message => { status.textContent = message; });
    $("#viewer button").onclick = () => show(id);
    return;
  }
  const a = assets.find(x => x.id === id);
  current = a?.id || "";
  if (!a) { $("#viewer").innerHTML = empty("当前任务暂无影像", "在工作台导入素材后可在这里回放"); return; }
  const src = "/media/" + encodeURIComponent(a.id);
  const poster = /^S-mp4-([1-9])$/.exec(a.id);
  $("#viewer").innerHTML = a.mime.startsWith("video")
    ? `<video controls playsinline preload="metadata" ${poster ? `poster="/posters/${poster[1]}.jpg"` : ""} src="${src}"></video>`
    : `<img alt="${esc(a.name)}" src="${src}">`;
}

/* ==================== KPI 与动态渲染 ==================== */
function renderKPIs() {
  const s = baseState;
  const evCount = (s ? s.events.length : 0) + (demoStep >= 2 ? 2 : 0);
  const pending = (s ? s.events.filter(x => x.status === "待复核" || x.status === "需补证").length : 0) + (demoStep === 2 ? 2 : 0);
  const isolated = demoStep >= 3 ? 2 : 0;
  const assetCount = s ? s.assets.length : 0;

  $("#stats").innerHTML = [
    ["巡检事件总数", evCount, ""],
    ["待核查异常", pending, pending > 0 ? (demoStep === 2 ? "danger" : "warn") : "ok"],
    ["已分类隔离", isolated, isolated > 0 ? "ok" : ""],
    ["留存证据素材", assetCount, ""]
  ].map(([k, v, cls]) => `<div class="kpi-card ${cls}"><span class="kpi-label">${k}</span><strong class="kpi-val">${v}</strong></div>`).join("");
}

function renderActivity() {
  const host = $("#activity");
  if (!host) return;
  const merged = [
    ...customLogs.map(l => ({
      title: l.action,
      sub: `${l.actor} · ${l.detail}`,
      time: l.stamp,
      alertRow: l.alertRow
    })),
    ...(baseState ? baseState.activity.slice(0, 6).map(e => ({
      title: e.action,
      sub: `${e.event} · ${e.actor}`,
      time: (e.stamp || "").slice(11, 19),
      alertRow: false
    })) : [])
  ].slice(0, 8);

  host.innerHTML = merged.map(item => `
    <div class="list-item ${item.alertRow ? "alert-row" : ""}">
      <div><b>${esc(item.title)}</b><div class="sub">${esc(item.sub)}</div></div>
      <span class="val">${esc(item.time)}</span>
    </div>`).join("") || empty("暂无作业记录", "建档、复核、交接后会在这里滚动");
}

/* ==================== 后端实时轮询 ==================== */
async function fetchJson(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw Error();
  return r.json();
}

async function refresh() {
  const n = ++seq, t = encodeURIComponent(task);
  try {
    const [s, readings, config] = await Promise.all([
      fetchJson("/api/state?task=" + t),
      fetchJson("/api/readings?task=" + t),
      fetchJson("/api/config")
    ]);
    if (n !== seq) return;
    baseState = s;

    $("#scopePill").textContent = s.task.scope === "sample" ? "历史回放" : "现场记录";
    $("#tasks").innerHTML = s.tasks.map(x => `<option value="${esc(x.id)}">${esc(x.title)}</option>`).join("");
    $("#tasks").value = task;
    $("#back").href = "/?task=" + t;
    $("#devices").href = "/?view=devices&task=" + t;

    $("#readings").innerHTML = readings.slice(0, 6).map(({ packet: p, loc }) => `
      <div class="list-item">
        <div><b>${esc(p.metric)}</b><div class="sub">${esc(loc)} · ${esc(p.device)} · ${esc(fmtTime(p.captured).slice(5))}</div></div>
        <span class="val">${esc(p.value)} ${esc(p.unit)}</span>
      </div>`).join("") || empty("等待设备上报读数", "板卡接入后，温湿度、氨气等读数会在这里滚动");

    assets = s.assets.filter(a => /^(video|image)\//.test(a.mime));
    liveFeeds = s.task.scope === "field"
      ? Object.entries(robotCameraLabels).filter(([side]) => config.cameraStreams[side])
      : [];
    const feeds = [...assets.map(a => [a.id, a.name]), ...liveFeeds.map(([side, label]) => [`live-${side}`, label + " · 实时"])];
    $("#feeds").innerHTML = (assets.length ? "" : `<option value="">选择影像</option>`) +
      feeds.map(([id, label]) => `<option value="${esc(id)}">${esc(label)}</option>`).join("");
    $("#feeds").hidden = !feeds.length;
    if (!current || !feeds.some(([id]) => id === current)) show(assets[0]?.id);
    $("#feeds").value = current;

    renderKPIs();
    renderActivity();
    $("#updated").className = "";
    $("#updated").textContent = "同步 " + nowHMS();
  } catch {
    if (n === seq) {
      $("#updated").className = "stale";
      $("#updated").textContent = "同步异常 · 保持上次缓存";
    }
  }
}

/* ==================== 事件绑定与快捷键 ==================== */
$("#tasks").onchange = e => {
  task = e.target.value;
  location.assign("/screen?task=" + encodeURIComponent(task));
};
$("#feeds").onchange = e => show(e.target.value);

$("#voiceToggle").onclick = () => {
  voiceEnabled = !voiceEnabled;
  $("#voiceToggle").classList.toggle("active", voiceEnabled);
  $("#voiceToggle").textContent = voiceEnabled ? "语音播报：开" : "语音播报：关";
  if (!voiceEnabled) stopVoice();
};

$("#replayVoice").onclick = () => {
  if (lastSpoken) speak(lastSpoken);
};

$("#full").onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    $("#updated").textContent = "当前窗口不支持全屏";
  }
};
document.onfullscreenchange = () => {
  $("#full").textContent = document.fullscreenElement ? "退出全屏" : "全屏显示";
};

$$(".step-item").forEach(btn => {
  btn.onclick = () => applyDemoStep(Number(btn.dataset.step));
});
$$(".demo-btn[data-demo]").forEach(btn => {
  btn.onclick = () => applyDemoStep(Number(btn.dataset.demo));
});

window.addEventListener("keydown", e => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if (["1", "2", "3", "4"].includes(e.key)) applyDemoStep(Number(e.key));
  else if (e.key === "r" || e.key === "R") applyDemoStep(0);
});

window.addEventListener("pagehide", () => { stopLive?.(); stopLive = null; });
window.addEventListener("pageshow", e => { if (e.persisted && current.startsWith("live-")) show(current); });

// 初始化渲染与轮询
applyDemoStep(0);
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 5000);
