"use strict";
const runCache=new Map(), agentBusy=new Set();
let historySeq=0;
function agentView(){
 const model=cfg.llm, result=runCache.get(task);
 return `<section class="panel">${panelHead("bot","巡检智能体",`<span class="tag ${model?"field":"gray"}">${E(model||"未配置模型")}</span>`)}
 <form id="agentAsk" class="form"><label>询问当前任务<input name="question" maxlength="500" required placeholder="例如：列出当前任务的核查清单"></label>
 <div class="actions"><button class="btn primary" ${!model||agentBusy.has(task)?"disabled":""}>${I("send")}${agentBusy.has(task)?"正在查询":"提交问题"}</button><small>仅查询当前任务，不控制设备</small></div></form>
 <form id="agentTools" class="tools agent-tools"><input name="keyword" aria-label="查询关键词" maxlength="100" placeholder="笼位、事件号或关键词"><select name="status" aria-label="核查状态">${opt("","全部状态")}${states.map(x=>opt(x,x)).join("")}</select><label><input type="checkbox" name="today"> 仅今日建档</label>
 ${[["search","search","查询记录"],["report","file-text","生成报告"],["checks","list-checks","核查清单"]].map(([m,ic,l])=>`<button class="btn" value="${m}" ${agentBusy.has(task)?"disabled":""}>${I(ic)}${l}</button>`).join("")}</form><p id="agentMessage" class="note" role="status"></p></section>
 <div id="agentResult">${result?agentResult(result):""}</div><section class="panel section">${panelHead("history","工具调用记录")}<div id="agentHistory"></div></section>`;
}
function agentResult(r){
 const f=r.filters;
 return `<section class="panel section">${panelHead("file-search",r.title,iconBtn("downloadRun","download","导出本次结果"))}
 <p class="hint">${E(r.answer)}</p><p class="note">${E(r.model?"模型路由："+r.model:"数据库工具")} · ${E(r.question||"手动筛选")} · ${E(f.keyword||"全部关键词")} / ${E(f.status||"全部状态")} / ${f.today?"今日建档":"全时段"} · ${E(dd(r.stamp))}</p>
 ${r.total>50?"<p>仅列出最近 50 条，统计覆盖全部匹配记录。</p>":""}
 ${r.records.length?`<div class="tablewrap"><table><thead><tr><th>来源事件</th><th>线索 / 笼位</th><th>证据</th><th>状态</th>${r.tool==="checks"?"<th>核查任务</th>":""}</tr></thead><tbody>${r.records.map(e=>`<tr><td><button class="link mono" data-event="${E(e.id)}">${E(e.id)}</button></td><td>${E(e.title)} · ${E(e.loc)}</td><td>${e.asset?"有素材":"无素材"} · ${e.samples} 条报文</td><td>${tag(e.status)}</td>${r.tool==="checks"?`<td><button class="link" data-assign="${E(e.id)}">确认派发</button></td>`:""}</tr>`).join("")}</tbody></table></div>`:""}</section>`;
}
async function loadAgentHistory(){
 const el=$("#agentHistory"),n=++historySeq,t=task;
 try{const list=await api("/api/agent-history?task="+encodeURIComponent(t));if(n!==historySeq||!el?.isConnected)return;
 el.innerHTML=list.map(r=>`<button class="agent-log" data-run="${E(r.id)}"><strong>${E(r.title)}</strong><span>${E(r.model||"数据库工具")} · ${E(r.filters.keyword||"全部关键词")} · ${r.total} 条</span><small>${E(dd(r.stamp))}</small></button>`).join("")||empty("还没有工具调用记录，在上方提个问题试试");el._runs=list;icons()}catch(e){if(el?.isConnected)el.textContent=e.message}
}
document.addEventListener("submit",async ev=>{
 const f=ev.target;if(!["agentAsk","agentTools","assignAgent"].includes(f.id))return;
 ev.preventDefault();const v=Object.fromEntries(new FormData(f)),t=task;
 if(f.id==="assignAgent"){
   const b=f.querySelector("button[type=submit]");b.disabled=true;
   try{await api("/api/agent-assign",{task:t,...v});closeDialog();await refresh();render();toast("核查任务已登记到事件流水")}catch(e){msg(e)}finally{b.disabled=false}return;
 }
 if(agentBusy.has(t))return;agentBusy.add(t);const mode=f.id==="agentAsk"?"ask":ev.submitter?.value||"search";
 document.querySelectorAll("#agentAsk button,#agentTools button").forEach(x=>x.disabled=true);
 $("#agentMessage").textContent=mode==="ask"?"正在调用本机语言模型…":"正在读取事件库…";
 try{const r=await api("/api/agent-run",{mode,task:t,...v,today:v.today==="on"});runCache.set(t,r);if(t===task&&page==="agent"){render();$("#agentMessage").textContent="查询完成"}}
 catch(e){if(t===task&&page==="agent")$("#agentMessage").textContent=e.message}
 finally{agentBusy.delete(t);if(t===task&&page==="agent"){document.querySelectorAll("#agentTools button").forEach(x=>x.disabled=false);const b=$("#agentAsk button");b.disabled=!cfg.llm;b.innerHTML=I("send")+"提交问题";icons()}}
});
document.addEventListener("click",ev=>{
 const b=ev.target.closest("button");if(!b||page!=="agent")return;
 if(b.dataset.run){const r=$("#agentHistory")._runs?.find(x=>x.id===b.dataset.run);if(r){runCache.set(task,r);render()}}
 const r=runCache.get(task);if(!r)return;
 if(b.dataset.assign){dialog("确认核查任务",`<form id="assignAgent" class="form"><p>来源事件：${E(b.dataset.assign)} · ${E(r.title)}</p><input type="hidden" name="event" value="${E(b.dataset.assign)}"><input type="hidden" name="run" value="${E(r.id)}"><label>核查负责人<input name="actor" required maxlength="80"></label><div class="error"></div><div class="foot">${btn("close","x","取消")}<button type="submit" class="btn primary">确认派发</button></div></form>`)}
 if(b.dataset.action==="downloadRun"){const u=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=u;a.download=r.id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)}
});
