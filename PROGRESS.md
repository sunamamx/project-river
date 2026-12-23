# 智能客服与经营自动化工作流 — 项目进度跟踪

> **当前阶段**：`Phase 1–5 开发与本地/联调验收已全部完成 → 待执行生产机上线初始化`  
> **最后更新**：2026-12-23

---

## 一、里程碑总览

| 阶段 | 目标 | 状态 | 备注 |
|---|---|---|---|
| M0 立项与基线核对 | 核对生产环境基线、初始化项目文档与业务定位 | 已完成 | `PROJECT.md` / `PROGRESS.md` 已建立 |
| M1 架构与方案设计 | 完成详细技术设计（PG/Milvus/Redis 模型、4 层防幻觉门控、API/Tool/工作流契约） | 已完成 | 详见 `docs/DESIGN.md`，待用户审阅确认 |
| Phase 1 工程骨架与基建连通 | 仓库骨架、配置管理、PG/Redis/Milvus/bge-m3/LLM/Langfuse 连通层 | 已完成 | `/health` 与 `/health/deps` 已实现，实网 4 大件连通验收通过 |
| Phase 2 沙箱数据与 Milvus RAG | PG 建表、6 家店铺仿真数据、知识库切片与 Milvus 向量入库 | 已完成 | 8 张 PG 表、Milvus 双 Collection、双写同步/检索 API 与 6 店实网入库全通 |
| Phase 3 智能客服核心与评测 | 平台适配器、意图识别、证据门控防幻觉、转人工闭环、离线评测 | 已完成 | 快手/抖店适配器、4 层防幻觉引擎、Webhook/CS/工单 API、52 用例评测与审查修复全通 |
| Phase 4 经营 Agent 与演示台 | 选品/定价/库存标准 Tool、Agent 对话总控、轻量 Web 演示台 | 已完成 | 6 个只读运营 Tool、4 步 Tool Calling 总控（含降级直连）、`/api/v1/metrics/overview` 与轻量 Web Demo UI（46 项测试全通） |
| Phase 5 工作流模板与上线 | 爆品/日报接口、n8n/Dify 模板、systemd 与生产机验收 | 已完成（待生产上线） | `/api/v1/ops/*`（含单遍余弦痛点聚类与 QA 回流飞轮）、4 个 n8n 模板、Dify OpenAPI、systemd 与独立 PG 备份脚本完成，50 项测试 + ruff 全通过 |

---

## 二、当前任务清单

### 进行中（Doing）
- （Phase 1–5 代码与模板开发已全部完成，待在生产机执行最终初始化与上线部署）

### 待办（Todo）
- [ ] 在生产机完成下方「生产机手工部署待办清单」并运行 `.\scripts\deploy.ps1 -m "..." -InstallDeps` 上线验收

### 已完成（Done）
- [x] `2026-12-23` 核对生产机（`swhite-zzh` / `192.168.31.174`）状态参数与避坑红线
- [x] `2026-12-23` 创建项目说明文档 `PROJECT.md` 与进度跟踪文档 `PROGRESS.md`
- [x] `2026-12-23` 明确项目落地形态（沙箱模拟 + 真实生产机基建）、三大模块范围与云端 OpenAI 兼容 LLM 方案
- [x] `2026-12-23` 形成完整 5 阶段技术方案并写入 `PROJECT.md`
- [x] `2026-12-23` 初始化本地 Git 仓库（`main` 分支）并创建 `.gitignore`、`.gitattributes`（强制 LF）、`README.md`
- [x] `2026-12-23` 绑定 GitHub 远端 `origin` → `https://github.com/sunamamx/project-river.git`
- [x] `2026-12-23` 编写本地提交 + 单次 SSH 生产部署脚本 `scripts/deploy.ps1`
- [x] `2026-12-23` 完成首次 GitHub 推送及生产机 `/opt/project-b` 首次克隆验收
- [x] `2026-12-23` 编写详细技术设计方案 `docs/DESIGN.md`（v1.0）并完成首轮客观评审修订（升级至 `v1.1`：修复 GLOBAL 外键与 Gate 1 误杀、压减为单次 LLM 调用、双库分设阈值、Milvus 版本化零真空更新、明确单遍余弦聚类与测试分层）
- [x] `2026-12-23` **Phase 1 完成**：搭建 `pyproject.toml`、`.env.example`、`app/` 骨架与 PG/Redis/Milvus/bge-m3/LLM/Langfuse 六大客户端、`AppContainer` 生命周期管理、`/health` & `/health/deps` 接口，完成实网 4 大件连通验收
- [x] `2026-12-23` **Phase 2 完成**：实现 8 张 PG ORM 模型与初始化脚本、Milvus 双 Collection 管理与 QA 去重、差异化切片器（尺码表不截断 / FAQ 按条 / 规则滑窗）、Redis 锁 + 版本化零真空双写同步、`/api/v1/ingest/*` 与 `/api/v1/kb/*` 接口、6 家店铺实网种子入库（6 店 / 15 商品 / 8 订单 / 6 知识库文档全量 synced，0 失败）
- [x] `2026-12-23` **Phase 3 完成及审查修复**：完成快手/抖店适配器、4 层防幻觉客服引擎、Webhook/CS/工单 6 个 REST 接口、52 用例评测脚本，并修复审查发现的 5 项缺陷（订单查询 IDOR 隔离、非订单咨询免受历史纠纷误杀、工单重复结单 409 + Redis 会话缓存失效、评测脚本默认清理并清理存量 `eval_*` 残留、订单号提示与 Redis 幂等键异常回滚）
- [x] `2026-12-23` **Phase 4 完成及审查修复**：实现实时指标聚合服务（`GET /api/v1/metrics/overview`）、6 个只读经营分析/测算工具、OpenAI Tool Calling 经营总控 Agent（`POST /api/v1/agent/chat`）及轻量 Web Demo UI（`GET /`），并修复审查发现的 Milvus `metadata_json` 解析、工具参数过滤、降级示例提示与前端 DOM 折叠问题
- [x] `2026-12-23` **Phase 5 完成**：实现经营自动化接口（`POST /api/v1/ops/daily-digest` 含单遍余弦痛点聚类、`POST /api/v1/ops/promote-qa` 拒答回流飞轮、`GET /api/v1/ops/alerts`）、4 个 n8n 工作流模板 + Dify OpenAPI 规范（`workflows/`）、生产 systemd 单元与独立 PG 备份 timer（`deploy/`），50 项测试 + ruff 全通过

---

## 三、生产机手工部署待办清单（上线前核对）

> 随开发推进动态增补，上线时逐项勾选。

- [x] 创建宿主机 PostgreSQL 独立库 `ecom_copilot` 与独立角色 `ecom_app`
- [x] 在 `/etc/postgresql/16/main/pg_hba.conf` 追加 `host ecom_copilot ecom_app 192.168.31.0/24 scram-sha-256` 并 reload（开发机直连/生产访问所需）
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
- 完成 **Phase 1（工程骨架与基建连通）**：创建 `pyproject.toml`、`.env.example`、六大基础设施客户端（PG/Redis/Milvus/bge-m3/LLM/Langfuse）、`/health` & `/health/deps` 接口，本地离线单测与生产机 4 大件实网连通测试全通过。
- 完成 **Phase 2（沙箱数据与 Milvus RAG）**：实现 8 张 PG ORM 模型、Milvus `ecom_kb_chunks`/`ecom_qa_memory` Schema 与 HNSW 索引、差异化切片与零真空双写同步、统一入库与知识检索 API，完成 6 家店铺实网初始化与双写验收（24 项离线单测 + 实网联调 + ruff 全通过）。
- 完成 **Phase 3（智能客服核心、平台适配器与离线评测）及审查修复**：完成 5 项审查问题修复并清理生产库残留的 96 条 `eval_*` 测试会话。
- 完成 **Phase 4 审查修复与 Phase 5（经营自动化接口、n8n/Dify 工作流模板与生产部署资产）**：修复 `search_products_hybrid` 解析 Milvus `metadata_json` 缺陷等 4 项问题；实现 `/api/v1/ops/daily-digest`（纯 Python 单遍余弦聚类 `>= 0.80` + `daily_metrics` 幂等落库 + Markdown 日报）、`/api/v1/ops/promote-qa`（人工回复去重回流 `ecom_qa_memory`）、`/api/v1/ops/alerts`；产出 4 个 n8n JSON 模板、Dify OpenAPI YAML 及 `deploy/` systemd 与独立 PG 备份脚本（50 项测试 + ruff 全通过）。
