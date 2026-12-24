# 智能客服与经营自动化工作流（Project B）

> **创建时间**：2026-12-23  
> **GitHub 仓库**：`https://github.com/sunamamx/project-river.git`  
> **详细技术设计**：[docs/DESIGN.md](./docs/DESIGN.md)  
> **本地开发目录**：`e:\AI\project-b`（Windows）  
> **生产部署目标**：`swhite-zzh`（`192.168.31.174`，`ssh zzh`，目标目录 `/opt/project-b`）

---

## 一、项目概览

- **项目名称**：智能客服与经营自动化工作流（暂定目录名 `project-b`）
- **业务背景与目标**：
  - 面向快手 / 抖店 6 家服饰与小百货店铺（日均约 1,000 次买家咨询）的智能客服与经营自动化系统。
  - **核心效果指标基线**：AI 自动回复占比 67.4%、严格拒答防幻觉前提下纯 AI 独立闭环解决率 44.7%、首次响应时间由分钟级降至 ~10 秒；同步实现选品、经营日报与企业通知流程自动化。
- **三大核心能力模块**：
  1. **智能客服（Customer Service Engine）**：对接快手 / 抖店客服消息，结合意图识别、Milvus RAG 知识检索与 LLM 生成答复；覆盖商品咨询（尺码/面料/规格）、售后与物流等高频标准问题；具备**严格拒答与防幻觉机制**（低置信度/高风险售后自动转人工，使人工聚焦复杂售后）。
  2. **经营自动化工作流（Ops Automation）**：基于 n8n / Dify 编排爆品分析、经营日报与企业信息流转，将人工汇总转发改造为定时触发自动化工作流。
  3. **经营 Agent 对话总控（Ops Agent Hub）**：沉淀高频选品、定价与库存动作为标准化 Tool，提供统一的对话总控原型框架供运营人员直接调用。
- **技术栈**：
  - **后端服务**：Python 3.12 + FastAPI + Linux / systemd
  - **AI / 检索**：LLM + RAG、意图识别、Agent 对话总控、**Milvus（向量检索）** + 本地 `bge-m3` Embedding（复用 `:8083`）
  - **数据存储**：PostgreSQL 16（独立库/角色）、Redis 7（会话状态/幂等/限流/缓存）、Milvus v2.6.7（独立 Collection）
  - **编排与可观测**：n8n（复用 `:8888`）、Dify（复用 `:80/:443`）、Langfuse（复用 `:3000` 追踪 LLM/RAG 质量与拒答率）
  - **外部接口**：快手开放平台 API / 抖店开放平台 API（支持真实回调与本地沙箱模拟）

---

## 二、生产环境基线（核对摘要）

> 采集时间：2026-12-23；主服务器同时承载 `project-a` 与 26 个 Docker 容器，以下为本项目必须遵守的环境约束。

### 1. 硬件与系统约束
- **主机**：Ubuntu 24.04.5 LTS（x86_64），AMD Ryzen 7 8845HS（8C/16T），`ssh zzh`（`swhite`，免密 `sudo` + `docker` 组）
- **内存（高敏感）**：物理内存 **22 GiB（可用 ~7.1 GiB）**，Swap 8 GiB（已用 7.8 GiB）——**严控内存占用，所有新增 Docker 容器必须配置 `mem_limit`**
- **显卡（AMD ROCm，非 CUDA）**：
  - 独显：RX 6950 XT 16 GiB VRAM（剩余 ~13.4 GiB，`/opt/rocm`）
  - 核显：Radeon 780M（已运行 `llama-emb-igpu`）
- **磁盘**：`/` 根分区可用 **144 GiB**（`/media/swhite/系统` 为 Windows 分区，勿写入 Linux 服务数据）
- **运行时**：Python 3.12.3、Node.js v22.23.2、Docker 29.8.1（Compose v2）、PostgreSQL 16.16、git、tmux（宿主机无 Nginx / uv / pnpm / pm2）
- **网络代理**：`clash-verge`（`127.0.0.1:7897`），已接入 shell / apt / docker

### 2. 端口规划与防火墙
- **推荐端口区间**：`8100–8799` 或 `3001–3999`
- **已占用端口（严禁冲突）**：`22`, `80`, `443`, `3000`, `5432`, `6379`, `6666`, `6886`, `7474`, `7687`, `7897`, `8000–8099`, `8888`, `9000–9091`, `19530`, `20241`
- **本项目拟用端口**：`8100`（生产绑 `192.168.31.174:8100`）
- **UFW 防火墙**：已激活；宿主机原生监听端口必须手工放行：
  ```bash
  sudo ufw allow from 192.168.31.0/24 to any port <PORT> proto tcp
  ```

### 3. 可复用基础设施（优先复用，节省内存）
| 组件 | 地址 / 端口 | 复用规范 |
|---|---|---|
| PostgreSQL 16 | `192.168.31.174:5432` | 建**独立库 + 独立角色**；严禁碰 `dialogue_gateway`；控制连接池（`max_connections=100`）；远程/容器连需改 `pg_hba.conf` 并 reload；**需自建备份定时器** |
| Redis 7 | `192.168.31.174:6379` | 已开 `requirepass`；用独立 DB 编号或 `<project>:*` 前缀，或在项目 Compose 内网自起轻量实例 |
| Milvus v2.6.7 | `:19530` | 宿主机 PG 无 `pgvector`，向量检索优先建独立 Collection 复用 Milvus |
| 本地 Embedding | `:8083` | `bge-m3`（核显 Vulkan） |
| Langfuse v3 | `:3000` | 新建独立 Project 复用 LLM Tracing |
| Neo4j 5.26 / n8n | `:7474/:7687` / `:8888` | 按需复用 |
| 公网暴露 | Cloudflare Tunnel (`dkh`) | 可在控制台挂 `xxx.sunam8.cn` → `http://192.168.31.174:<PORT>`（注意 Origin 写内网 IP 而非 `localhost`） |

### 4. 部署与协作红线
1. **不动现网**：不修改 `/opt/dialogue-gateway`、`dg-*` 服务/定时器、`dialogue_gateway` 库及现有 Tunnel 路由。
2. **目录规范**：应用代码放 `/opt/<project-name>`，独立 venv（`/opt/<project-name>/venv`）；凭据仅放 `.env` 且不入库。
3. **跨平台换行**：Windows 向 Linux 同步脚本/配置必须保证 **LF** 换行符。
4. **SSH 执行**：Windows 未启用 `ControlMaster`，远程命令尽量合并单次 SSH 执行。

---

## 三、总体架构与资源规划

### 1. 落地形态与边界
- **接入方式**：沙箱模拟 + 真实基础设施——内置快手 / 抖店开放平台统一适配器（含签名校验接口预留与沙箱 Webhook 模拟器），构造 6 家服饰与小百货店铺的仿真商品/订单/知识库数据；后端真实接入生产机 `192.168.31.174` 的 PostgreSQL、Redis、Milvus、`bge-m3` Embedding、n8n、Langfuse。
- **LLM 推理**：统一走 OpenAI 兼容云端 API（通过 `.env` 配置 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`），避免占用生产机内存与显存。
- **前端形态**：轻量 Web 演示台（直接由 FastAPI 托管静态页面，不额外起 Node 生产进程，零额外端口与极低内存占用），提供「买家客服模拟窗」「运营 Agent 对话总控」「实时指标与工单看板」。

### 2. 服务端口与基础设施复用方案
| 资源 / 组件 | 规划配置 | 说明 |
|---|---|---|
| **FastAPI 主服务** | `:8100`（生产绑 `192.168.31.174:8100`） | 避开 `8000–8099`，需 UFW 对 `192.168.31.0/24` 放行 |
| **PostgreSQL 16** | 独立库 `ecom_copilot` / 独立角色 `ecom_app` | 复用 `:5432`；连接池限 `min=2, max=10`；需补 `pg_hba.conf` 与独立备份 timer |
| **Milvus v2.6.7** | `ecom_kb_chunks`、`ecom_qa_memory` | 复用 `:19530`；HNSW + COSINE 索引，1024 维，按 `shop_id` 标量过滤；统一服务客服 RAG、Agent 语义选品与 n8n/Dify 工作流（不重复维护 Dify Weaviate） |
| **本地 Embedding** | `http://192.168.31.174:8083` | 复用核显 `bge-m3`（1024 维） |
| **Redis 7** | 复用 `:6379`，键前缀 `ecom:*` | 幂等去重 `ecom:idem:*`、短期多轮会话 `ecom:sess:*`、限流 `ecom:rate:*` |
| **Langfuse v3** | 复用 `:3000`，新建 Project `ecom-copilot` | 全链路 Trace（意图、检索得分、Prompt/响应、拒答原因、耗时） |
| **n8n / Dify** | 复用 `:8888` / `:80` | 仓库维护可导入 JSON/YAML 模板，通过 HTTP 节点调用 `:8100` 经营接口 |

### 3. 核心数据模型规划
- **PostgreSQL 表（`ecom_copilot`）**：
  - `shops`：6 家店铺基础信息（平台 `kuaishou`/`douyin`、类目、营业与售后规则 JSON）
  - `products`：商品 SPU/SKU、尺码表、面料/卖点、售价、成本、库存、近 7 日销量
  - `orders`：模拟订单、物流单号/轨迹状态、签收与售后状态
  - `kb_documents`：知识库文档（商品 FAQ / 售后政策 / 物流规则 / 话术）及入库状态
  - `conversations` & `messages`：会话与消息明细（含平台 `msg_id` 幂等键、识别意图、检索最高分、是否拒答/转人工、首响耗时 `latency_ms`、Langfuse `trace_id`）
  - `handoff_tickets`：转人工工单（触发原因、上下文摘要、处理状态）
  - `daily_metrics`：日级经营与客服指标快照（咨询量、AI 自动回复率、独立闭环率、首响耗时、GMV/爆品/库存预警）
- **Milvus Collections**：
  - `ecom_kb_chunks`：店铺知识与商品卖点切片——字段 `chunk_id` (PK), `shop_id`, `doc_id`, `doc_type` (`product`/`policy`/`logistics`/`faq`), `title`, `content`, `embedding` (`FLOAT_VECTOR(1024)`)
  - `ecom_qa_memory`：人工优质回复与历史已解决工单沉淀（用于 Few-shot 参考、人工辅助推荐与低分拒答回流）——字段 `qa_id` (PK), `shop_id`, `intent`, `question`, `answer`, `source_ticket_id`, `embedding` (`FLOAT_VECTOR(1024)`)

### 4. 智能客服「严格拒答防幻觉」核心链路
1. **消息接入与幂等**：统一适配快手/抖店 Webhook → Redis `ecom:idem:{platform}:{msg_id}` 去重 → 拉取店铺/买家短期上下文。
2. **意图识别 + 风险拦截**：识别高频标准意图（商品尺码面料、物流查询、退换货规则、活动优惠）与高风险意图（改价、投诉纠纷、质量破损理赔、人工指定、越界问题）；高风险直接转人工。
3. **证据检索（RAG + 历史优质话术 + 实时查数）**：按 `shop_id` 过滤检索 Milvus `ecom_kb_chunks` Top-K（辅以 `ecom_qa_memory` 历史高分问答），必要时查 PG 实时商品库存/订单物流。
4. **证据门控（Evidence Gate）**：Top-1 相似度低于阈值或缺失关键事实时，**拒绝编造并自动创建 `handoff_tickets` 转人工**。
5. **受约束生成 + 指标埋点**：LLM 仅依据检索证据与实时工具结果输出结构化答复（`answer` / `confidence` / `need_handoff` / `cited_chunks`），记录首响耗时并上报 Langfuse。

### 5. 工作流驱动的数据入库与 Milvus 闭环（n8n / Dify）
- **统一数据入库工作流（PG + Milvus 双写一致）**：运营新增/更新商品、活动规则、店铺 FAQ、订单或导入表格数据时，通过 n8n 工作流（Webhook / 表单 / 文件 / 定时触发）调用 FastAPI 标准化入库接口 → 校验并幂等写入 PostgreSQL → 自动切片、调 `bge-m3` 向量化并 Upsert 到 Milvus，失败自动告警。
- **拒答回流飞轮工作流**：n8n 定时拉取「低相似度拒答 + 人工已解决」工单，经清洗/审核后自动写入 PG 并同步至 Milvus（`ecom_qa_memory` / `ecom_kb_chunks`），持续提升次日纯 AI 独立闭环率。
- **经营日报与痛点语义聚类工作流**：n8n 定时汇总 6 家店铺 GMV、爆品、库存预警与客服指标，并借助 Milvus 向量对高频咨询/退货问题做语义聚类（如集中询问偏码/起球），输出商品优化建议并推送通知。
- **Dify 统一复用 Milvus**：Dify 编排通过 HTTP 工具调用 FastAPI 封装的 Milvus 检索接口，避免维护两套向量库。

### 6. 拟定目录结构
```text
project-b/
├── PROJECT.md                  # 项目说明、架构方案与生产基线
├── PROGRESS.md                 # 项目进度、里程碑与变更日志
├── .env.example                # 环境变量模板（不含真实密钥）
├── .gitignore
├── .gitattributes              # 强制 LF 换行符（适配 Linux 部署）
├── pyproject.toml              # Python 依赖与 pytest/ruff 配置
├── app/
│   ├── main.py                 # FastAPI 入口与静态演示台挂载
│   ├── core/                   # 配置、日志、Langfuse、依赖注入
│   ├── db/                     # PG(SQLAlchemy async)、Redis、Milvus、Embedding 客户端
│   ├── adapters/               # 快手 / 抖店开放平台适配器（含沙箱模拟器）
│   ├── services/
│   │   ├── cs_engine/          # 意图识别、Milvus RAG、证据门控与严格拒答、转人工
│   │   ├── ops_agent/          # 经营 Agent 对话总控与选品/定价/库存标准工具
│   │   └── ops_automation/     # 爆品分析、经营日报、库存预警聚合接口
│   ├── api/                    # HTTP 路由（webhook、cs、agent、kb、ops、metrics、health）
│   └── web/                    # 轻量单页演示前端（静态 HTML/JS/CSS）
├── scripts/                    # 建表/迁移、6 家店铺种子数据、知识库向量化、离线评测回放
├── workflows/                  # n8n JSON 与 Dify DSL 经营自动化模板
├── deploy/                     # systemd unit 模板、PG 备份 timer 模板、部署说明
└── tests/                      # 单元测试与集成测试
```

---

## 四、分阶段实施路线（稳步推进）

| 阶段 | 核心交付 | 验收标准 |
|---|---|---|
| **Phase 1：工程骨架与基建连通** | 目录与 Git/LF 规范、FastAPI 基础框架、PG/Redis/Milvus/bge-m3/LLM/Langfuse 连接层 | `/health/deps` 各项依赖状态清晰可检；基础单测通过 |
| **Phase 2：沙箱数据与 Milvus RAG** | PG 表结构与迁移、6 家服饰/小百货店铺仿真数据、文档切片与 `bge-m3` 入库 Milvus | 6 家店铺知识按 `shop_id` 隔离检索准确，支持 CRUD 与重建索引 |
| **Phase 3：智能客服引擎与评测闭环** | 快手/抖店统一适配器、意图识别、证据门控防幻觉、转人工工单、Langfuse Trace、离线评测脚本 | 沙箱端到端跑通；评测脚本可量化输出自动回复率、拒答率、独立闭环率与首响耗时 |
| **Phase 4：经营 Agent 总控与演示台** | 选品（含 Milvus 语义选品 + PG 结构化过滤）/定价/库存/查单标准 Tool 集、Agent 对话总控、轻量 Web 演示台 | 页面可交互演示 6 家店铺买家咨询与运营 Agent 工具调用 |
| **Phase 5：自动化工作流与生产部署** | 统一数据入库接口（PG+Milvus 双写）、拒答回流与痛点聚类接口、爆品/日报接口、n8n/Dify 可导入模板、systemd 与备份脚本 | 数据入库与日报/回流工作流可在生产机 n8n 导入跑通，服务稳定运行于 `swhite-zzh:8100` |
| **Phase 5.5：企业 RAG 与多格式文件上传** | MiniMax LLM + Langfuse 独立项目接入、PDF/DOCX/MD 解析入库接口、20 篇企业知识库双域隔离入库 | 六大依赖全绿；41 篇 / 283 chunks 双域隔离入库通过 |
| **Phase 6：闭环演示、n8n 实网联调与真 LLM 评测** | Web 演示台 Tab 5（文件上传/分域检索/删除）、Agent 溯源字段、生产 n8n 4 条工作流实网导入执行、52 用例真 LLM 全量评测 | 浏览器 E2E 全通、4 条 n8n 工作流实网执行通过、真 LLM 评测 52/52 (100%)、幻觉拒答 100% |

---

## 五、关键技术决策记录（ADR）

| 日期 | 决策项 | 结论与理由 |
|---|---|---|
| 2026-12-23 | 初始化项目文档体系 | 建立 `PROJECT.md` 与 `PROGRESS.md`，固化生产机基线约束，避免后续端口与资源冲突 |
| 2026-12-23 | 落地形态与 LLM 选型 | 采用「沙箱模拟 + 真实生产机基础设施」+「OpenAI 兼容云端 API（MiniMax-M3.1-Flash）」，兼顾工程真实性与 22 GiB 宿主机内存约束 |
| 2026-12-23 | 端口与前端托管方式 | 统一使用 `:8100`，FastAPI 直接托管轻量演示台静态文件，减少端口暴露与常驻内存开销 |
| 2026-12-23 | Milvus 全链路统一与工作流入库 | Milvus 建 `ecom_kb_chunks` + `ecom_qa_memory` 统一服务客服、Agent 语义选品与 n8n/Dify；新增数据统一走工作流双写 PG + Milvus，形成拒答回流与痛点聚类闭环 |
| 2026-12-24 | 知识库三域隔离与溯源 | 划分店铺专属域、`GLOBAL`（客服与运营共享）、`INTERNAL`（仅经营 Agent 可见），切片元数据保留 `file_name` / `section` / `page_no` |
| 2026-12-24 | 严格超纲拒答约束与评测闭环 | 收紧 `CS_SYSTEM_PROMPT` 对未在证据中声明的极端/缺失指标强制转人工，实现 8/8 幻觉陷阱 100% 拒答与 52/52 全量通过（详见 [EVAL_REPORT_2026-12-24.md](./docs/EVAL_REPORT_2026-12-24.md)） |
