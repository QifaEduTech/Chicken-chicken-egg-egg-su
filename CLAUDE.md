# CLAUDE.md

这个仓库的智能体说明书以 [`AGENTS.md`](AGENTS.md) 为唯一入口，配套三份契约文档：

| 文档 | 内容 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 宏观认知、12 条硬约束、改动配方 R1–R8、风险地图、待办 |
| [`docs/API.md`](docs/API.md) | 每个 HTTP 接口的参数与副作用、MQTT 报文契约、静态白名单 |
| [`docs/schema.sql`](docs/schema.sql) | 真实库导出的 9 表 + 3 索引 DDL（带列注释） |
| [`docs/FRONTEND.md`](docs/FRONTEND.md) | 脚本加载顺序、字符串协议表、裸 fetch 清单、轮询与弹窗流程 |
| [`工程认知手册.md`](工程认知手册.md) | 人读完整版：链路追踪、逐段注释、术语表 |

动代码之前，至少读完 `AGENTS.md` 的 §2「硬约束」和 §7「改动配方」。

## 速记

- **不是 Web 框架工程**：`http.server` 手写路由 + 裸 `sqlite3` + 零构建前端，2477 行 Python 就是全部后端。
- **唯一聚合根是 `event`**：素材、报文、AI 框、复核、交接都挂在它下面。
- **`history` 只追加**：`max(id)` 同时是复核的乐观锁版本号。
- **没有 schema 迁移机制**：给已有表加列必须自己写幂等 `ALTER`，否则老库静默崩。
- **它驱动物理设备**：`/api/lift`、`/api/drive`、`/api/robot` 属高危，改动前先现场确认。

## 改完必须验证

```bat
cd 工作台
..\python\python.exe -B -m unittest test_workstation test_mqtt test_vision
:: 12 项，约 9.4 秒，全绿才算没破坏契约
```

本项目不是 git 仓库：改动前自己备份（`copy 工作台\server.py 工作台\server.py.bak`）。