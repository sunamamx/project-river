# 智能客服与经营自动化工作流（Project B）

面向电商多店铺（快手 / 抖店服饰与小百货场景）的智能客服、经营 Agent 对话总控与自动化工作流系统。

## 核心能力

- **智能客服引擎**：快手 / 抖店统一消息适配 + 意图识别 + Milvus RAG 知识检索 + 证据门控严格拒答防幻觉 + 转人工工单闭环 + Langfuse 全链路可观测。
- **经营 Agent 对话总控**：沉淀选品（含 Milvus 语义选品 + PG 结构化过滤）、定价、库存与查单标准工具集，支持对话式经营决策。
- **经营自动化工作流**：基于 n8n / Dify 编排统一数据入库（PG + Milvus 双写一致）、拒答回流飞轮、爆品分析与经营日报痛点语义聚类。

## 文档索引

- [项目说明与架构方案](./PROJECT.md)
- [项目进度与里程碑](./PROGRESS.md)

## 提交与部署

```powershell
# 提交并推送到 GitHub，同时单次 SSH 部署到生产机 (/opt/project-b)
.\scripts\deploy.ps1 -m "feat: your commit message"

# 依赖有变动时附带 -InstallDeps
.\scripts\deploy.ps1 -m "feat: add deps" -InstallDeps

# 仅提交推送 / 仅部署服务器
.\scripts\deploy.ps1 -m "docs: update" -SkipDeploy
.\scripts\deploy.ps1 -SkipCommit
```
