# 前端契约（改 UI 之前必读）

> 无框架、无构建、无 router、无状态库。5 个脚本 + 2 个 HTML，全部靠**全局变量**和**事件委托**通信。
> 行号对应 2026-11-28 快照。行号会漂移，函数名不会。

## 1. 加载顺序是硬契约

`工作台/static/index.html` 只有 9 行（整页单行 HTML）。`defer` 按**文档出现顺序**执行：

```
lucide.min.js → app.js → assistant.js → mpegts.js → camera.js → controls.js
```

这个顺序**不能重排**：

- `app.js` 顶层就调用了 `controls.js:3` 的 `hwButton` 和 `assistant.js` 的 `agentView`（在 `render()` 的 `pages` 映射里，运行期才求值，但 `render()` 首次调用发生在 `boot()`，那时全部已加载——**只要不把 controls/assistant 挪到 app 之后、又不改 boot，就安全**）。
- `mpegts.js` 必须早于 `camera.js`（后者直接 `mpegts.createPlayer`）。

`wall.html` 只加载 `lucide.min.js + wall.js`，**不复用 app.js**：大屏是第二套独立实现（`E/sc` 转义、状态名、任务栏、海报正则都各写一份）。

## 2. 三个全局约定

| 约定 | 位置 | 说明 |
|---|---|---|
| 单一状态快照 `S` | `app.js:15` | `S` 永远是 `/api/state` 的完整返回；所有渲染函数直接读 `S.xxx`，**没有细粒度状态** |
| 页面靠变量切换 | `app.js:15` `page`、`:76` `render()`、`:77` `nav()` | `pages` 的 key = `home/events/assets/devices/live/fleet/vision/report/anomaly/crew/demo/agent/wall`（13 项，移动端 `#nav` 是 `repeat(13)`；`live` 与 `vision` 页被 4s 轮询跳过——重渲染会把 `<video>` 冲掉；`fleet` 页在 4s 轮询里额外调 `loadFleet(true)`，自身有 3 秒节流）；当前页写进 `location.hash`（`nav()` 用 `replaceState`，不产生历史记录），刷新后回到原页；`?view=` 优先于 hash |
| 事件全部委托到 document | `app.js:120-124` | 7 个 document 级监听器（click×2、input、change、submit、visibilitychange 在 controls.js），新增按钮只需产出正确的 `data-*` |

- **实时画面页（`live`）**：`liveView()` 渲染两路 `<video id="live-left|right">`，`enterLive()` → `startLive(side)` 用 mpegts.js 拉 `GET /api/live?side=…`（带 `X-Workstation: local`，**不要求 field 任务**，与 `camera-stream` 共用 `server.py` 的 `proxy_flv()`）；离开本页（`nav()`）或点「重连」时 `stopLive()` 销毁 player；4s 轮询对 `live` 页**跳过 `render()`**，否则 innerHTML 会把 `<video>` 冲掉。

`?view=` / `?task=` / `?event=` 是唯一的外部入口（`app.js:12` `P`）：`wall` 走独立页面，其余靠 `?event=` 在投屏模式直接开详情（`app.js:102` `screenRender`）。

## 3. 字符串协议（最容易踩的坑）

所有交互靠 `data-*` 属性 + `if` 链分派。**拼错不会报错，只会静默无响应**。

| 属性 | 产出者 | 消费者 | 分支 |
|---|---|---|---|
| `data-action="x"` | `btn()` `iconBtn()` `app.js:7-8` | `app.js:126` → `action(ac,btn)` `:127` | 约 30 个字符串（`review` `infer` `capture` `export` `fold` `fullscreen` `runCrew` `crewEvent` `simulateAnomaly`…） |
| `data-form="kind"` | `form()` `app.js:79` | `app.js:124` → `POST /api/<kind>` | `task event intake upload review handoff telemetry` |
| `data-hw="x"` | `hwButton()` `controls.js:3` | `controls.js:105` | `settings test lift drive robot camera` |
| `data-control="x"` | `driveButtons()` `controls.js:132` | `controls.js:141` | `login disconnect forward back left right stop arm` |
| `data-page="x"` | 侧栏 | `app.js:120`/`nav` | `pages` 的 key |
| `data-tab="x"` | `renderDetail()` `app.js:88` | `app.js:120` | `evidence review handoff board model` |
| `data-task="id"` | 任务栏 | `app.js:122` | 切任务（写 `localStorage.lingmu.task`） |
| `data-action="fleetCrew"` `data-device` `data-talked` `data-ev` | `fleetOps()` 异常汇总表「研判」列、「最近异常」链接 | `action("fleetCrew")` | 未会诊 → `POST /api/fleet-crew` 后跳到「智能体会诊」逐条播放；已会诊 → 直接跳去看最近一次 |
| `data-action="handoffList"` `data-ev` | 同上「交接清单」 | `action("handoffList")` → `openEvent(id,"handoff")` | 岗位交接页签顶部的 `#handoffBrief` 由 `loadBrief()` 异步填入会诊结论、分析员意见、5 步可勾选清单与「交接人研判」；提交时 submit 委托把 `【研判】`/`【交接清单】` 两行拼到 `note` 前面（不改后端、不加字段） |
| `data-loc="1-2-3"` | `cageMap()` 首页「笼位索引」的笼位格 | 独立 click 委托（紧跟 `data-task` 那条） | 写入 `#overviewLoc` 并派发 `change`，再点一次取消筛选 |
| `data-crew="eventId"` | `crewView()` 会诊记录表的线索链接 | `action("crewEvent")` `app.js:133` | 切到另一条线索的会诊会话 |
| `id="crewPick"` | `crewView()` 顶部的 `<select>` | `change` 委托 `app.js:150` | **不是 `data-*`，靠 id 匹配**：选异常 → 清 `crewTalk` → `enterCrew()` |

**新增一个动作的最小闭环**：`action()` 里加分支 → 用 `btn("myact",...)` 产出按钮 → 服务端 `change()` 加同名 route（route 名去掉 `/api/` 前缀即可，见 `server.py:713`）。

## 4. 数据流：为什么"改完不刷新"

```
boot()  app.js:134
  ├─ cfg = GET /api/config           # 设备地址、模型名、是否有 LLM
  ├─ refresh() → S                   # GET /api/state?task=；失败则回退 TRAIN
  └─ render() 或 screenRender()

所有写操作后：await refresh() → render()   # 没有虚拟 DOM，整块 innerHTML 重绘
setInterval  app.js:136               # 每 4s 拉一次 state，document.hidden 时跳过
                                       # 用 JSON.stringify 比对整包，变了才重绘
```

已知缺陷：`refresh()` 在"请求序号过期"时 `return false`（`app.js:32` 的 `serial` 防竞态），**部分调用点忽略返回值**，于是会出现"点了没反应但后端已生效"。改这里要连带处理 5 个调用点。

## 5. 4 处绕过 `api()` 的裸 `fetch`

`api()`（`app.js:28`）只处理 JSON。以下必须手写 fetch：

| 位置 | 原因 |
|---|---|
| `app.js:101` `takePhoto()` | 上传 canvas 的 `toBlob` 二进制（`/api/upload`，`Content-Type: image/jpeg`） |
| `app.js:128` 表单 `upload` | 同上，`File` 直传（`application/octet-stream`） |
| `controls.js:40` 机器人抓帧 | 从 `<video>` 抓帧上传，带 `camera=left\|right` |
| `wall.js:22` `json()` | 大屏独立实现，**且不处理错误**（`throw Error()` 无文案） |

四处都必须带 `X-Workstation: local`，否则 403。

## 6. 详情弹窗与乐观锁

`dialog()`（`:33`）用原生 `<dialog>.showModal()`，`#dialog-body` 是整个弹窗的内容容器——**没有组件边界**，所以 `$("#dialog textarea")` 这类全局选择器能工作，也很脆弱（同屏出现两个 textarea 就选错）。

复核流程（`renderDetail()` `:88` → 表单 `data-form="review"`）：

```
detail = GET /api/event?id=...        # 拿到 history
revision = detail.history.at(-1).id   # 提交时回传
服务端比对 max(history.id)             # 不等 → 400 "记录已更新，请重新打开详情后复核"
```

`history` 为空时 `at(-1).id` 会抛 `TypeError`——种子事件都有 history，但**新建后未写日志的事件没有**，这是潜在崩溃点。

## 7. 摄像头预览

`camera.js:4` `playRobotCamera(video, side, taskId, onState)`：`mpegts.createPlayer({type:"flv",isLive:true,url:"/api/camera-stream?side=&task="})`，headers 带 `X-Workstation: local`。看门狗 250ms 检查：3000ms 无 `playing` 或 12000ms 无首帧就报错。`stopRobotPreview` 闭包由 `controls.js:49` 管理，弹窗关闭/页面隐藏都会停流（服务端并发上限 4，**不停流会导致 503**）。

## 8. 本地存储键

`lingmu.task`（当前任务）、`lingmu.actor`（操作人）、`lingmu.fold`（侧栏折叠）、`lingmu.screen.<taskId>`（投屏选中事件）。

## 9. 改 UI 的检查清单

1. 新按钮 → `btn("act")`，别手写 `<button>`（否则样式和 `data-action` 都得自己保证）
2. 新页面 → `pages` 加 key（`app.js:10`）+ `render()` 的映射表（`:76`）+ 侧栏项
3. 新表单 → `form("kind", ...)` + `app.js:124` 的提交分支（`intake/telemetry` 要 `JSON.parse(packet)`）
4. 新静态文件 → 必须加进 `server.py:765` 白名单，否则 404
5. 动了 `index.html` → 复核脚本顺序（§1）
6. 改完必须手测：`?screen` 投屏模式（`project=true` 时大部分写操作被 `action()` 直接拦掉，见 `:104`）

## 10. 死代码 / 重复实现（改之前先确认没人用）

- `dashboard.css` 已于 2026-11-29 前端美化时清理，只剩头图（`hero-*`）与 `live-pill`；视觉令牌统一在 `theme.css`（松绿 / 蛋黄 / 鸡冠红 + 冷灰，旧变量名保留）。改前备份在 `备份-前端美化前-20261129/`
- `/api/board`（后端完整大屏 JSON）**前端从未调用**，`wall.js` 自己拼视图
- `app.js:23` 的 `poster()` 正则与 `wall.js:19` 各写一份
- `hwTestStatus`（`controls.js:2`）与 `probe` 结果双轨存储

## 10. 键盘快捷键（演示用）

`app.js` 在 document 上挂了一个 keydown 监听，唯一目的是演示时一键制造异常：

| 按键 | 行为 | 守卫 |
|---|---|---|
| `2`（含小键盘 2） | 弹右上角高温报警卡 + `POST /api/anomaly`（`hen_temp=36.8 ℃`，阈值 26 ℃，位置与建议文案照抄 TinyRagProject）建档，卡片带「查看治理方案」「确认已处置」 | 输入框/select/contenteditable 内不触发；`#dialog` 打开时不触发；`e.repeat`、ctrl/meta/alt、输入法组合中不触发；8 秒内重复按只重绘不新建档 |
| `Escape` | 关掉报警卡 | 只在卡片可见时生效 |

改阈值或改读数：`planner.py` 的 `RULES['hen_temp']`（后端判定）与 `app.js` 的 `ENV_ALARM`（卡片显示）必须一起改；三条处置建议在 `ENV_ALARM_RECOMMENDATION`。

注意：这是**纯前端快捷键**，没有对应后端路由；板上真告警仍走 MQTT 或 `POST /api/anomaly`。

## 11. 视觉令牌与首页版式（2026-12-01 UI 升级阶段 1–2）

- **不要再写裸 px 字号**。全站只用 `theme.css` 的六档：`--fs-xs/sm/base/lg/xl/display`（12 / 13 / 14 / 16 / 22 / 32）。同理圆角用 `--r-sm/r/r-lg/r-xl/r-pill`，卡片间距 `--gap`、卡片内边距 `--pad`、控件高度 `--ctl-h`，投影 `--elev-1…4`，焦点环 `--focus`（深色画面上 `--focus-on-dark`）。
- **主区最大宽度** `--content-max: 1440px`：`header` 和 `main` 用同一条 `padding` 算式居中对齐，改其中一个必须同步另一个；投屏模式（`.readmode`）单独恢复为 `--page-padding`。
- **首页结构**（`overview()`）：`hero()` → `drawMetrics()` → `.operations-grid`（三个直接子项 `.view-panel` / `.queue-panel` / `.cage-panel`，靠 `grid-template-areas` 定位）→ `logTable()`。头图不再内嵌读数，`.hero-metrics` 已删除。
- 首页网格三档：>1180px 画面在左、队列与笼位在右且两栏拉齐（画面框 `flex:1` 长高，上限 `min(54vh,540px)`）；≤1180px 画面通栏、队列与笼位并排；≤760px 单列。
- ≤560px 时 `#nav` 从 `repeat(13)` 网格改为横向滑动。
- 改动前备份：`备份-UI升级阶段1前-20261201-static/`、`备份-UI升级阶段2前-20261201-static/`。

### 阶段 3 补充（信息层级，2026-12-01）

- **侧栏分四组**：`drawHeading()` 里的 `groups` 数组决定分组与顺序（巡检 / 设备 / 研判 / 展示），不再按 `pages` 的插入顺序渲染。新增页面除了 `pages` 和 `render()` 映射，还要把 key 填进某一组；漏填会自动落到最后一组。分组标题是 `.navgroup`（折叠时变细线，≤760px 隐藏）。
- **侧栏不再列任务**：`#tasknav` 被设为 `hidden`，切任务只走内容区顶部的 `#taskSelect`。`data-task` 的点击委托还在，但目前没有元素产出它。
- **`empty(msg, ico, next)`** 第三个参数是“下一步”按钮的 HTML（用 `btn()` 产出），空状态尽量给出口。
- **`more(html, label)`** 产出 `<details class="more">`，用来收纳接口路径、文件位置等技术细节；正文 `<p class="note">` 只写一句用户能懂的话。展开状态记在 `moreOpen` 里，整页重绘后保持。
- **页内副标题条**（`.bar.taskbar`）不再重复页名，只留一句说明和右侧状态；页名只在顶栏 H1。
- 改动前备份：`备份-UI升级阶段3前-20261201-static/`。

### 阶段 4 补充（指挥大屏，2026-12-01）

- **大屏现在加载 `theme.css` + `wall.css`**（脚本仍是 `mpegts.js → camera.js → wall.js`，不加载 lucide）。`wall.css` 的 `:root` 是工作台令牌之上的一层深色语义色：`--pine`（正常/主线条）、`--accent`（蛋黄亮色：取景框、编号、时钟）、`--red`、`--blue`；旧名 `--cyan/--teal/--indigo` 保留为别名。
- **大屏字号六档** `--w-xs/sm/base/lg/xl/display`：用 `clamp(min, min(vw, vh), max)` 同时跟屏宽、屏高缩放，1920×1080 约为 13 / 14 / 15 / 17 / 26 / 32。大屏里不要写裸 px 字号。
- **`wall.js` 的画布和 SVG 颜色**不再写死：顶部的 `C` 对象用 `cssVar()` 从 `wall.css` 读 `--pine/--yolk/--red/--blue`，改色只改 CSS。
- **顶栏只留** 状态胶囊、标题与四步进度、任务下拉、时钟。`#back`、`#devices`、`#voiceToggle`、`#full` 挪到底栏左侧（id 不变，`wall.js` 仍按 id 绑定）。
- `empty(text, hint)` 多了第二个参数（一句“在等什么”的说明）。
- 三档版式：≥1181px 三栏一屏；高度 ≤900px 时启用紧凑间距并调整面板高度配比；≤1180px 单列滚动并改用固定字号。
- 命中标签（`.vision-overlay`）移到画面上沿，不再挡住视频控制条。
- 改动前备份：`备份-UI升级阶段4前-20261201-static/`。

### 换风格：「清朗现代」（2026-12-01）

用户从三个方向里选定的视觉风格，替换了原来的松绿仪器风。只动外观，交互协议不变。

- **`theme.css` 的色值整体换过**：主色是亮绿 `--main-700: #0b7a4b`（按钮、当前导航、头图底色），浅绿 `--main-50` 做选中底；侧栏 `--sidebar` 变白；圆角放大到 `--r-sm/r/r-lg/r-xl` = 8 / 12 / 14 / 18；`--fs-lg/xl/display` = 17 / 26 / 36；控件高 `--ctl-h` 40px；`--elev-1/2` 是柔和的大范围投影。
- **`app.css` 末尾的「清朗现代」段**覆盖组件的形：卡片不描边靠投影、按钮和标签是胶囊、读数条拆成四张独立卡（图标在左）、页签是胶囊、表头是一条浅色圆角带、画面框去掉四角取景标记、提示块不再用左侧色条。改组件外观先看这一段，它在文件靠后的位置，会盖掉前面的同名规则。
- **头图**（`hero()` + `dashboard.css`）：一整块主色，标题直接写“还有 N 条线索等你核查”，右侧 `.hero-cta` 按钮用 `data-page="events"` 跳到事件台账（全部结案时不显示；尚未建档时变成“新建事件”）。不再使用 `inspection.jpg` 和 `.hero-image/.hero-overlay/.hero-osd`。
- **大屏不跟着变**：`wall.css` 的 `:root` 把它用到的 `--main-600/900/1000` 和四档圆角钉成了原值。以后想让大屏跟随工作台配色，删掉那几行即可。
- 改动前备份：`备份-UI换风格A前-20261201-static/`。风格效果图：<https://claude.ai/artifact/1jEadKJwJojzEyu1kihbD2>（仅本人可见）。

### 更正：大屏配色已恢复为最初的深蓝科技风（2026-12-01，用户要求）

上面「阶段 4 补充」和「换风格」两节里关于大屏配色的说法**作废**，以本节为准：

- **大屏配色保持最初的深蓝科技风，不要改。** `wall.css` 是从阶段 4 之前的原文件恢复的，`:root` 里是原来的 `--cyan/--teal/--amber/--red/--indigo` 等色值。
- **`wall.html` 不再加载 `theme.css`**，大屏样式完全独立，工作台怎么换风格都不影响它。
- 相对最初版本只保留了“形”上的改动：字号用 `--w-*` 六档并随屏宽屏高缩放；`#back/#devices/#voiceToggle/#full` 在底栏；空面板有占位；矮屏（≤900px 高）有紧凑间距；命中标签在画面上沿；告警笼位只闪光晕不缩放。
- `wall.js` 顶部的 `C` 对象读 `--teal/--cyan/--amber/--red/--axis/--grid`。
- 深绿版大屏的三个文件留在 `备份-大屏深绿版-20261201/`；阶段 4 之前的最初版本在 `备份-UI升级阶段4前-20261201-static/`。


### 视觉检测页的「绝产判定」模式（2026-12-01）

- 页签 `data-action="visionMode" data-mode="detect|cull"` 切换，当前模式存 `localStorage["lingmu.visionmode"]`。两种模式共用摄像头、选图、画布；`visionDetect()` 按模式分别打 `/api/vision-detect` 或 `/api/cull-detect`。
- 绝产模式的结论区是 `#cullOut`（`cullOut()` 产出），画框在 `paintCull()`；右侧面板 `cullPanel()` 里的 `#cullCombA` / `#cullBeakL` / `#cullRule` 靠 id 走 `change` 委托，值存 `localStorage["lingmu.cull"]`，改完会自动重判当前图片。
- 「连续判定」（`data-action="cullLive"` → `cullLoop()`）：约每 0.15 秒截一帧送判，按最近 10 帧投票，满 4 帧且过半才下结论，连续 10 帧没检出就清空（与原脚本的滑窗一致）。循环只更新 `#cullOut` 和画布，不调 `render()`；离开本页或点「关闭」时 `stopVision()` 会把 `cullLive` 置回 false。
- 没开摄像头时 `<video>` 会被隐藏（`paintVision()` 里设 `hidden`），避免页面上顶着一块黑框。


### 视觉检测页：通用检测关闭 + 视频实时检测（2026-12-01，用户要求）

上一节「绝产判定模式」里关于页签、「截帧判定」「连续判定」按钮的描述**作废**，以本节为准：

- **通用检测的页面入口已关闭**：`app.js` 的 `VISION_GENERIC=false`。页签、「模型与上传」面板、数据演示页的「模型上传演示」都不再渲染，`visionMode` 恒为 `"cull"`。改回 `true` 即全部恢复。后端 `/api/vision-detect`、`/api/vision-model` 和事件详情里的「模型研判」（`/api/infer`，用的仍是 `best.onnx`）没有动。
- **视频就是实时检测**：`visionLiveOn()` 为真（摄像头流 `visionStream` 或本地视频 `visionFileUrl`）时，`cullLoop()` 一帧接一帧送 `/api/cull-detect`，检测框画在叠在 `<video>` 正上方的 `#visionOverlay` 上（两者同一个 `.vlive` 容器、同样的 `object-fit:contain`，所以对得齐）。开摄像头或选视频会自动调 `visionGoLive()` 开始，不需要再点别的按钮。
- 按钮只剩：开启摄像头（实时检测）/ 停止检测、选择视频（`#visionVideoFile`）、选择图片（`#visionImage`，选完直接判定）。`visionGrab`、`cullLive` 两个 action 还在 `action()` 里但页面不再产出。
- 循环连续 3 次请求失败才报错停下；`stopVision()` 负责停循环、关摄像头、释放本地视频的 object URL，离开本页时由 `nav()` 调用。
- 实测本机约 13 帧/秒（960px 宽的帧，单次推理约 30 ms）。


### 接口文档页 `/apidocs`（2026-12-01，用户要求）

- **独立页面**，不在 `app.js` 的单页里：`apidocs.html` 只加载 `theme.css`、`apidocs.css`、`lucide.min.js`、`apidocs.js`，不加载 `app.css`，也不参与 4 秒轮询。
- 入口：`app.js` 里 `pages.api`（侧栏「展示」组）。和 `wall` 一样在 `nav()` 里直接 `location.href="/apidocs?task=…"` 跳走，`?view=` / `#hash` 恢复页面时也把它排除在外。
- `apidocs.js` 不写死任何接口：启动时读 `/api/openapi.json`，再读 `/api/state`、`/api/event`、`/api/config` 取当前任务下真实存在的线索号、素材号、`revision`、设备配置，给「试一试」当默认值（`seed()`）。左下角的任务下拉切换后示例值跟着换。
- 接口行默认折叠，点开才渲染正文（`opBody()`）；点「试一试」才渲染表单（`tryForm()`）。搜索和 GET/POST 筛选只切 `hidden`，不重画，所以已填的参数不会丢。地址栏 `#op-post-api-review` 这类锚点会自动展开对应接口。
- 配色沿用「清朗现代」：GET 徽标用笼牌蓝 `--tag-blue`，POST 用松绿 `--main-700`，红色只给「实体设备」标记。
- 哪些接口不给在线调用，由清单里的标记决定（见 `docs/API.md` §6），页面只认 `x-danger / x-stream / x-binary / x-config / x-page`。
