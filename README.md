# 智能客服与经营自动化工作流（Ecom-Copilot / Project B）

面向电商多店铺（快手 / 抖店 6 家服饰与小百货店铺沙箱）的智能客服、经营 Agent 对话总控与自动化工作流系统。

## 核心能力

- **智能客服引擎**：快手 / 抖店统一消息适配 + 意图识别 + Milvus RAG 双库检索（`ecom_kb_chunks` + `ecom_qa_memory`）+ 4 层证据门控严格拒答防幻觉 + 转人工工单闭环 + Langfuse 全链路可观测。
- **经营 Agent 对话总控**：6 个只读运营 Tool（Milvus+PG 混合搜品、爆品评分、断货/滞销/高退货预警、毛利定价测算、订单物流查询、客服质量汇总），有界 Tool Calling（最大 4 步）+ 无 LLM 降级直连模式，并附带 FastAPI 托管的轻量单页演示台（`GET /`）。
- **经营自动化工作流**：提供 `/api/v1/ops/daily-digest`（含纯 Python 单遍余弦痛点聚类）、`/api/v1/ops/promote-qa`（拒答回流飞轮）、`/api/v1/ops/alerts`，配套 4 个可导入 n8n 模板与 Dify OpenAPI 工具描述。

## 文档索引

- [项目说明与架构方案](./PROJECT.md)
- [详细技术设计方案](./docs/DESIGN.md)
- [项目进度与里程碑](./PROGRESS.md)

## 快速运行与测试（开发机）

```powershell
# 1. 复制配置并按需填写 .env（PG/Redis/Milvus/bge-m3/LLM）
Copy-Item .env.example .env

# 2. 初始化 PG 表结构并写入 6 店沙箱种子数据（PG + Milvus 双写）
.venv\Scripts\python.exe -m scripts.init_db
.venv\Scripts\python.exe -m scripts.seed_data

# 3. 启动服务（打开 http://127.0.0.1:8100 访问 Web Demo 演示台）
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8100 --reload

# 4. 代码检查与测试（离线单测 + 实网集成测试）
.venv\Scripts\ruff.exe check app scripts tests
.venv\Scripts\pytest.exe -m "integration or not integration" -v

# 5. 运行 52 用例客服防幻觉离线评测（默认跑完自动清理测试数据）
.venv\Scripts\python.exe -m scripts.eval_cs
```

## 工作流模板导入（`workflows/`）

- **n8n（`http://192.168.31.174:8888`）**：在 n8n 界面依次导入：
  1. `workflows/n8n_01_data_ingestion.json`（商品批次入库双写 + 失败告警）
  2. `workflows/n8n_02_handoff_kb_flywheel.json`（每日 22:00 人工回复回流 Milvus QA 库）
  3. `workflows/n8n_03_daily_ops_digest.json`（每日 09:00 经营与痛点聚类 Markdown 日报）
  4. `workflows/n8n_04_inventory_alert.json`（每 4 小时库存/退货/工单积压巡检告警）
  - 并在 n8n 环境变量中配置 `ECOM_API_BASE=http://192.168.31.174:8100` 与 `NOTIFY_WEBHOOK_URL`。
- **Dify（`http://192.168.31.174:80`）**：在「工具 → 自定义工具」导入 `workflows/dify_kb_tool_openapi.yaml`，即可在 Dify 编排中直接调用 Milvus 知识库检索与实时经营概览。

## 生产机上线与部署（`deploy/` & `scripts/deploy.ps1`）

```powershell
# 提交并推送到 GitHub，同时单次 SSH 部署到生产机 (/opt/project-b)
.\scripts\deploy.ps1 -m "feat: release phase 1-5" -InstallDeps
```

生产机首次安装 systemd 服务与独立 PG 备份定时任务（不碰现网 `dialogue_gateway` 与 `pg-backup.timer`）：

```bash
sudo cp /opt/project-b/deploy/ecom-copilot.service /etc/systemd/system/
sudo cp /opt/project-b/deploy/pg-backup-ecom.service /etc/systemd/system/
sudo cp /opt/project-b/deploy/pg-backup-ecom.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ecom-copilot.service pg-backup-ecom.timer
sudo ufw allow from 192.168.31.0/24 to any port 8100 proto tcp
```
