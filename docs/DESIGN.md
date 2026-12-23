# 智能客服与经营自动化工作流 — 详细技术设计方案

> **版本**：v1.1（已完成首轮客观评审修订）  
> **日期**：2026-12-23  
> **适用范围**：Phase 1 – Phase 5 全流程开发、联调、评测与生产机（`swhite-zzh` / `192.168.31.174`）部署  
> **配套文档**：[PROJECT.md](../PROJECT.md) | [PROGRESS.md](../PROGRESS.md)

---

## 1. 系统总体架构

### 1.1 组件拓扑（复用生产机基础设施）

```mermaid
flowchart TB
    subgraph Channels["接入与交互层"]
        KS["快手 / 抖店 Webhook\n(含沙箱模拟器)"]
        WEB["轻量 Web 演示台\n(FastAPI 静态托管)"]
        N8N["n8n 工作流 (:8888)\n数据入库 / 日报 / 拒答回流"]
        DIFY["Dify (:80)\n通过 HTTP 工具复用 Milvus"]
    end

    subgraph App["FastAPI 主服务 (192.168.31.174:8100, 单进程异步 ~150MB)"]
        ADP["Platform Adapter\n签名校验 / 统一消息模型"]
        CS["智能客服引擎\n意图识别 → 检索 → 4层防幻觉门控"]
        AGENT["经营 Agent 对话总控\n选品 / 定价 / 库存 / 查单 Tools"]
        ING["统一入库与同步服务\nPG 事务 + Milvus 双写一致"]
        OPS["经营聚合与聚类服务\n爆品 / 日报 / 痛点聚类 / 评测"]
    end

    subgraph Infra["生产机已有基础设施 (192.168.31.174)"]
        PG[("PostgreSQL 16 (:5432)\n独立库 ecom_copilot")]
        RDS[("Redis 7 (:6379)\n前缀 ecom:*")]
        MV[("Milvus v2.6.7 (:19530)\necom_kb_chunks\necom_qa_memory")]
        EMB["本地 bge-m3 (:8083)\n1024维 Embedding"]
        LF["Langfuse v3 (:3000)\nProject: ecom-copilot"]
    end

    LLM["云端 OpenAI 兼容 LLM API\n(.env 配置 base_url/model)"]

    KS --> ADP --> CS
    WEB --> CS & AGENT & OPS
    N8N --> ING & OPS
    DIFY --> ING

    CS --> RDS & PG & MV & EMB & LLM & LF
    AGENT --> PG & MV & EMB & LLM & LF
    ING --> PG & MV & EMB & RDS
    OPS --> PG & MV & EMB & LLM
```

### 1.2 核心时序 A：买家智能客服与严格拒答闭环

```mermaid
sequenceDiagram
    participant Buyer as 买家/沙箱Webhook
    participant API as FastAPI(:8100)
    participant Redis as Redis(ecom:*)
    participant PG as PostgreSQL
    participant Emb as bge-m3(:8083)
    participant MV as Milvus(:19530)
    participant LLM as 云端LLM
    participant LF as Langfuse(:3000)

    Buyer->>API: POST /api/v1/webhooks/{platform}
    API->>Redis: SETNX ecom:idem:{platform}:{msg_id} (24h)
    alt 重复消息
        API-->>Buyer: 200 OK (deduplicated)
    end
    API->>Redis: 读取短期多轮上下文 (近6轮)
    API->>API: Gate 1: 高风险/明确人工诉求硬拦截 (不含单独"客服"二字)
    alt 命中高风险拦截
        API->>PG: 写 messages(handoff) + 创建 handoff_tickets
        API-->>Buyer: 转人工标准安抚话术
    else 常规咨询 (单次 LLM 架构，延迟 2-4s)
        par 向量检索与规则预查数
            API->>Emb: 文本向量化 (1024维, ~30ms)
            API->>MV: 按 shop_id 检索 ecom_kb_chunks + ecom_qa_memory
            API->>PG: 规则提取订单号/SKU 并查近期订单与商品实时库存
        end
        API->>API: Gate 2/3: 实时事实校验 + 双库分设相似度门控
        alt 证据不足
            API->>PG: 写 messages(rejected_handoff) + 创建 handoff_tickets
            API->>LF: 上报 Trace (含检索得分与拒答原因)
            API-->>Buyer: 严格拒答并转人工话术
        else 证据充分
            API->>LLM: 单次 LLM 调用 (合并意图判定 + 受约束结构化生成)
            API->>API: Gate 4: 置信度(>=0.75)/引用校验/违禁承诺词校验
            API->>PG: 写 messages(auto_replied, latency_ms, trace_id)
            API->>Redis: 更新短期多轮上下文
            API->>LF: 上报完整 Trace
            API-->>Buyer: 返回最终答复
        end
    end
```

---

## 2. PostgreSQL 16 数据模型详细设计（独立库 `ecom_copilot`）

- **账号与连接池**：独立登录角色 `ecom_app`（仅授权 `ecom_copilot` 库）；SQLAlchemy Async 连接池设置 `pool_size=4, max_overflow=6`（总上限 ≤ 10，严守宿主机 `max_connections=100` 约束）。
- **表清单（8 张核心表）**：

### 2.1 `shops`（6 家店铺主数据）
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `shop_id` | `VARCHAR(32)` | PK，如 `ks_apparel_01`、`dy_home_01` |
| `name` | `VARCHAR(100)` | NOT NULL，店铺名称 |
| `platform` | `VARCHAR(16)` | NOT NULL，`kuaishou` / `douyin` |
| `category` | `VARCHAR(32)` | NOT NULL，`apparel`（服饰）/ `general`（小百货） |
| `config_json` | `JSONB` | 店铺级配置：相似度阈值覆盖、发货时效、默认售后规则、营业时间 |
| `is_active` | `BOOLEAN` | DEFAULT `true` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | 默认 `NOW()` |

### 2.2 `products`（商品与经营基础表）
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `product_id` | `VARCHAR(64)` | PK |
| `shop_id` | `VARCHAR(32)` | FK → `shops.shop_id`，建索引 |
| `sku_code` | `VARCHAR(64)` | UNIQUE(`shop_id`, `sku_code`) |
| `title` | `VARCHAR(200)` | NOT NULL |
| `category` | `VARCHAR(64)` | 细分类目（卫衣/牛仔裤/收纳盒等） |
| `price` | `NUMERIC(10,2)` | 当前售价 |
| `cost` | `NUMERIC(10,2)` | 拿货/成本价（供定价测算 Tool） |
| `stock` | `INTEGER` | 实时库存 |
| `sales_7d` | `INTEGER` | 近 7 日销量 |
| `return_rate_30d` | `NUMERIC(5,4)` | 近 30 日退货率（如 `0.1850`） |
| `specs_json` | `JSONB` | 尺码表、面料成分、洗护说明、颜色/规格 |
| `selling_points` | `TEXT` | 核心卖点文案（同步生成 `kb_documents`） |
| `status` | `VARCHAR(16)` | `on_sale` / `off_shelf` / `low_stock` |
| `content_hash` | `VARCHAR(64)` | SHA-256，用于判断变更是否需要重建 Milvus 向量 |
| `updated_at` | `TIMESTAMPTZ` | DEFAULT `NOW()` |

### 2.3 `orders`（模拟订单与物流表）
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `order_id` | `VARCHAR(64)` | PK |
| `shop_id` | `VARCHAR(32)` | FK → `shops.shop_id`，建索引 |
| `buyer_id` | `VARCHAR(64)` | 建索引 `(shop_id, buyer_id)` |
| `product_id` | `VARCHAR(64)` | FK → `products.product_id` |
| `sku_spec` | `VARCHAR(64)` | 如 `藏青色 / L码` |
| `quantity` | `INTEGER` | 购买数量 |
| `pay_amount` | `NUMERIC(10,2)` | 实付金额 |
| `order_status` | `VARCHAR(24)` | `paid` / `shipped` / `delivered` / `refunding` / `closed` |
| `carrier` | `VARCHAR(32)` | 快递公司（中通/圆通/极兔等） |
| `tracking_no` | `VARCHAR(64)` | 物流单号 |
| `logistics_json` | `JSONB` | 物流节点列表 `[{"time":..., "desc":...}]` |
| `after_sales_status` | `VARCHAR(24)` | `none` / `return_requested` / `refunded` / `dispute` |
| `created_at` / `updated_at` | `TIMESTAMPTZ` | DEFAULT `NOW()` |

### 2.4 `kb_documents`（知识库文档与 Milvus 同步状态表）
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `doc_id` | `VARCHAR(64)` | PK |
| `shop_id` | `VARCHAR(32)` | NOT NULL，建索引；**逻辑关联不加 FK**（支持真实 `shop_id` 或 `GLOBAL` 全局通用规则，避免外键冲突） |
| `doc_type` | `VARCHAR(24)` | `product` / `policy` / `logistics` / `faq` |
| `source_ref` | `VARCHAR(64)` | 来源 ID（如 `product_id` 或外部导入批次号） |
| `title` | `VARCHAR(200)` | 文档标题 |
| `content` | `TEXT` | 原始正文 |
| `content_hash` | `VARCHAR(64)` | SHA-256，幂等去重与增量更新依据 |
| `chunk_count` | `INTEGER` | 已写入 Milvus 的切片数 |
| `sync_status` | `VARCHAR(16)` | `pending` / `synced` / `failed` / `deleted` |
| `last_error` | `TEXT` | 同步失败时的错误摘要（供 n8n 补偿重放） |
| `updated_at` | `TIMESTAMPTZ` | DEFAULT `NOW()` |

### 2.5 `conversations` & `messages`（客服会话与消息明细）
- **`conversations`**：`conv_id` (PK), `shop_id`, `platform`, `buyer_id`, `status` (`ai_active`/`handoff`/`closed`), `first_handoff_at`, `created_at`, `last_message_at`。索引：`(shop_id, buyer_id, last_message_at DESC)`。
- **`messages`**：
  - `msg_id` (`BIGSERIAL` PK), `conv_id` (FK), `shop_id`, `platform`, `external_msg_id` (`VARCHAR(128)`), `role` (`buyer`/`ai`/`human`/`system`), `content` (`TEXT`)
  - 唯一约束：`UNIQUE(platform, external_msg_id)`（数据库级兜底幂等）
  - 决策与埋点字段：`intent` (`VARCHAR(32)`), `risk_level` (`LOW`/`MEDIUM`/`HIGH`), `decision` (`auto_replied`/`handoff`/`rejected_handoff`/`clarify`), `top_retrieval_score` (`REAL`), `confidence` (`REAL`), `cited_chunk_ids` (`JSONB`), `handoff_reason` (`VARCHAR(64)`), `latency_ms` (`INTEGER`), `trace_id` (`VARCHAR(64)`), `created_at` (`TIMESTAMPTZ`)

### 2.6 `handoff_tickets`（转人工工单与拒答回流表）
| 字段 | 类型 | 约束/说明 |
|---|---|---|
| `ticket_id` | `VARCHAR(64)` | PK |
| `conv_id` | `VARCHAR(64)` | FK → `conversations.conv_id` |
| `shop_id` | `VARCHAR(32)` | FK → `shops.shop_id` |
| `buyer_question` | `TEXT` | 触发转人工的买家原问题 |
| `trigger_reason` | `VARCHAR(32)` | `high_risk_rule` / `low_retrieval_score` / `low_confidence` / `missing_order` / `user_requested` |
| `context_summary` | `TEXT` | 自动生成的会话上下文摘要 |
| `status` | `VARCHAR(16)` | `open` / `resolved` / `ignored` |
| `human_reply` | `TEXT` | 人工客服最终给出的有效回复 |
| `kb_promoted` | `BOOLEAN` | DEFAULT `false`（是否已由飞轮工作流回流至 Milvus `ecom_qa_memory`） |
| `created_at` / `resolved_at` | `TIMESTAMPTZ` | 时间戳 |

### 2.7 `daily_metrics`（日级经营与客服指标快照）
- `metric_date` (`DATE`), `shop_id` (`VARCHAR(32)`), `UNIQUE(metric_date, shop_id)`
- 客服指标：`total_inquiries`, `ai_auto_replied`, `ai_auto_reply_rate`, `total_convs`, `ai_closed_convs`, `ai_closure_rate`, `avg_latency_ms`, `p95_latency_ms`, `handoff_count`
- 经营指标：`order_count`, `gmv`, `refund_count`, `top_pain_points_json` (`JSONB`，Milvus 聚类结果), `created_at`

---

## 3. Milvus 向量库与双写一致性设计

### 3.1 Collection Schema（复用 `192.168.31.174:19530`）

1. **`ecom_kb_chunks`**（店铺知识与商品卖点主库）
   - `chunk_id`: `VARCHAR(96)` (Primary Key，格式 `{doc_id}#v{version}#c{idx:03d}`)
   - `shop_id`: `VARCHAR(32)`（标量过滤：`shop_id in ["<cur_shop>", "GLOBAL"]`）
   - `doc_id`: `VARCHAR(64)`（按 `doc_id` 关联文档）
   - `version`: `INT64`（写入时的毫秒时间戳版本号，用于先插新版本再删旧版本，避免检索真空）
   - `doc_type`: `VARCHAR(24)`（`product` / `policy` / `logistics` / `faq`）
   - `title`: `VARCHAR(256)`
   - `content`: `VARCHAR(2048)`
   - `metadata_json`: `VARCHAR(1024)`（如 `product_id`, `category`, `updated_at`）
   - `embedding`: `FLOAT_VECTOR(1024)`（由 `192.168.31.174:8083` `bge-m3` 生成）
   - **索引**：`HNSW`（`M=16, efConstruction=200`），度量 `COSINE`，查询 `ef=64`。

2. **`ecom_qa_memory`**（人工优质回复沉淀与痛点聚类库）
   - `qa_id`: `VARCHAR(64)` (Primary Key)
   - `shop_id`: `VARCHAR(32)`
   - `intent`: `VARCHAR(32)`
   - `question`: `VARCHAR(1024)`
   - `answer`: `VARCHAR(2048)`
   - `source_ticket_id`: `VARCHAR(64)`
   - `embedding`: `FLOAT_VECTOR(1024)`（对 `question` 向量化）
   - **回流去重规则**：写入前先按 `shop_id` 检索 Top-1；若相似度 `>= 0.92`，视为同义问题覆盖更新原 `qa_id`，避免冗余膨胀。

### 3.2 差异化切片策略（防截断）
- **`product` 文档**：按结构化模板拆成独立语义块（① 商品核心卖点与材质、② 完整尺码推荐表、③ 颜色规格与洗护注意），保证尺码表永不被截断。
- **`faq` 文档**：按单条 `Q + A` 独立成块（不跨条拼接）。
- **`policy` / `logistics` 文档**：按段落/二级标题切分，单块上限 400 字、重叠 60 字。

### 3.3 PG ↔ Milvus 双写一致性流程
1. 获取分布式锁 `ecom:lock:sync:{doc_id}`（Redis NX, 60s）。
2. 计算正文 `content_hash`；若与 PG 中 `synced` 记录一致且未传 `force=true`，直接幂等跳过。
3. 事务写入/更新 `kb_documents`（`sync_status='pending'`）。
4. 切片 → 批量调用 `bge-m3` 获取向量 → **先插入新 `version` 的 chunk** → 确认写入成功后再按 `doc_id == "..." and version < new_version` 删除旧版本 chunk（零检索真空）。
5. 成功后更新 PG `sync_status='synced', chunk_count=N, last_error=NULL`；任何异常则更新 `sync_status='failed', last_error=...`，供 n8n 定时扫描补偿重试。

---

## 4. Redis 键空间规范（`192.168.31.174:6379`，前缀 `ecom:`）

| Key 模板 | 类型 | TTL | 用途 |
|---|---|---|---|
| `ecom:idem:{platform}:{external_msg_id}` | String | 24h | Webhook 消息幂等防重 |
| `ecom:sess:{shop_id}:{buyer_id}` | String(JSON) | 2h | 最近 6 轮会话上下文缓存 |
| `ecom:rate:{shop_id}:{buyer_id}` | String(Int) | 60s | 单买家频控（默认 20 次/分钟） |
| `ecom:lock:sync:{doc_id}` | String(NX) | 60s | PG→Milvus 文档同步互斥锁 |

---

## 5. 智能客服「严格拒答防幻觉」4 层门控规则

### 5.1 意图分类与风险分级
| 意图代码 | 含义 | 默认风险 | 所需证据源 |
|---|---|---|---|
| `product_spec` | 面料/工艺/颜色/规格咨询 | `LOW` | Milvus `product` + PG 商品表 |
| `size_fit` | 身高体重尺码推荐 | `LOW` | Milvus `product`（尺码表） |
| `logistics` | 发货时效/快递查询/催单 | `LOW` | PG `orders` + Milvus `logistics` |
| `after_sales_policy` | 7天无理由/退换货流程/运费险 | `LOW` | Milvus `policy` / `faq` |
| `promotion` | 满减/优惠券/赠品活动 | `MEDIUM` | Milvus `faq`/`policy`（严格核对有效期） |
| `order_issue` | 漏发/错发/改地址/取消订单 | `MEDIUM` | 需核对订单状态，涉及修改一律转人工 |
| `complaint_bargain` | 差评威胁/质量破损理赔/议价改价/投诉 | `HIGH` | **直接转人工** |
| `chitchat_other` | 闲聊/人工请求/超出范围 | `MEDIUM` | 明确要人工则转人工；纯礼貌问候直接简短回复 |

### 5.2 四层防幻觉门控（任一不通过即拒答转人工）
- **Gate 1（规则硬拦截，零 LLM 成本）**：
  - 明确人工诉求短语：`转人工 / 找人工 / 人工客服 / 真人在吗 / 叫人工`（**禁止拦截单独的“客服”二字**，防止误杀“客服在吗，170 穿什么码”等正常咨询）。
  - 高风险投诉/售后纠纷词：`投诉 / 工商 / 315 / 差评 / 改价 / 便宜点 / 少发 / 破损 / 发错货 / 赔偿` → 立即走 `handoff` 并建工单。
- **Gate 2（事实存在性门控）**：规则提取订单号/查买家近期订单；若涉及具体订单物流但查无记录 → 返回 `clarify` 礼貌追问订单号（不编造物流）；查到 `after_sales_status='dispute'` → 直接转人工。
- **Gate 3（Milvus 双库分设相似度门控）**：知识问答类并行检索 `ecom_kb_chunks` Top-5 与 `ecom_qa_memory` Top-2；两库分设可配置阈值（初始占位：`kb_threshold = 0.58`、`qa_memory_threshold = 0.78`，须在 Phase 3 通过离线评测集正负样本分布标定最终值）。若两库最高分均未达标且无 PG 实时商品/订单事实支撑 → **严格拒答**，建工单（`trigger_reason='low_retrieval_score'`）。
- **Gate 4（单次 LLM 受约束生成 + 后校验）**：
  - 将上下文、检索证据与实时查数一次性送入单次 LLM 调用，强制输出 JSON Schema：`{"intent": str, "answer": str, "confidence": float, "need_handoff": bool, "handoff_reason": str|null, "cited_chunk_ids": list[str]}`（常规咨询仅 1 次 LLM 调用，首响控制在 2–4 秒）。
  - 若 `need_handoff == true`，或 `confidence < 0.75`，或纯知识类 `cited_chunk_ids` 为空，或 `answer` 命中违禁承诺正则（如“包赔”“帮您改价”“一定能穿/绝对不缩水”）→ **强制降级为转人工**。

---

## 6. 经营 Agent 对话总控与标准 Tool 契约

Agent 基于 OpenAI Function Calling / Tool Calling 实现（单次对话最多 4 步工具调用，防止死循环），仅开放**只读分析与测算工具**，任何写操作（调价/下架）仅输出建议方案待人工确认：

1. `search_products_hybrid(query, shop_id=None, min_stock=None, max_price=None, top_k=5)`
   - 先用 `bge-m3` + Milvus `ecom_kb_chunks(doc_type='product')` 做语义召回，再回表 PG `products` 做库存/售价/销量过滤排序。
2. `analyze_hot_products(shop_id=None, limit=10)`
   - 按 7 日销量、低退货率与毛利率综合评分输出爆品与潜力款清单。
3. `check_inventory_alerts(shop_id=None, low_stock_threshold=30, high_return_threshold=0.20)`
   - 识别「高销量低库存（断货风险）」「高库存零动销（滞销风险）」「高退货率异常款」。
4. `simulate_pricing_margin(product_id, target_price, platform_fee_rate=0.05, shipping_cost=3.5)`
   - 结合 PG 成本价与 30 日退货率，测算净毛利、毛利率与盈亏平衡点。
5. `query_order_logistics(order_id=None, buyer_id=None, shop_id=None)`
   - 查询订单与最新物流节点。
6. `get_cs_quality_summary(days=7, shop_id=None)`
   - 汇总咨询量、AI 自动回复率、纯 AI 独立闭环率、P50/P95 首响耗时及 Top 拒答原因。

---

## 7. HTTP API 接口契约一览（FastAPI `:8100`）

| 模块 | 方法与路径 | 说明 |
|---|---|---|
| **健康自检** | `GET /health`、`GET /health/deps` | 进程存活 + PG/Redis/Milvus/bge-m3/LLM/Langfuse 连通与耗时检查 |
| **平台接入** | `POST /api/v1/webhooks/kuaishou`、`POST /api/v1/webhooks/douyin` | 平台消息回调（支持真实签名校验位与沙箱模式） |
| **客服调试** | `POST /api/v1/cs/chat`、`GET /api/v1/cs/conversations` | 演示台买家模拟对话、会话与消息历史查询 |
| **工单闭环** | `GET /api/v1/tickets`、`POST /api/v1/tickets/{ticket_id}/resolve` | 转人工工单列表、人工填写回复结单（供飞轮回流） |
| **统一入库** | `POST /api/v1/ingest/products`、`POST /api/v1/ingest/kb`、`POST /api/v1/ingest/orders`、`POST /api/v1/ingest/sync-failed` | 工作流调用的标准入库接口（PG 事务 + Milvus 自动向量化双写 & 失败补偿） |
| **知识检索** | `POST /api/v1/kb/search`、`DELETE /api/v1/kb/{doc_id}` | Milvus 混合检索（同时提供给 Dify HTTP 工具复用）与文档删除 |
| **经营 Agent** | `POST /api/v1/agent/chat` | 运营人员对话总控（返回答复 + 调用过的 Tool 轨迹） |
| **经营自动化** | `POST /api/v1/ops/daily-digest`、`POST /api/v1/ops/promote-qa`、`GET /api/v1/ops/alerts` | 供 n8n 定时调用：生成含痛点聚类的经营日报、执行拒答回流、拉取库存/退货预警 |
| **指标看板** | `GET /api/v1/metrics/overview` | 实时聚合自动回复率、独立闭环率、首响耗时与 6 店概览 |

---

## 8. 经营自动化工作流模板规格（`workflows/`）

1. **`workflows/n8n_01_data_ingestion.json`**：Webhook / 定时触发，接收商品/FAQ/订单 JSON 批次 → 调 `/api/v1/ingest/*` 双写 PG + Milvus → 若返回 `failed > 0` 自动发送告警。
2. **`workflows/n8n_02_handoff_kb_flywheel.json`**：每日 22:00 定时触发 → 调 `/api/v1/ops/promote-qa` 将已解决且未回流的人工工单去重写入 `ecom_qa_memory` → 汇报当日新增沉淀条数。
3. **`workflows/n8n_03_daily_ops_digest.json`**：每日 09:00 定时触发 → 调 `/api/v1/ops/daily-digest` 获取 6 店经营与客服指标 + 痛点语义聚类 → 格式化 Markdown 推送企业通知 Webhook。
   - **痛点聚类算法约定（零重型 ML 依赖）**：对当日高频/拒答买家问题批量调 `bge-m3` 取向量，使用纯 Python/NumPy **单遍余弦阈值聚类（Single-pass cosine clustering，相似度 `>= 0.80` 归入同簇）**，取 Top-5 簇交由单次 LLM 归纳中文痛点标题与商品详情页优化建议。
4. **`workflows/n8n_04_inventory_alert.json`**：每 4 小时触发 → 调 `/api/v1/ops/alerts` → 存在断货/高退货预警时推送运营群。
5. **`workflows/dify_kb_tool_openapi.yaml`**：Dify 自定义 HTTP 工具 OpenAPI 描述文件，直接挂载 `:8100/api/v1/kb/search` 复用 Milvus。

---

## 9. 评测、资源预算与生产机部署规范

### 9.1 测试分层与离线评测体系
- **测试分层（`tests/`）**：
  - **单元测试（默认 `pytest`）**：全量 Mock PG / Redis / Milvus / LLM，开发机离网可独立秒级运行。
  - **集成测试（`pytest -m integration`）**：真实连通 `192.168.31.174` 基础设施验证端到端读写与检索。
- **离线评测集（`scripts/eval_cs.py`）**：
  - 预置 50+ 条覆盖 6 家店铺的评测用例（商品尺码面料、物流查询、售后规则、模糊/知识库缺失诱导幻觉题、高风险投诉/改价题）。
  - 自动回放并输出：正负样本相似度分布（用于标定 `kb_threshold` / `qa_memory_threshold`）、AI 自动回复占比、严格拒答准确率（幻觉诱导题拦截率目标 **100%**）、纯 AI 独立闭环率、P50/P95 首响耗时。

### 9.2 生产机资源预算（严守 22 GiB 物理内存红线）
- 启动方式：`uvicorn app.main:app --host 192.168.31.174 --port 8100 --workers 1`（单进程异步 I/O，预计常驻内存 **120–180 MiB**，不占 GPU 显存）。
- 依赖控制：不引入 `torch` / `transformers` / `sentence-transformers` 等重型本地推理包（Embedding 走 `:8083` HTTP，LLM 走云端 API），保持虚拟环境轻量（< 200 MB 磁盘）。

### 9.3 生产机一次性手工初始化清单（Phase 1 / Phase 5 前完成）
1. PostgreSQL 创建独立库 `ecom_copilot` 与角色 `ecom_app`，并在 `/etc/postgresql/16/main/pg_hba.conf` 放行 `192.168.31.0/24` 后 `reload`。
2. Langfuse (`:3000`) 新建 Project `ecom-copilot`，将密钥写入 `/opt/project-b/.env`（及开发机本地 `.env`）。
3. 放行 UFW 端口：`sudo ufw allow from 192.168.31.0/24 to any port 8100 proto tcp`。
4. 部署 `deploy/ecom-copilot.service` 与独立的 `deploy/pg-backup-ecom.timer`（不碰现网 `pg-backup.timer` 与 `dialogue_gateway`）。
