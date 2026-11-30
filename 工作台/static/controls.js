"use strict";
let hwTestStatus="", liveDrive=null, idleTimer, stopRobotPreview=null;
const hwButton=(act,ic,label,primary=false)=>`<button type="button" class="btn ${primary?"primary":""}" data-hw="${act}">${I(ic)}${E(label)}</button>`;
const hwSubmit=label=>`<button type="submit" class="btn primary">${I("check")}${E(label)}</button>`;
const portInput=(k,label)=>`<label>${label}<input name="${k}" type="number" min="1" max="65535" required value="${cfg.device[k]}"></label>`;
const resultLine=`<p class="hint" id="hwResult" role="status"></p><div class="error" role="alert"></div>`;
function streamMode(side){const p=cfg.device,k="stream_"+side;if(!(k in p))return "auto";if(p[k]==="")return "off";return p[k]===(cfg.cameraAuto||{})[side]?"auto":"custom"}
function autoStream(ip,id,side){const hex=[...ip].map(ch=>ch.charCodeAt(0).toString(16).toUpperCase().padStart(2,"0")).join("");return `http://${ip}/irobot/${id}_${hex}_${side==="left"?1:2}_1.live.flv`}
function settingsView(){
 const p=cfg.device;
 const streamRow=([side,label])=>{const mode=streamMode(side);return `<div class="streamrow" data-side="${side}"><label>${label}<select name="mode_${side}">${opt("auto","按相机 IP 自动生成",mode)}${opt("custom","手动填写完整地址",mode)}${opt("off","停用这一路",mode)}</select></label><label class="streamurl" ${mode==="custom"?"":"hidden"}>HTTP-FLV 地址<input name="stream_${side}" maxlength="1024" value="${E(mode==="custom"?p["stream_"+side]:"")}" placeholder="http://192.168.x.x/….flv"></label><small class="mono streamauto" ${mode==="auto"?"":"hidden"}>${E((cfg.cameraAuto||{})[side]||"")}</small></div>`};
 dialog("机器人连接配置",`<form class="form" id="hwSettings"><h3 class="formhead">工控机</h3><div class="fields"><label>工控机 IPv4<input name="host" required value="${E(p.host)}"></label><label>SSH 用户名<input name="user" required value="${E(p.user)}"></label>
 ${portInput("ssh","底盘 SSH 端口")}${portInput("lift","升降 HTTP 端口")}</div>
 <h3 class="formhead">相机</h3><div class="fields"><label>相机 IPv4<input name="cam_host" value="${E(p.cam_host||"")}" placeholder="留空 = 与工控机相同（${E(p.host)}）" inputmode="decimal"></label><label>相机设备号<input name="cam_id" required maxlength="32" pattern="[0-9]{1,32}" value="${E(p.cam_id||"")}"></label>${portInput("camera","原厂相机管理端口")}</div>
 ${Object.entries(robotCameraLabels).map(streamRow).join("")}
 <p class="note">换机器人或相机改了 IP 时，只需改「相机 IPv4」，两路流地址会自动跟着变；原厂地址规则：<span class="mono">http://IP/irobot/设备号_IP十六进制_通道_1.live.flv</span>。</p>
 <div class="foot">${hwButton("test","activity","检测已保存配置")}${hwSubmit("保存连接配置")}</div>${resultLine}</form>`);
}
function syncSettings(f){const host=f.querySelector("[name=host]").value.trim(),ip=f.querySelector("[name=cam_host]").value.trim()||host,id=f.querySelector("[name=cam_id]").value.trim();f.querySelector("[name=cam_host]").placeholder=`留空 = 与工控机相同（${host}）`;
 f.querySelectorAll(".streamrow").forEach(row=>{const side=row.dataset.side,mode=row.querySelector("select").value;row.querySelector(".streamurl").hidden=mode!=="custom";const a=row.querySelector(".streamauto");a.hidden=mode!=="auto";a.textContent=/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)&&/^\d{1,32}$/.test(id)?autoStream(ip,id,side):"填好相机 IP 与设备号后自动生成"})}
document.addEventListener("input",e=>{const f=e.target.closest&&e.target.closest("#hwSettings");if(f)syncSettings(f)});
document.addEventListener("change",e=>{const f=e.target.closest&&e.target.closest("#hwSettings");if(f)syncSettings(f)});
function robotPreview(){
 const taskId=task;
 const options=Object.entries(robotCameraLabels).filter(([side])=>cfg.cameraStreams[side]);
 if(!options.length){settingsView();return;}
 dialog("机器人实时画面",`<div class="form" id="robotPreview"><div class="actions"><label>相机 <select aria-label="机器人相机">${options.map(([side,label])=>opt(side,label)).join("")}</select></label>${btn("reconnectRobotCamera","refresh-cw","重连")}</div><div class="mediaframe"><video autoplay muted playsinline></video></div><p class="hint" role="status"></p><div class="error" role="alert"></div><div class="foot"><button type="button" class="btn primary" id="robotFrame" disabled>${I("aperture")}抓帧入库</button></div></div>`);
 const panel=$("#robotPreview"),video=panel.querySelector("video"),select=panel.querySelector("select"),status=panel.querySelector("[role=status]"),save=$("#robotFrame");
 let ready=false,saving=false;
 function connect(){
   stopRobotPreview?.();
   stopRobotPreview=playRobotCamera(video,select.value,taskId,(message,live)=>{
     ready=live;status.textContent=message;save.disabled=!live||saving;
   });
 }
 select.onchange=connect;
 panel.querySelector('[data-action="reconnectRobotCamera"]').onclick=connect;
 save.onclick=async()=>{
   if(!ready||saving||!video.videoWidth||video.readyState<2)return;
   const side=select.value,canvas=document.createElement("canvas");
   canvas.width=video.videoWidth;canvas.height=video.videoHeight;
   canvas.getContext("2d").drawImage(video,0,0);
   saving=true;save.disabled=true;
   try{
     const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/jpeg",0.94));
     if(!blob)throw Error("当前帧未能编码为 JPEG");
     const stamp=new Date().toISOString().replace(/[:.]/g,"-");
     const q=new URLSearchParams({task:taskId,camera:side,name:`${robotCameraLabels[side]}_${stamp}.jpg`});
     const resp=await fetch("/api/upload?"+q,{method:"POST",headers:{"X-Workstation":"local"},body:blob});
     const r=await resp.json();if(!resp.ok)throw Error(r.error);
     if(task===taskId){active=r.id;await refresh();render();if(panel.isConnected)newEvent(r.id);}
     toast("相机帧已入库");
   }catch(e){panel.querySelector(".error").textContent=e.message;}
   finally{saving=false;save.disabled=!ready;}
 };
 connect();
}
function closeRobotPreview(){stopRobotPreview?.();stopRobotPreview=null;}
$("#dialog").addEventListener("close",closeRobotPreview);
window.addEventListener("pagehide",closeRobotPreview);
function driveLogin(){
 dialog("底盘控制台",`<form class="form" id="hwLogin"><p class="hint">${E(cfg.device.user)}@${E(cfg.device.host)}:${cfg.device.ssh} · SSH</p>
 <label>SSH 密码<input type="password" name="password" required autocomplete="off" maxlength="256"></label>
 <p>点动前请确认通道无人，现场人员可操作独立急停。连接时只启动键控并核对低速参数。</p>
 <div id="hostTrust"></div><div class="foot">${hwSubmit("连接原厂键控")}</div>${resultLine}</form>`);
}
function liftView(){
 dialog("设置升降杆目标高度",`<form class="form" id="hwLift"><p class="hint">${E(cfg.device.host)}:${cfg.device.lift} · 原厂目标控制</p>
 <label>目标高度（原厂刻度 0–2000）<input type="number" name="high" min="0" max="2000" step="1" required placeholder="输入目标刻度"></label><p>速度参数固定为 10。当前高度无回读，请确认行程内无人、无障碍物。</p><div class="foot">${hwSubmit("核对目标")}</div>${resultLine}</form>`);
}
function disconnectDrive(){
 clearTimeout(idleTimer);const s=liveDrive;liveDrive=null;
 if(s)api("/api/drive",{...s,action:"disconnect"}).catch(()=>{});
}
function resetIdle(){
 clearTimeout(idleTimer);idleTimer=setTimeout(()=>{disconnectDrive();if($("#hwPad"))driveLogin()},60000);
}
$("#dialog").addEventListener("close",disconnectDrive);
window.addEventListener("pagehide",disconnectDrive);
document.addEventListener("submit",async ev=>{
 const f=ev.target;if(!["hwSettings","hwLogin","hwLift","hwConfirmLift"].includes(f.id))return;
 ev.preventDefault();const b=f.querySelector("[type=submit]");if(b.disabled)return;
 b.disabled=true;const result=f.querySelector("#hwResult");result.textContent="";f.querySelector(".error").textContent="";
 const values=Object.fromEntries(new FormData(f)), profile=cfg.device, t=task;
 try{
  if(f.id==="hwSettings"){
    for(const k of ["ssh","camera","lift"])values[k]=Number(values[k]);
    for(const side of Object.keys(robotCameraLabels)){const m=values["mode_"+side];values["stream_"+side]=m==="auto"?"auto":m==="off"?"":(values["stream_"+side]||"").trim();delete values["mode_"+side];if(m==="custom"&&!values["stream_"+side])throw Error(robotCameraLabels[side]+"选了手动填写，但地址是空的");}
    await api("/api/device-settings",values);cfg=await api("/api/config");hwTestStatus="";probe=null;render();
    result.textContent="连接配置已保存并生效。";return;
  }
  if(f.id==="hwLift"){
    const high=Number(values.high);
    dialog("确认升降目标",`<form class="form" id="hwConfirmLift"><input type="hidden" name="high" value="${high}"><p>向 ${E(profile.host)}:${profile.lift} 发送目标 <strong>${high}</strong>，速度参数 <strong>10</strong>。</p><p class="hint">这会移动真实升降杆。请先确认现场行程安全。</p><div class="foot">${hwButton("lift","undo","返回修改")}${hwSubmit("确认并发送目标")}</div>${resultLine}</form>`);return;
  }
  if(f.id==="hwConfirmLift"){
    b.hidden=true;result.textContent="正在等待原厂响应…";
    const r=await api("/api/lift",{profile,task:t,high:Number(values.high),confirm:true});
    result.textContent=`HTTP ${r.status} · 请求目标 ${r.high}。原厂响应：${r.reply||"（空）"}。实际高度请在现场核对。`;return;
  }
  result.textContent="正在连接 SSH 并核对原厂速度…";
  const r=await api("/api/drive",{profile,task:t,action:"login",password:values.password,trust:values.trust||""});
  if(!f.isConnected||!$("#dialog").open){if(r.session)await api("/api/drive",{profile,task:t,session:r.session,action:"disconnect"});return}
  if(r.fingerprint){
    $("#hostTrust").innerHTML=`<p class="mono" style="overflow-wrap:anywhere">${E(r.fingerprint)}</p><label><span><input name="trust" type="checkbox" required value="${E(r.fingerprint)}"> 已与现场工控机核对上述主机指纹</span></label>`;
    result.textContent="首次连接，请核对设备身份后再次连接。";return;
  }
  liveDrive={profile,task:t,session:r.session};resetIdle();
  dialog("底盘控制台",`<div class="form" id="hwPad"><p class="hint">${E(profile.host)} · 原厂低速键控已就绪</p><p>单次点动约 0.2 秒，随后由工控机发送停车键。请观察实际位移。</p>
  <div class="actions">${[["forward","arrow-up","前进"],["back","arrow-down","后退"],["left","rotate-ccw","左转"],["right","rotate-cw","右转"]].map(a=>hwButton(...a)).join("")}</div>
  <div class="foot">${hwButton("disconnect","unplug","断开连接")}${hwButton("stop","octagon-pause","停车",true)}</div>${resultLine}</div>`);
 }catch(e){result.textContent="";f.querySelector(".error").textContent=e.message}
 finally{if(f.isConnected&&f.id!=="hwConfirmLift")b.disabled=false}
});
document.addEventListener("click",async ev=>{
 const b=ev.target.closest("[data-hw]");if(!b)return;const a=b.dataset.hw;
 if(a==="settings")return settingsView();
 if(a==="preview")return robotPreview();
 if(a==="test"){
   const p=cfg.device;const out=$("#hwResult");b.disabled=true;if(out)out.textContent="正在检测已保存的三个端口…";
   try{const r=await api("/api/device-test",{profile:p});if(cfg.device!==p)return;
     const s=[["ssh","SSH"],["lift","升降"],["camera","相机"]].map(([k,l])=>`${l} ${p[k]} ${r[k]?"可达":"不可达"}`).join(" · ");
     hwTestStatus=s;if(out)out.textContent=s;render()
   }catch(e){msg(e)}finally{b.disabled=false}return;
 }
 if(a==="drive"||a==="lift"){
   if(S.task.scope!=="field"){dialog("切换现场巡检",`<div class="form"><p>当前是历史回放，不能控制真实设备。</p><div class="foot">${hwButton("field","radio","进入现场巡检")}</div></div>`);return}
   return a==="drive"?driveLogin():liftView();
 }
 if(a==="field"){closeDialog();$("#taskSelect").value="FIELD";$("#taskSelect").dispatchEvent(new Event("change",{bubbles:true}));return}
 if(a==="disconnect"){disconnectDrive();closeDialog();return}
 if(!liveDrive||!$("#hwPad"))return;const pad=$("#hwPad"),s=liveDrive;
 const buttons=[...pad.querySelectorAll("button[data-hw]:not([data-hw=disconnect])")];
 buttons.forEach(x=>x.disabled=true);
 try{await api("/api/drive",{...s,action:a});if(liveDrive===s){pad.querySelector("#hwResult").textContent="工控机已发送停车键；请现场确认是否停稳。";resetIdle()}}
 catch(e){if(liveDrive===s){disconnectDrive();driveLogin();msg(e)}}
 finally{buttons.forEach(x=>x.disabled=false)}
});
function motionControls(){
 return `<button class="btn" data-control="connect">${I("gamepad-2")}外接控制桥</button>`;
}
function driveButtons(ready=false){
 return [["forward","arrow-up","前进"],["back","arrow-down","后退"],["left","rotate-ccw","左转"],["right","rotate-cw","右转"]].map(([v,i,l])=>
 `<button class="btn" data-control="${v}" ${ready?"":"disabled"}>${I(i)}${l}</button>`).join("");
}
let grant="", grantTimer;
function disarm(){grant="";clearTimeout(grantTimer);const g=$("#drivePad");if(g){g.innerHTML=driveButtons();icons()}}
document.addEventListener("visibilitychange",()=>{if(document.hidden)disarm()});
window.addEventListener("blur",disarm);
$("#dialog").addEventListener("close",disarm);
document.addEventListener("click",async ev=>{
 const b=ev.target.closest("[data-control]");if(!b)return;
 const action=b.dataset.control,t=task;
 if(action==="connect"){
   disarm();dialog("底盘控制台",`<div class="form"><p class="hint">现场必须有人持独立急停。每次使能仅允许一次短点动，回执不代表实际位移。</p>
   <div class="actions"><button class="btn" data-control="status">${I("activity")}检查现场使能</button><button class="btn" data-control="arm" disabled>${I("key-round")}授权一次点动</button></div><div class="actions" id="drivePad">${driveButtons()}</div>
   <button class="btn primary" data-control="stop">${I("octagon-pause")}发送停车指令</button><p id="driveMsg" role="status">尚未检查设备</p><div class="error"></div></div>`);return;
 }
 const el=$("#driveMsg");if(!el)return;const token=grant;disarm();b.disabled=true;
 try{const r=await api("/api/robot",{task:t,action,token});if(!el.isConnected)return;
 if(action==="status"){el.textContent=r.ready?"控制桥就绪，现场使能有效":"控制桥可达，但现场未使能或底盘无订阅";$("[data-control=arm]").disabled=!r.ready||S.task.scope!=="field"}
 else if(action==="arm"){if(!r.token)throw Error("未取得点动授权");grant=r.token;$("#drivePad").innerHTML=driveButtons(true);icons();el.textContent="请选择一次点动方向，授权 6 秒内有效";grantTimer=setTimeout(()=>{disarm();el.textContent="授权已到期"},5500)}
 else{el.textContent=r.accepted?"控制桥已接收；请现场确认设备状态":"指令未确认"}
 }catch(e){el.textContent=e.message}finally{if(b.isConnected&&action!=="arm")b.disabled=false;if(action==="arm"&&el.isConnected)$("[data-control=arm]").disabled=true}
});

async function cameraSettings(v){
 const track=v.srcObject?.getVideoTracks()[0];if(!track)return;
 const devices=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="videoinput");
 if(!v.isConnected||!$("#dialog").open)return;
 const settings=track.getSettings(),controls=document.createElement("div");controls.className="tools";
 controls.innerHTML=`<label>相机 <select aria-label="采集相机">${devices.map((d,i)=>opt(d.deviceId,d.label||"摄像头 "+(i+1),settings.deviceId)).join("")}</select></label><span class="note">${E(settings.width)} × ${E(settings.height)}</span>`;
 v.parentElement.after(controls);
 controls.querySelector("select").onchange=async e=>{
   const deviceId=e.target.value;stopWebcam();controls.remove();$("[data-action=takePhoto]").disabled=true;
   try{const s=await navigator.mediaDevices.getUserMedia({video:{deviceId:{exact:deviceId}},audio:false});if(!v.isConnected||!$("#dialog").open){s.getTracks().forEach(x=>x.stop());return}stream=s;v.srcObject=s;await cameraSettings(v)}catch{msg(Error("未能切换摄像头，请关闭窗口后重新连接"))}
 };
 const caps=track.getCapabilities?.()||{};
 if(caps.zoom&&caps.zoom.max>caps.zoom.min){const l=document.createElement("label");l.textContent="镜头变焦 ";const input=document.createElement("input");input.type="range";input.min=caps.zoom.min;input.max=caps.zoom.max;input.step=caps.zoom.step||0.1;input.value=settings.zoom||input.min;l.append(input);controls.append(l);input.onchange=async()=>{try{await track.applyConstraints({advanced:[{zoom:Number(input.value)}]});input.value=track.getSettings().zoom}catch{msg(Error("镜头拒绝变焦设置"))}}}
}
