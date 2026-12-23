# 智能客服与经营自动化工作流 — 项目进度跟踪

> **当前阶段**：`M1 - 架构与方案设计（待确认方案后启动 Phase 1）`  
> **最后更新**：2026-12-23

---

## 一、里程碑总览

| 阶段 | 目标 | 状态 | 备注 |
|---|---|---|---|
| M0 立项与基线核对 | 核对生产环境基线、初始化项目文档与业务定位 | 已完成 | `PROJECT.md` / `PROGRESS.md` 已建立 |
| M1 架构与方案设计 | 完成系统架构、PG/Milvus/Redis 模型、防幻觉链路与 5 阶段规划 | 进行中 | 方案已写入 `PROJECT.md`，待用户确认细节 |
| Phase 1 工程骨架与基建连通 | 仓库骨架、配置管理、PG/Redis/Milvus/bge-m3/LLM/Langfuse 连通层 | 待开始 | — |
| Phase 2 沙箱数据与 Milvus RAG | PG 建表、6 家店铺仿真数据、知识库切片与 Milvus 向量入库 | 待开始 | — |
| Phase 3 智能客服核心与评测 | 平台适配器、意图识别、证据门控防幻觉、转人工闭环、离线评测 | 待开始 | — |
| Phase 4 经营 Agent 与演示台 | 选品/定价/库存标准 Tool、Agent 对话总控、轻量 Web 演示台 | 待开始 | — |
| Phase 5 工作流模板与上线 | 爆品/日报接口、n8n/Dify 模板、systemd 与生产机验收 | 待开始 | — |

---

## 二、当前任务清单

### 进行中（Doing）
- [ ] 审阅并确认 `PROJECT.md` 中的整体架构、端口（`:8100`）、库名（`ecom_copilot`）与 5 阶段计划

### 待办（Todo）
- [ ] 完成首次 `git commit` 并推送到 GitHub (`origin/main`)
- [ ] **Phase 1**：初始化 Python 项目骨架（`pyproject.toml`、`.env.example`、`app/`）与依赖连通层（PG / Redis / Milvus / bge-m3 / LLM / Langfuse + `/health/deps`）
- [ ] **Phase 2**：设计并执行 PG 建表脚本 + 6 家服饰/小百货店铺种子数据脚本
- [ ] **Phase 2**：实现 Milvus `ecom_kb_chunks` & `ecom_qa_memory` Collection 管理、知识切片入库及统一 PG+Milvus 双写入库接口
- [ ] **Phase 3**：实现快手/抖店统一适配器（含沙箱 Webhook）+ 意图识别 + 严格拒答防幻觉引擎 + 转人工工单 + 离线评测回放
- [ ] **Phase 4**：实现经营 Agent 对话总控（含 Milvus 语义选品 + 定价/库存/查单 Tool）+ 轻量 Web 演示台
- [ ] **Phase 5**：实现经营日报/爆品分析/痛点聚类/拒答回流与数据入库工作流模板（n8n/Dify）+ systemd/备份脚本与上线验收

### 已完成（Done）
- [x] `2026-12-23` 核对生产机（`swhite-zzh` / `192.168.31.174`）状态参数与避坑红线
- [x] `2026-12-23` 创建项目说明文档 `PROJECT.md` 与进度跟踪文档 `PROGRESS.md`
- [x] `2026-12-23` 明确项目落地形态（沙箱模拟 + 真实生产机基建）、三大模块范围与云端 OpenAI 兼容 LLM 方案
- [x] `2026-12-23` 形成完整 5 阶段技术方案并写入 `PROJECT.md`
- [x] `2026-12-23` 初始化本地 Git 仓库（`main` 分支）并创建 `.gitignore`、`.gitattributes`（强制 LF）、`README.md`
- [x] `2026-12-23` 绑定 GitHub 远端 `origin` → `https://github.com/sunamamx/project-river.git`
- [x] `2026-12-23` 编写本地提交 + 单次 SSH 生产部署脚本 `scripts/deploy.ps1`

---

## 三、生产机手工部署待办清单（上线前核对）

> 随开发推进动态增补，上线时逐项勾选。

- [ ] 创建宿主机 PostgreSQL 独立库 `ecom_copilot` 与独立角色 `ecom_app`
- [ ] 在 `/etc/postgresql/16/main/pg_hba.conf` 追加 `host ecom_copilot ecom_app 192.168.31.0/24 scram-sha-256` 并 reload（开发机直连/生产访问所需）
- [ ] 在 Langfuse (`http://192.168.31.174:3000`) 新建 Project `ecom-copilot` 并获取 Public/Secret Key 填入 `.env`
- [ ] 创建 `/opt/project-b`（或最终定名目录）与独立 venv
- [ ] UFW 放行主服务端口：`sudo ufw allow from 192.168.31.0/24 to any port 8100 proto tcp`
- [ ] 配置 `ecom-copilot.service` 与独立的 PG 每日备份 systemd timer
- [ ] （可选）在 Cloudflare Zero Trust 控制台为 `dkh` Tunnel 添加子域路由指向 `http://192.168.31.174:8100`

---

## 四、进度日志

### 2026-12-23
- 完成生产机状态基线核对（Ubuntu 24.04、RX 6950 XT ROCm、22G 内存偏紧、UFW 激活、端口占用与可复用组件清单）。
- 在 `e:\AI\project-b` 初始化 [PROJECT.md](./PROJECT.md) 和 [PROGRESS.md](./PROGRESS.md)。
- 与用户对齐项目形态：沙箱模拟快手/抖店与 6 家店铺数据 + 真实接入生产机 PG/Redis/Milvus/bge-m3/n8n/Langfuse + 云端 OpenAI 兼容 LLM；完成 5 阶段架构方案并更新文档。
- 深化 Milvus 全链路设计：新增 `ecom_qa_memory`（历史优质人工回复）、Agent 语义选品、工作流统一驱动数据入库（PG+Milvus 双写一致）、拒答回流飞轮、经营日报痛点聚类及 Dify 统一复用 Milvus。
