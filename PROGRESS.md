# 智能客服与经营自动化工作流 — 项目进度跟踪

> **当前阶段**：`Phase 1–7 全部完成（n8n 飞书自建应用双通道实战 + 公网安全防护与演示收尾代码就绪）`  
> **最后更新**：2026-12-24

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
| Phase 5 工作流模板与上线 | 爆品/日报接口、n8n/Dify 模板、systemd 与生产机验收 | 已完成 | `/api/v1/ops/*`、4 个 n8n 模板、Dify OpenAPI、systemd 与独立 PG 备份脚本已部署上线，生产机 `:8100` 实网验收通过（常驻内存 ~128 MiB） |
| Phase 5.5 企业 RAG 与文件上传 | MiniMax + Langfuse 接入、PDF/DOCX/MD 解析上传接口、20 篇企业级知识库入库 | 已完成 | 6 大依赖全绿；支持 PDF `page_no` / DOCX / MD 上传；20 篇企业文档（55,726 字 / 227 chunks）双域隔离上线（`33245fd`） |
| Phase 6 闭环演示与实网验收 | Web 演示台补齐（文件上传 + 内部知识问答 + Agent 内部检索）、n8n 实网导入联调、真 LLM 52 用例评测留档 | 已完成 | 浏览器 E2E、4 条 n8n 实网执行、真 LLM 52/52 (100%) 评测全通（详见 `docs/EVAL_REPORT_2026-12-24.md`） |
| Phase 7 自动化通知与公网安全演示 | n8n 飞书自建应用（群聊+单聊）与企微双通道升级、公网写保护/IP 限流、Cloudflare Tunnel 方案、演示与面试指南 | 已完成（待部署） | `03` 飞书群聊/单聊实网推送已绿；后端写保护/IP 限流与前端口令已通过 66 项单测；`docs/DEMO_AND_INTERVIEW_GUIDE.md` 已生成 |

---

## 二、当前任务清单

### 进行中（Doing）
- 无（Phase 7 本地代码与文档已收尾；按需部署至生产机、配置 `DEMO_WRITE_API_KEY` 并在 Cloudflare Zero Trust 添加 `river.sunam8.cn` 路由）

### 待办（Todo）
- [x] **P7-Stage A**：升级 4 条 n8n 工作流为飞书自建应用（群聊 + 单聊并行推送）+ 企微自建应用双通道模板，导入生产 n8n 并实网跑通 `03` 飞书卡片推送
- [x] **P7-Stage B**：实现 `DEMO_WRITE_API_KEY` 写保护、Redis 公网 IP 双窗口限流、前端 `sessionStorage` 管理口令与 7 项安全单测；编写 `docs/DEMO_AND_INTERVIEW_GUIDE.md`
- [ ] **P7-上线收口**：部署最新代码至 `zzh`、在 `/opt/project-b/.env` 配置 `DEMO_WRITE_API_KEY`、在 n8n `01/02/03` 补充 `X-API-Key` 请求头、在 Cloudflare Zero Trust 控制台添加 `river.sunam8.cn` → `http://192.168.31.174:8100`
- [x] **P6-Step 1**：升级 Web 演示台（新增「知识库与文件上传」Tab、`INTERNAL` 内部检索面板）+ 增强经营 Agent `search_company_knowledge` 溯源字段（`file_name` / `section` / `page_no`）
- [x] **P6-Step 2**：在生产机 n8n (`:8888`) 导入 4 个工作流模板并实网触发联调（日报痛点聚类、拒答回流、统一入库、库存告警）
- [x] **P6-Step 3**：使用生产 MiniMax LLM 执行 52 用例完整离线评测，输出真实效果指标报告并核验 Langfuse Trace
- [x] **P6-Step 4**：项目文档收尾（`PROJECT.md` / `README.md` / `PROGRESS.md`）；Cloudflare Tunnel 与飞书/企微推送按需留作后续可选开关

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
- [x] `2026-12-24` **MiniMax LLM 与 Langfuse 独立 Project 接入上线**：配置 `MiniMax-M3.1-Flash` 与 Langfuse `ecom-copilot` 独立项目，部署至生产机 `:8100`，`/health/deps` 六大依赖全绿
- [x] `2026-12-24` **Phase 5.5 企业级 RAG 与多格式文件上传上线**：新增 `app/services/kb/parser.py`、`POST /api/v1/ingest/kb/file` 及 `scripts/ingest_files.py`（支持 PDF 保留 `page_no`、DOCX、MD、TXT）；扩充 12 篇企业文档至 `data/company_kb/`，连同初始 8 篇共 20 篇 / 55,726 字 / 227 chunks 入库生产 PG+Milvus，57 单测 + 5 集成测试全通并部署上线（`33245fd`）

---

## 三、生产机手工部署待办清单（上线前核对）

> 随开发推进动态增补，上线时逐项勾选。

- [x] 创建宿主机 PostgreSQL 独立库 `ecom_copilot` 与独立角色 `ecom_app`
- [x] 在 `/etc/postgresql/16/main/pg_hba.conf` 追加 `host ecom_copilot ecom_app 192.168.31.0/24 scram-sha-256` 并 reload（开发机直连/生产访问所需）
- [x] 在 Langfuse (`http://192.168.31.174:3000`) 新建 Project `ecom-copilot` 并获取 Public/Secret Key 填入 `.env`
- [x] 创建 `/opt/project-b`（或最终定名目录）与独立 venv
- [x] UFW 放行主服务端口：`sudo ufw allow from 192.168.31.0/24 to any port 8100 proto tcp`
- [x] 配置 `ecom-copilot.service` 与独立的 PG 每日备份 systemd timer
- [ ] 在 Cloudflare Zero Trust 控制台为现有 Token 托管 Tunnel 添加 Public Hostname：`river.sunam8.cn` → `http://192.168.31.174:8100`
- [ ] 在生产机 `/opt/project-b/.env` 新增 `DEMO_WRITE_API_KEY=<强口令>` 并重启 `ecom-copilot.service`，同时在生产 n8n 工作流 `01/02/03` 的 FastAPI HTTP 节点补充 `X-API-Key` 请求头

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

### 2026-12-24
- 接入云端 **MiniMax LLM (`MiniMax-M3.1-Flash`)** 与 **Langfuse 独立 Project (`ecom-copilot`)**，部署至生产机 `192.168.31.174:8100`，六大依赖（PG/Redis/Milvus/bge-m3/LLM/Langfuse）实网检测全绿。
- 实现 **PDF / Word (`.docx`) / Markdown / TXT 多格式文档解析与上传入库**（保留 `file_name`、`file_ext`、`section` 及 PDF `page_no` / `page_count`），新增 `POST /api/v1/ingest/kb/file` 与 `scripts/ingest_files.py`。
- 扩充东阳渠锦贸易有限公司企业级知识库 12 篇文档（`data/company_kb/`），累计 **20 篇 / 55,726 字 / 227 chunks** 同步入库生产 PG + Milvus，双域隔离（`GLOBAL` vs `INTERNAL`）实网测试通过（57 离线单测 + 5 实网集成测试全通，生产版本 `33245fd`）。
- 制定 **Phase 6 闭环演示与实网验收方案**（`docs/PHASE6_PLAN.md` v1.1），规划 Web 演示台补齐、Agent 内部知识溯源、n8n 实网导入联调与 MiniMax 真 LLM 52 用例评测留档。
- 完成 **P6-Step 1**：新增 `GET /api/v1/kb/documents` 文档清单接口、增强经营 Agent `search_company_knowledge` 透传 `file_name` / `section` / `page_no` 溯源信息、在 Web 演示台新增「5. 知识库与文件上传」Tab 及企业内部知识快捷提问（59 项离线单测 + `ruff` 全通过）。
- 完成 **P6-Step 2**：生产机 UFW 放行 n8n Docker 网桥 (`172.20.0.0/16`) 访问 `8100/tcp`；升级 4 条 n8n 模板适配 n8n `2.25.7`（移除受限 `$env` 引用、升级 IF v2.2 语法、补充 `manualTrigger` 与 `01` 空批次防御、默认禁用未配置的外部通知 Webhook 节点并固化幂等 ID）；在生产机 `http://192.168.31.174:8888` 导入并实网执行通过全部 4 条工作流（`03` 经营日报实测完成 `bge-m3` 聚类 + `MiniMax-M3.1-Flash` 痛点总结，`04` 拉出 4 断货/2 滞销/2 高退货/1 待处理工单），保持 `active: false` 待按需开启定时。
- 完成 **P6-Step 1 部署与浏览器端到端验收**（commit `7eb8947`）：生产机 `:8100` 实测 Tab 5 文档清单加载（41 篇 / 283 chunks）→ 上传临时文件 `e2e_kb_smoke.md`（`INTERNAL`）→ 分域检索命中 Top 1（`score: 0.7130`，`43.13ms`）→ 经营总控 Agent 准确答出并给出文件名与章节溯源 → 删除清理恢复 41 篇 / 283 chunks，全程无报错。
- 完成 **P6-Step 3（真 LLM 52 用例全量客服评测与 3 轮调优闭环）**：基于生产 `MiniMax-M3.1-Flash` + Milvus + `bge-m3` 完成三轮 52 用例实网评测并产出 `docs/EVAL_REPORT_2026-12-24.md` 与 `docs/eval_report_2026-12-24.json`：Round 1 通过 51/52（`T05` 穿透 Gate 2 后由 LLM 自行答复）；在 `app/services/cs/prompts.py` 收紧严禁超纲作答约束后，Round 2 幻觉陷阱拒答率达 100% (8/8) 且 `P13` 反向证实对种子库缺失字段（透气指数数值）诚实拒答；对齐 `P13` 问法后 Round 3 达成 **52/52 (100.00%)** 全量通过（AI 自动回复占比 **63.46%**、纯 AI 独立闭环率 **67.31%**、幻觉拒答率 **100%**、首响 **P50 2.75s / P95 7.57s / Max 7.72s**）。
- 完成 **P6-Step 4（项目收尾）**：同步更新 `README.md`、`PROJECT.md` 与 `PROGRESS.md`，固化完整架构、企业库数据、n8n 实网工作流与真 LLM 评测成果。
- **生产机风扇高速运转排查与修复**：确认 `ecom-copilot.service` 本身极轻（累计 CPU 14.9s / 内存 142 MiB），根因为 Langfuse 配套的 `langfuse-clickhouse-1` 在 4 GiB 容器内因默认开启内置 `system.*_log` 自监控表，后台合并 `system.metric_log` 持续触发 `3.60 GiB` OOM 死循环（CPU 占满 ~98.5%、温度 61–65°C）。已在 `/opt/dialogue-gateway/storage/langfuse/` 挂载 `clickhouse-low-mem.xml`（禁用 12 个内置 `system.*_log` 表、日志降至 `warning`、`mark_cache_size` 限 `256 MiB`），重启并清理残留系统表，且同步沉淀至 `dialogue-gateway` 侧；处理后 ClickHouse CPU 降至 ~6.6%（静置趋近 0%）、内存降至 1.03 GiB、1 分钟负载由 1.67 降至 0.59、CPU 温度回落至 55–58°C，Langfuse 健康与业务数据均正常。
- 完成 **Phase 7 Stage A（n8n 飞书自建应用双通道实网打通）**：完成飞书开放平台自建应用「river机器人」7 项应用身份权限开通与发布，升级 4 条 n8n 模板支持飞书群聊 (`chat_id`) + 单聊 (`open_id`) 并行卡片推送及企微自建应用推送（Git 内保持占位符与禁用状态），导入生产机 n8n 并在 `03_ecom_daily_ops_digest` 实网跑通全绿推送。
- 完成 **Phase 7 Stage B（公网安全演示与面试文档收尾）**：新增 `app/core/security.py` 实现 `DEMO_WRITE_API_KEY` 写保护（`hmac.compare_digest`）与基于 Redis 的公网 IP 限流（12 次/分钟、100 次/天，管理员口令自动豁免，支持 `CF-Connecting-IP`）；升级 `app/static/index.html` 顶部栏接入 `sessionStorage` 管理口令与 401 提示；新增 `tests/test_security_guard.py`（全量 66 项离线单测 + `ruff` 全绿）；核实生产机 `cloudflared` 为 Cloudflare Zero Trust Token 托管模式（无需改机内文件）；产出 `docs/DEMO_AND_INTERVIEW_GUIDE.md` 5 分钟演示动线与面试速查。
