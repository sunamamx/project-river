# 智能客服与经营自动化工作流（Ecom-Copilot / Project B）

面向电商多店铺（快手 / 抖店 6 家服饰与小百货店铺沙箱 + 企业级知识库）的智能客服、经营 Agent 对话总控与自动化工作流系统。

## 核心能力

- **智能客服引擎（4 层防幻觉）**：快手 / 抖店统一消息适配 + 意图识别 + Milvus RAG 双库检索（`ecom_kb_chunks` + `ecom_qa_memory`）+ 4 层证据门控严格拒答防幻觉 + 转人工工单闭环 + Langfuse (`ecom-copilot`) 全链路可观测。
- **企业级 RAG 与多格式文件上传**：支持 PDF（保留 `page_no` / `page_count`）、Word (`.docx`)、Markdown、TXT 解析入库（`POST /api/v1/ingest/kb/file`），实现店铺域 / `GLOBAL` 公共域 / `INTERNAL` 内部域严格隔离（生产库已入库 **41 篇文档 / 283 chunks**，含 20 篇 / 55,726 字企业规章、历年大促复盘与组织通讯录）。
- **经营 Agent 对话总控**：7 个只读运营 Tool（Milvus+PG 混合搜品、爆品评分、断货/滞销/高退货预警、毛利定价测算、订单物流查询、客服质量汇总、**企业内部知识库溯源检索 `search_company_knowledge`**），有界 Tool Calling（最大 4 步）+ 无 LLM 降级直连模式，附带 FastAPI 托管的 5-Tab 轻量单页演示台（`GET /`，支持文件上传、分域检索调试、工单闭环与 Agent 溯源问答）。
- **经营自动化工作流**：提供 `/api/v1/ops/daily-digest`（纯 Python 单遍余弦痛点聚类 + LLM 总结）、`/api/v1/ops/promote-qa`（拒答回流飞轮）、`/api/v1/ops/alerts`；4 个适配 n8n `2.25.7` 的工作流模板已在生产机 n8n (`:8888`) 实网导入并执行通过，配套 Dify OpenAPI 工具描述。

## 实网真 LLM 评测成果（`MiniMax-M3.1-Flash`）

基于 52 条覆盖 6 店商品/政策/查单/高危投诉/幻觉陷阱的实网全量评测（详见 [EVAL_REPORT_2026-12-24.md](./docs/EVAL_REPORT_2026-12-24.md)）：

- **总通过率**：**52 / 52 (100.00%)**
- **幻觉陷阱拒答准确率 (`T01`–`T08`)**：**100.00% (8/8)**
- **AI 自动回复占比**：**63.46%** · **纯 AI 独立闭环率**：**67.31%**
- **首响延迟**：**P50 2.75s / P95 7.57s / Max 7.72s**（全部 `<= 10s`）

## 文档索引

- [项目说明与架构方案](./PROJECT.md)
- [详细技术设计方案](./docs/DESIGN.md)
- [项目进度与里程碑](./PROGRESS.md)
- [Phase 6 闭环验收方案](./docs/PHASE6_PLAN.md)
- [真 LLM 52 用例评测报告（2026-12-24）](./docs/EVAL_REPORT_2026-12-24.md)

## 快速运行与测试（开发机）

```powershell
# 1. 复制配置并按需填写 .env（PG/Redis/Milvus/bge-m3/LLM/Langfuse）
Copy-Item .env.example .env

# 2. 初始化 PG 表结构并写入 6 店沙箱与企业知识库（PG + Milvus 双写）
.venv\Scripts\python.exe -m scripts.init_db
.venv\Scripts\python.exe -m scripts.seed_data
.venv\Scripts\python.exe -m scripts.seed_company_kb
.venv\Scripts\python.exe -m scripts.ingest_files data/company_kb

# 3. 启动服务（打开 http://127.0.0.1:8100 访问 5-Tab Web Demo 演示台）
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8100 --reload

# 4. 代码检查与测试（59 项离线单测 + 5 项实网集成测试）
.venv\Scripts\ruff.exe check app scripts tests
.venv\Scripts\pytest.exe -m "integration or not integration" -v

# 5. 运行 52 用例客服防幻觉实网评测（默认跑完自动清理测试数据）
.venv\Scripts\python.exe -m scripts.eval_cs --output-json docs/eval_report_2026-12-24.json
```

## 工作流模板（`workflows/`）

- **n8n（生产机 `http://192.168.31.174:8888`，已实网导入并验证通过）**：
  1. `workflows/n8n_01_data_ingestion.json`（商品批次入库双写 + 空批次防御 + 失败告警）
  2. `workflows/n8n_02_handoff_kb_flywheel.json`（每日 22:00 人工回复回流 Milvus QA 库）
  3. `workflows/n8n_03_daily_ops_digest.json`（每日 09:00 经营与痛点聚类 Markdown 日报）
  4. `workflows/n8n_04_inventory_alert.json`（每 4 小时库存/退货/工单积压巡检告警）
  - 模板已适配 n8n 2.x（直连 `http://192.168.31.174:8100/api/v1/...`，外部飞书/企微通知节点默认禁用，填入真实 Webhook URL 后启用即可）。
- **Dify（`http://192.168.31.174:80`）**：在「工具 → 自定义工具」导入 `workflows/dify_kb_tool_openapi.yaml`，即可在 Dify 编排中直接调用 Milvus 知识库检索与实时经营概览。

## 生产机上线与部署（`deploy/` & `scripts/deploy.ps1`）

```powershell
# 提交并推送到 GitHub，同时单次 SSH 部署到生产机 (/opt/project-b)
.\scripts\deploy.ps1 -m "feat: release"
```

生产机首次安装 systemd 服务、UFW 防火墙（含 n8n Docker 网桥）与独立 PG 备份定时任务：

```bash
sudo cp /opt/project-b/deploy/ecom-copilot.service /etc/systemd/system/
sudo cp /opt/project-b/deploy/pg-backup-ecom.service /etc/systemd/system/
sudo cp /opt/project-b/deploy/pg-backup-ecom.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ecom-copilot.service pg-backup-ecom.timer
sudo ufw allow from 192.168.31.0/24 to any port 8100 proto tcp
sudo ufw allow from 172.20.0.0/16 to any port 8100 proto tcp comment 'ecom-copilot from n8n'
```
