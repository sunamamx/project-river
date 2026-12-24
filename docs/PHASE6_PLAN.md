# Phase 6 详细实施方案：闭环演示、工作流实网联调与真 LLM 评测

> **制定时间**：2026-12-24（v1.1 客观审查修订版）  
> **目标**：把已上线的后端能力（文件上传解析、企业级 RAG 知识库、经营自动化接口、MiniMax + Langfuse）从“API 可用”推进到“前端可操作、n8n 真正在跑、效果有量化评测报告”的完整闭环。

---

## Step 1：Web 演示台补齐 + 经营 Agent 企业知识溯源增强

### 1.1 目标与痛点
- 现状：`POST /api/v1/ingest/kb/file` 和 20 篇企业内部知识库（`INTERNAL` / `GLOBAL`）目前只能通过 Swagger/CLI 使用；经营 Agent 虽已具备第 7 个工具 `search_company_knowledge`，但返回结果未透传 Milvus `metadata_json` 中的 `file_name` / `section` / `page_no` 溯源信息。
- 目标：
  1. 增强现有经营 Agent 工具 `search_company_knowledge`（不重复新建工具），透传 `file_name` / `section` / `page_no` 引用字段，并在 System Prompt 中要求回复标注文档出处。
  2. 新增只读文档列表接口 `GET /api/v1/kb/documents`，支持按 `shop_id` / `doc_type` / `sync_status` 查看已入库文档清单与分块数。
  3. 在轻量 Web 演示台（`app/static/index.html`）新增第 4 个 Tab **「知识库与文件上传」**，实现浏览器端选择上传 PDF/DOCX/MD/TXT、实时查看文档列表与删除、以及分域（店铺 / `GLOBAL` / `INTERNAL`）语义检索调试。

### 1.2 后端改动设计
1. **新增文档列表路由**（`app/api/kb.py`）：
   - `GET /api/v1/kb/documents?shop_id=&doc_type=&sync_status=&limit=50&offset=0`
   - 从 PostgreSQL `kb_documents` 查询真实字段：`doc_id`、`shop_id`、`doc_type`、`title`、`source_ref`（原文件名或来源标识，不改表结构增加 `page_count`）、`chunk_count`、`sync_status`、`updated_at`，按 `updated_at DESC` 排序，同时返回总文档数与总 chunks 统计。
2. **增强现有 `search_company_knowledge` 工具**（`app/services/agent/tools.py` & `app/services/agent/orchestrator.py`）：
   - 保持现有 7 个工具数量不变，避免重叠工具干扰模型选择。
   - 在 `search_company_knowledge` 返回的每条命中项中，解析 Milvus `metadata_json`（或复用检索返回的元数据字段），补充 `file_name`、`section`、`page_no` 三个可选溯源字段。
   - 同步微调 `orchestrator.py` 的 System Prompt，提示在引用公司制度、SOP、活动复盘或人员信息时注明出处（文件名/章节/页码）。
   - **安全边界**：`search_company_knowledge` 仅注册在经营 Agent（内部人员侧），绝不暴露给买家侧智能客服引擎（`cs_engine`），确保 `INTERNAL` 域数据零泄漏。

### 1.3 前端改动设计（`app/static/index.html`）
- 保持单文件原生 HTML/CSS/JS 架构，不引入构建工具与额外端口。
- 顶部导航新增第 4 个 Tab：**`知识库与文件上传`**，左右两栏布局：
  - **左栏（文档上传入库）**：
    - 文件选择器（`accept=".pdf,.docx,.md,.markdown,.txt"`，显示文件大小校验 `<= 20MB`）
    - 归属域 `shop_id` 下拉（`INTERNAL` 内部知识、`GLOBAL` 公开公司信息、或 6 家店铺 ID）
    - 文档类型 `doc_type` 下拉（按归属域联动推荐默认类型，如选 `INTERNAL` 默认 `company_policy`）
    - 可选标题 `title` 与「强制重同步 `force_sync`」勾选框
    - 上传按钮调用 `POST /api/v1/ingest/kb/file`（`FormData`），展示返回结果（`doc_id`、解析字符数、页数、切块数、同步耗时）并自动刷新右侧文档列表。
  - **右栏（双子区）**：
    - **上方：分域语义检索测试**：输入问题、选择检索域（`INTERNAL` / `GLOBAL` / 某店铺）、点击检索调用 `POST /api/v1/kb/search`，卡片化展示 Top-K 命中得分、来源文件名/章节/`第N页` 标签与正文片段。
    - **下方：已入库文档清单**：调用 `GET /api/v1/kb/documents` 展示表格（标题、归属域、类型、chunks 数、状态、更新时间），支持按域筛选与单条删除（`DELETE /api/v1/kb/{doc_id}`，带确认弹窗）。
- 顺手在「运营 Agent」Tab 补充 2~3 个企业内部知识快捷提问按钮（如“差旅报销标准和审批流是什么？”、“2024 年双十二复盘的核心教训有哪些？”、“林致远和王志强分别负责什么？”）。

### 1.4 验收标准
- 新增单测覆盖 `GET /api/v1/kb/documents` 及 `search_company_knowledge` 对 `file_name` / `section` / `page_no` 溯源字段的透传。
- `ruff check` 与全量离线单测通过；部署后在浏览器实测上传一份测试文档 → 立即检索命中（可见来源文件名/页码）→ Agent 问答带出处 → 删除清理全链路。

---

## Step 2：生产机 n8n (`:8888`) 实网导入与 4 条工作流联调

### 2.1 目标
把仓库 `workflows/` 下的 4 个模板导入生产机 n8n（`http://192.168.31.174:8888`），核对内网调用地址（Docker 容器内访问宿主机 `192.168.31.174:8100`）并逐条手动触发验收：

| 模板文件 | 对应后端接口 | 验收动作 |
|---|---|---|
| `n8n_01_data_ingestion.json` | `POST /api/v1/ingest/products` & `/sync-failed` | 手动 Trigger 写入/更新测试商品，验证 PG + Milvus 同步成功 |
| `n8n_02_handoff_kb_flywheel.json` | `POST /api/v1/ops/promote-qa` | 触发拒答工单回流，核验去重入库 `ecom_qa_memory` 返回体 |
| `n8n_03_daily_ops_digest.json` | `POST /api/v1/ops/daily-digest` | 触发当日经营日报生成，核验痛点余弦聚类结果与 Markdown 日报落库 `daily_metrics` |
| `n8n_04_inventory_alert.json` | `GET /api/v1/ops/alerts` | 触发库存与高退货巡检，核验告警分级输出 |

### 2.2 实施细节与注意事项
- 检查生产机 n8n 容器网络到 `192.168.31.174:8100` 的连通性（UFW 已放行 `192.168.31.0/24`，若 Docker 网桥如 `172.x.0.0/16` 访问宿主机 `:8100` 被 UFW 拦截，需针对 Docker 网桥放行 `8100/tcp`）。
- 模板中已配置 `={{ $env.ECOM_API_BASE || 'http://192.168.31.174:8100' }}`，无需修改后端地址；但**末尾通知节点默认指向 `https://example.com/webhook/ecom-alert`**（未设置 `NOTIFY_WEBHOOK_URL` 时），实网触发 `n8n_03` / `n8n_04` 会命中该分支并因 `example.com` 拒收 POST 而报错。联调前应先在模板中补充“仅当 `NOTIFY_WEBHOOK_URL` 非空时推送”的判断（或在 n8n 中先禁用末尾通知节点），避免联调产生假报错。
- 默认先以**手动触发 / 关闭高频 cron** 验收通过后，再由用户决定是否开启定时调度（如每日 08:30 日报、每 2 小时库存巡检）。

---

## Step 3：真实 MiniMax LLM 52 用例离线评测与 Langfuse 留档

### 3.1 目标
用已接入的真实 `MiniMax-M3.1-Flash` 跑一轮完整的 52 用例评测（`scripts/eval_cs.py`），拿到真实生产级指标并核对 Langfuse Trace。

### 3.2 实施步骤
1. 直接复用 `scripts/eval_cs.py` 已内置的 `--output-json` 参数（保留默认自动清理 `eval_*` 脏数据行为），执行：
   `python -m scripts.eval_cs --output-json docs/eval_report_2026-12-24.json`
2. 核验核心指标并与业务基线对照：
   - AI 自动回复占比（基线 67.4%）
   - 严格拒答防幻觉前提下的纯 AI 独立闭环率（基线 44.7%）
   - 高风险/越界问题拒答拦截准确率（目标 100%，零幻觉误答）——**重点核验扩充 `GLOBAL` 公司简介文档（20 chunks）后，8 个 `hallucination_trap`（如 `T01` 抽 iPhone16、`T03` 问老板手机号）是否仍 100% 稳定拦截**
   - 平均及 P95 首次响应耗时 `latency_ms`（目标 <= 10 秒）
3. 在 Langfuse (`ecom-copilot` Project) 抽检高分命中、低分拒答、高风险拦截三类 Trace，确认 Prompt/检索分/耗时/Token 统计完整。
4. 基于 JSON 报告整理简明 Markdown 结论（如 `docs/EVAL_REPORT_2026-12-24.md`）；若发现个别用例误杀或漏拦，给出针对性的阈值/Prompt 微调建议（经用户确认后再调，不盲改）。

---

## Step 4：收口与可选增强（按需执行）

- **文档收口**：更新 `PROJECT.md` / `PROGRESS.md` / `README.md`（补充最新接口、企业知识库规模、真实评测数据与演示截图路径）。
- **可选 A（公网访问）**：在 Cloudflare Zero Trust (`dkh` Tunnel) 挂载子域指向 `http://192.168.31.174:8100`（需注意若开放公网，建议给写接口与上传接口增加轻量 `X-API-Key` 鉴权开关，避免未授权写入）。
- **可选 B（真实消息推送）**：在 n8n 日报与告警工作流末尾接入飞书 / 企微 Webhook 机器人。

---

## 执行顺序与节奏建议

1. **先做 Step 1**（改动集中在 `app/api/kb.py`、`app/services/agent/`、`app/static/index.html` 与单测，见效最快，完成后即可在浏览器体验完整闭环）。
2. **接着做 Step 2**（生产机 n8n 导入与 4 条工作流实测）。
3. **再做 Step 3**（跑真实 MiniMax 52 用例评测，沉淀量化报告）。
4. **最后做 Step 4**（按需决定是否加公网子域/鉴权或消息推送）。
