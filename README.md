# 灵眸智检 · 随鸡应变（蛋鸡智慧巡诊与辅助处置系统）

本仓库存放《灵眸智检，随鸡应变》项目**纯源代码**（工作台后端、深蓝科技指挥舱大屏前端、MQTT 接入、视觉推理与多智能体协同模块）。

> **完整一键部署包（含内置 Python 运行时、示例影像、视觉模型权重）请前往右侧 [Releases](../../releases) 资源中下载。**

## 目录说明
- `run_platform.py`：工作台与内置 MQTT Broker 启动器
- `check_install.py`：系统自检测试入口（工作台 / MQTT / 视觉模块）
- `工作台/`：核心服务端代码（`server.py`、`vision.py`、`agent.py`、`crew.py`、`planner.py`、`mqtt_*.py` 等）及前端静态资源 `工作台/static/`
- `摄像头测试/`：本地摄像头检测脚本
- `docs/`：接口文档、前端文档与数据库表结构

## 快速运行（从源码）
```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.lock.txt
python run_platform.py --open
```
启动后访问：
- 管理工作台：`http://127.0.0.1:8770/`
- 指挥大屏：`http://127.0.0.1:8770/screen`
