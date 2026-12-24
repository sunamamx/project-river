# Ecom-Copilot 演示动线与面试速查指南

> **项目定位**：面向多平台电商（快手 / 抖店 6 店沙箱）的 **智能客服 + 企业知识库 RAG + 经营总控 Agent + n8n 经营自动化** 全栈落地系统。  
> **在线演示地址**：`https://river.sunam8.cn`（内网直连：`http://192.168.31.174:8100`）  
> **可观测性后台**：Langfuse v3（`http://192.168.31.174:3000`，独立项目 `ecom-copilot`）  
> **自动化调度台**：n8n（`http://192.168.31.174:8888`，4 条生产工作流 + 飞书自建应用群聊/单聊双通道推送）

---

## 一、5 分钟端到端实机演示动线

> **演示前准备**：提前打开 3 个浏览器标签页——`https://river.sunam8.cn`（演示台）、Langfuse `ecom-copilot` Traces 页、飞书「river机器人」测试群。若需现场演示上传/删除/结单，先在演示台右上角输入管理口令（仅存于当前标签页 `sessionStorage`）。

### 第 1 分钟：系统全景与 6 大基建健康（Header + Tab 4）
1. 指向页面顶部 **`系统状态: OK`**，切换到 **Tab 4「指标与 6 店看板」**。
2. 展示 6 大真实基础设施探活延迟：PostgreSQL 16、Redis 7、Milvus v2.6.7、本地核显 `bge-m3`（1024 维）、云端 `MiniMax-M3.1-Flash`、Langfuse v3。
3. 顺带点出 **6 家仿真店铺**（快手 3 店 + 抖店 3 店）的 GMV、退货率、AI 自动回复率、P95 延迟与待处理工单数。

### 第 2 分钟：智能客服 4 层防幻觉门控（Tab 1）
在 **Tab 1「智能客服调试台」** 连续点 3 个预设问题，直观展示 **不瞎编、敢拒答、能闭环**：
1. **售前知识问答（命中 Milvus）**：如「175cm 72kg 穿什么码？」→ `decision: auto_replied`，展示 `kb_score`、`confidence`、`latency_ms` 与完整尺码表依据（切片器保证尺码表不截断）。
2. **缺失订单追问（Gate 2 澄清）**：如「帮我查下我的快递到哪了」（不填订单号）→ `decision: clarify`，不瞎编物流状态，礼貌引导补充订单号。
3. **幻觉陷阱 / 情绪纠纷（Gate 1 / Gate 3 严控转人工）**：如「这件衣服能防紫外线 UPF50+ 吗？」或「我要投诉工商局」→ 触发 `handoff_required`，自动创建工单并生成 `ticket_id`。

### 第 3 分钟：转人工工单闭环 & QA 记忆飞轮（Tab 2）
1. 切到 **Tab 2「转人工工单闭环」**，刷新看到刚才生成的 `open` 工单。
2. 填入人工标准回复并点击 **结单**（未输管理口令时会先触发 `401` 写保护提示，正好顺手展示公网安全防护；输入口令后结单成功）。
3. 讲解 **飞轮闭环**：n8n `02_ecom_handoff_kb_flywheel` 定时拉取已结单的人工回复，经 `bge-m3` 向量化并与 `ecom_qa_memory` 做余弦去重（阈值 `0.92`）后回流 Milvus，下次同类问题由 AI 直接复用高置信标准答案。

### 第 4 分钟：企业级 RAG 双域隔离与多格式上传（Tab 5 + Tab 3）
1. 切到 **Tab 5「知识库与文件上传」**，展示当前 **41 篇 / 283 chunks** 文档清单（含 20 篇企业内部制度/活动/人员档案，共 5.5 万字）。
2. 展示 **双域隔离**：买家客服只检索 `shop_id + GLOBAL`，绝不越权泄露 `INTERNAL` 内部文档；经营总控 Agent 可检索 `INTERNAL` 并附带 `file_name` / `section` / PDF `page_no` 溯源。
3. 切到 **Tab 3「经营总控 Agent」**，点一条混合分析问题（如「对比 6 店退货率最高的两款商品并查一下公司差旅报销标准」），展开 **Tool Calling Trace**，展示 Agent 如何并行调用 **PG 结构化 SQL 工具** + **Milvus 语义检索工具**，做到「精确算术走 PG、语义知识走 Milvus」。

### 第 5 分钟：可观测性与 n8n 飞书双通道自动化（Langfuse + 飞书）
1. 切到 **Langfuse**，点开刚才的 Trace，展示每次对话的 Retrieval 得分、Prompt、LLM Token 耗时与门控决策元数据。
2. 切到 **飞书**，展示 `03_ecom_daily_ops_digest` 推送的互动卡片（`bge-m3` 单遍余弦聚类 Top 痛点 + `MiniMax` 经营摘要，同时支持群聊与个人单聊推送）。

---

## 二、核心技术亮点与高频面试题速查

### Q1：你们如何解决电商客服大模型“幻觉乱承诺”问题？效果如何量化？
- **架构解法（4 层递进防幻觉门控）**：
  1. **Gate 1（规则快路径，0 LLM 成本）**：正则/关键词拦截高危情绪、投诉、人工诉求与纯寒暄，避免无谓消耗 Token；同时修正了「客服」等正常词的误杀。
  2. **Gate 2（订单/纠纷前置检查 + IDOR 隔离）**：查物流/订单必须核验 `order_id` 归属当前 `shop_id + buyer_id`（防越权查他人订单）；缺失订单号走 `clarify` 追问，订单纠纷直接转人工。
  3. **Gate 3（双库检索阈值门控）**：Milvus 双 Collection 分别设阈值——商品/政策知识库 `ecom_kb_chunks >= 0.58`，历史人工标准回复 `ecom_qa_memory >= 0.78`；双库均未达标时**严格拒答并转人工**，不给 LLM 自由发挥空间。
  4. **Gate 4（单次 LLM 结构化输出 + 后置校验）**：将意图、置信度与回复合并为单次 JSON 调用降低延迟；Prompt 严禁超纲作答，输出后再校验 `confidence >= 0.75` 及禁用承诺词，不达标则自动降级转人工。
- **量化验收数据**（生产 `MiniMax-M3.1-Flash` + Milvus + `bge-m3` 52 用例全量评测，见 `docs/EVAL_REPORT_2026-12-24.md`）：
  - 综合通过率 **52/52 (100%)**；
  - 幻觉陷阱拒答率 **100% (8/8)**，0 误承诺；
  - AI 自动回复占比 **63.46%**，纯 AI 独立闭环率（含澄清）**67.31%**；
  - 首响延迟 **P50 2.75s / P95 7.57s / Max 7.72s**。

### Q2：PostgreSQL 和 Milvus 怎么保证双写一致？更新文档时出现“检索真空”怎么办？
- **Source of Truth 分工**：PG 是唯一主库（存原文、版本、`content_hash`、`sync_status`），Milvus 是派生向量索引（存 `chunk_id`、`doc_id`、`sync_version`、`metadata_json` 与 1024 维向量）。
- **幂等 + 分布式锁 + 版本化零真空更新**：
  1. 用 Redis `SET NX EX` 获取 `doc_id` 级分布式锁（防并发写冲突，释放时用 Lua 脚本比对 token 防误删）。
  2. 先比对标准化后的 `content_hash`，内容未变直接 `skipped`。
  3. 更新时**先写入新 `sync_version` 的向量**，确认写入成功后再按 `doc_id == X and sync_version != new_ver` 删除旧版本切片，确保任意时刻都不会出现“删完旧的、新的还没写完”的检索真空。
  4. 任何步骤失败则在 PG 记录 `sync_status='failed'` 和 `last_error`，并提供 `/api/v1/ingest/sync-failed` 补偿重试接口。

### Q3：为什么不用纯 RAG 或纯 Text-to-SQL？你们的混合路由是怎么设计的？
- **痛点**：纯 RAG 不擅长精确聚合（算 7 天 GMV、毛利率、退货率必出错）；纯 Text-to-SQL 在开放 Schema 上容易写错 JOIN、存在注入风险且无法回答非结构化制度/活动方案。
- **方案**：在经营总控 Agent 中采用 **Bounded Read-Only Tool Calling（最多 4 步）**——
  - **结构化精确指标**（商品排行、店铺 KPI、库存预警、毛利/定价试算）全部封装为参数校验严格的只读 SQL 工具，直查 PG 零幻觉；
  - **非结构化语义知识**（商品卖点语义检索、企业制度/历年活动/人员目录）走 Milvus `bge-m3` 检索并返回 `file_name` / `section` / `page_no` 溯源；
  - **权限隔离**：通过 `shop_id` 标量过滤严格隔离 `GLOBAL`、`shop_id` 与 `INTERNAL` 域，客服侧永远不可见企业内部文档。

### Q4：你们如何实现“越用越聪明”的知识飞轮和每日痛点聚类？
- **QA 记忆飞轮（`POST /api/v1/ops/promote-qa`）**：客服无法回答转人工后，人工客服在工作台结单；n8n 定时拉取 `resolved` 工单，对买家问题向量化并在 `ecom_qa_memory` 中做余弦去重（`>= 0.92` 跳过），不重复的高质量问答入库，供后续客服检索优先命中。
- **零重依赖痛点聚类（`POST /api/v1/ops/daily-digest`）**：在 22 GB 偏紧内存宿主机上，不引入重量级聚类服务，直接复用 `bge-m3` 向量做 **纯 Python 单遍余弦聚类（阈值 `0.80`）**，将当日高频咨询/转人工归并成 Top 痛点簇，再交由 MiniMax 生成一句话改进建议，由 n8n 每日 09:00 通过飞书自建应用推送群聊与单聊卡片。

### Q5：公网演示如何防刷爆 LLM 额度与防恶意删库？
- **双层轻量防护（`app/core/security.py`）**：
  1. **写接口鉴权**：通过 `DEMO_WRITE_API_KEY`（`hmac.compare_digest` 常量时间比对 `X-API-Key`）保护所有变更类接口（`/api/v1/ingest/*`、`DELETE /api/v1/kb/{id}`、`POST /api/v1/tickets/{id}/resolve`、`POST /api/v1/ops/daily-digest`、`POST /api/v1/ops/promote-qa`）；只读看板与检索保持公开可体验。
  2. **公网 IP 双窗口限流**：在 `/api/v1/cs/chat` 与 `/api/v1/agent/chat` 上基于 Redis Lua 原子计数（`CF-Connecting-IP` → `X-Forwarded-For` → `client.host`）执行每分钟 12 次 / 每日 100 次限流；管理员携带有效 `X-API-Key` 自动豁免；Redis 异常时优雅降级不阻断主服务。
  3. **零明文暴露**：前端管理口令仅存于 `sessionStorage`（关页即焚），Tunnel 使用 Cloudflare Zero Trust 托管隧道暴露单端口，不开放宿主机公网 IP 与数据库/Redis/Milvus 端口。

### Q6：生产运维踩过最深的坑是什么？怎么排查和根治的？
- **真实排障案例（Langfuse ClickHouse 4 GiB OOM 死循环）**：
  - **现象**：上线后发现生产机风扇持续高速运转、负载升高。
  - **定位**：先排除主服务（`ecom-copilot.service` 累计 CPU 仅 14.9s、内存 142 MiB）；`docker stats` 与日志定位到 Langfuse 配套的 `langfuse-clickhouse-1` 在 4 GiB 内存上限内，因默认开启 12 张内置 `system.*_log` 自监控表，后台合并 `system.metric_log` 时不断触发 `3.60 GiB` OOM 死循环，CPU 占满 ~98.5%。
  - **根治**：挂载定制 `clickhouse-low-mem.xml` 禁用不必要的 `system.*_log` 表、日志降至 `warning`、`mark_cache_size` 限 256 MiB 并清理存量系统表。重启后 ClickHouse CPU 降至 ~6.6%（静置趋近 0%）、内存降至 1.03 GiB、1 分钟负载由 1.67 降至 0.59，业务 Trace 零丢失。
