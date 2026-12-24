# ruff: noqa: E501
"""Idempotent seed script for Dongyang Qujin Trade Co., Ltd. enterprise RAG knowledge base.

Layered isolation strategy:
- shop_id="GLOBAL"   (doc_type="company_profile"): Public company intro & service commitments
  visible to both Smart CS (external buyers) and Ops Agent.
- shop_id="INTERNAL" (doc_type="company_policy" | "campaign_plan" | "staff_directory"):
  Internal regulations, historical campaign plans/retrospectives, and org/staff directory.
  Strictly isolated from buyer-facing Smart CS; searchable by Ops Agent and /api/v1/kb/search.

Usage:
    python -m scripts.seed_company_kb
    python -m scripts.seed_company_kb --force
"""

import argparse
import asyncio
import logging
from typing import Any

from app.core.config import get_settings
from app.core.container import AppContainer
from app.core.logging import setup_logging
from app.services.ingest import IngestService, KBDocumentIngestItem

logger = logging.getLogger(__name__)

COMPANY_KB_DOCS_SEED: list[dict[str, Any]] = [
    # =========================================================================
    # 1. 公司公开简介 (GLOBAL — 买家客服与内部运营均可检索)
    # =========================================================================
    {
        "doc_id": "company_profile_public",
        "shop_id": "GLOBAL",
        "doc_type": "company_profile",
        "title": "东阳渠锦贸易有限公司对外简介与服务承诺",
        "content": (
            "## 公司概况\n"
            "东阳渠锦贸易有限公司（简称「渠锦贸易」）成立于2021年4月，总部位于浙江省金华市东阳市白云街道电商产业园，"
            "依托东阳—义乌服饰与日用百货供应链集群，专注直播电商与货架电商双轮驱动的新消费零售业务。\n\n"
            "## 旗下店铺矩阵\n"
            "公司目前在快手电商与抖音电商双平台自营 6 家核心店铺：\n"
            "1. 快手店铺：星辰潮流男装（ks_apparel_01）、轻奢韩系女装（ks_apparel_02）、居美实用百货（ks_general_01）；\n"
            "2. 抖店店铺：素雅通勤女装（dy_apparel_01）、跃动户外运动精选（dy_apparel_02）、极简生活收纳（dy_general_01）。\n\n"
            "## 供应链与发货保障\n"
            "公司在东阳白云街道设有 2,800 平方米自营现货主仓，并与义乌协作云仓联动，常规现货 48 小时内发出（百货类 24 小时内发出）。"
            "所有在售商品均经过入仓质检与吊牌核验，支持平台官方 7 天无理由退换货与正价商品运费险保障。\n\n"
            "## 商务合作与官方渠道\n"
            "如需品牌联名、达人带货分销或企业团购合作，请联系公司商务合作邮箱 bd@qujin-trade.example.com "
            "或在各店铺官方客服窗口留言「商务合作」，工作日 24 小时内由专人对接。"
        ),
    },
    # =========================================================================
    # 2. 公司内部规章制度 (INTERNAL — 仅内部运营 Agent 与知识库检索可见)
    # =========================================================================
    {
        "doc_id": "internal_policy_hr_attendance",
        "shop_id": "INTERNAL",
        "doc_type": "company_policy",
        "title": "东阳渠锦贸易有限公司考勤、休假与日常办公管理制度",
        "content": (
            "## 工作时间与排班规范\n"
            "1. 职能与运营岗（总经办、运营部、供应链、财务人事）：实行大小周或双休弹性工时，标准出勤时间为 09:00-18:00（午休 12:00-13:30）。\n"
            "2. 客服与直播运营岗：实行早晚轮班制，早班 08:30-17:00，晚班 15:30-24:00；618/双十一等大促核心日实行全员保底排班，加班时长可在大促结束后 30 日内按 1:1 申请调休或按国家标准结算加班费。\n"
            "3. 考勤打卡：统一使用钉钉打卡，月度允许累计 3 次 10 分钟以内弹性迟到；单次迟到超过 30 分钟或未请假缺勤按旷工半日处理。\n\n"
            "## 休假与审批流程\n"
            "1. 年假：入职满 1 年享 5 天带薪年假，满 3 年享 7 天，需提前 3 个工作日发起钉钉申请。\n"
            "2. 病假/事假：1 天以内由直属主管审批；2-3 天需部门总监审批；3 天以上需总经理终审。病假需附二级及以上医院就诊证明。\n"
            "3. 婚假、产假、陪产假及丧假严格按浙江省及国家劳动法规执行。\n\n"
            "## 信息安全与电商合规红线\n"
            "1. 严禁任何员工私自导出、截屏或外泄买家手机号、收货地址、订单明细及公司毛利成本数据。\n"
            "2. 严禁客服或运营人员诱导买家脱离快手/抖音平台进行微信转账、私下收款或返现刷单。\n"
            "3. 严禁将内部知识库（INTERNAL 域）、财务报表及员工通讯录同步至外部公共群聊。"
        ),
    },
    {
        "doc_id": "internal_policy_finance_reimbursement",
        "shop_id": "INTERNAL",
        "doc_type": "company_policy",
        "title": "东阳渠锦贸易有限公司财务报销、采购审批与绩效薪酬制度",
        "content": (
            "## 费用审批权限分级\n"
            "1. 单笔 2,000 元及以下（日常耗材、样品采购、小额快递费）：由部门负责人审批通过即可。\n"
            "2. 单笔 2,001 元至 10,000 元（达人寄样费、千川/磁力金牛日常投流充值、常规补货）：需运营总监周明轩复核审批。\n"
            "3. 单笔 10,000 元以上（大促专项备货、大额投流预算、设备采购及年度合同）：须经财务经理宋丽华复核并由总经理林致远终审。\n\n"
            "## 报销标准与打款周期\n"
            "1. 差旅标准：省内（杭州/义乌/宁波等）出差住宿上限 350 元/晚，省外一线城市上限 500 元/晚，餐补 80 元/天；高铁二等座实报实销。\n"
            "2. 报销节点：每月 5 日 18:00 前在钉钉提交上月完整电子发票与审批单，财务部审核无误后于每月 15 日统一打款至工资卡（遇节假日顺延）。\n\n"
            "## 薪酬发放与部门绩效考核\n"
            "1. 工资发放日为每月 10 日（核算上月全月薪资及绩效奖金）。\n"
            "2. 运营部绩效：净 GMV 达成率（40%）+ 店铺综合毛利率（30%）+ 30 日退货率控制（20%）+ 库存周转健康度（10%）。\n"
            "3. 客服部绩效：3 分钟首响达成率（30%）+ 买家满意度（30%）+ AI 协同闭环与知识库反哺贡献（25%）+ 零违规承诺（15%）。\n"
            "4. 仓储部绩效：48 小时按时揽收率（50%）+ 错发漏发率低于 0.2%（30%）+ 退货入库质检时效（20%）。"
        ),
    },
    {
        "doc_id": "internal_policy_cs_sop",
        "shop_id": "INTERNAL",
        "doc_type": "company_policy",
        "title": "东阳渠锦贸易有限公司智能客服与人工协同 SOP（V2.3）",
        "content": (
            "## 人机协同分工边界\n"
            "公司部署了 ecom-copilot 智能客服系统，结合意图识别、Milvus RAG 知识检索与 4 层防幻觉门控，处理约 65% 以上的高频标准咨询"
            "（尺码推荐、面料成分、通用发货/退换货政策、实时物流查询）。人工客服聚焦复杂售后、情绪安抚与高客单转化。\n\n"
            "## 强制转人工红线（严禁 AI 擅自承诺）\n"
            "遇到以下 5 类场景必须立即转人工工单处理：\n"
            "1. 商品破损、发错货、漏发少件或疑似质量瑕疵；\n"
            "2. 买家明确提及差评、315 投诉、平台举报或情绪激动；\n"
            "3. 要求人工改价、额外大额折扣或私下返现；\n"
            "4. 已发货包裹拦截或修改收货地址；\n"
            "5. 知识库无明确依据或检索置信度低于阈值（CS_KB_THRESHOLD=0.58 / CS_CONFIDENCE_THRESHOLD=0.75）。\n\n"
            "## 售后小额赔付授权额度\n"
            "1. 一线人工客服：单笔 15 元以内（如轻微线头/包装压痕小额补偿）可直接审批；\n"
            "2. 客服主管沈晓彤：单笔 16-50 元赔付或特殊运费补贴审批；\n"
            "3. 单笔超过 50 元或涉及批量质量客诉：须升级运营总监与供应链主管联合复核。\n\n"
            "## 知识库每日飞轮维护\n"
            "每日 21:00 由 n8n 自动汇总当日高频拒答问题并生成经营日报；客服主管每周二、五审核已解决人工工单，"
            "将优质标准问答一键晋升至 Milvus 历史问答库（ecom_qa_memory），持续提升纯 AI 独立闭环解决率。"
        ),
    },
    # =========================================================================
    # 3. 历年活动方案与复盘 (INTERNAL — 仅内部运营 Agent 与知识库检索可见)
    # =========================================================================
    {
        "doc_id": "internal_campaign_2024_618",
        "shop_id": "INTERNAL",
        "doc_type": "campaign_plan",
        "title": "2024年618年中大促活动方案与复盘报告",
        "content": (
            "## 活动概况与货盘策略\n"
            "活动周期：2024年5月20日至6月20日，覆盖快手与抖店全部 6 家店铺。预算总投流 38 万元（千川 22 万 + 磁力金牛 16 万）。\n"
            "主打引流款：居美实用百货磁吸折叠收纳箱（组合装满减）、极简生活收纳免打孔太空铝置物架；\n"
            "主打利润款：星辰潮流男装重磅纯棉款与复古牛仔裤、跃动户外速干四面弹登山裤。\n\n"
            "## 核心玩法与定价机制\n"
            "1. 平台跨店满 200 减 30，叠加店铺满 199 减 15 会员券；\n"
            "2. 直播间每整点发放 200 份 5 元无门槛福袋券拉升停留时长；\n"
            "3. 百货店铺推出「买二送一替换布/收纳挂钩」提升客单价。\n\n"
            "## 实际战绩与关键指标\n"
            "6 店累计实现支付 GMV 412 万元（同比 2023 年增长 38.2%），综合毛利率 39.6%，整体退货率 18.4%（百货类仅 6.8%，女装类 23.1%）。\n\n"
            "## 复盘教训与改进项\n"
            "1. 备货不足：跃动户外速干裤与磁吸收纳箱在大促第 12 天断货 4 天，预估损失 GMV 约 35 万元；后续需建立库存预警巡检机制。\n"
            "2. 客服瓶颈：峰值日咨询量达 1,620 次，纯人工平均首次响应时间拉长至 4 分 15 秒，询单转化率下降 3.2%；"
            "该痛点直接促成公司在 2024 年下半年立项上线智能客服与自动化工作流项目。"
        ),
    },
    {
        "doc_id": "internal_campaign_2024_1111",
        "shop_id": "INTERNAL",
        "doc_type": "campaign_plan",
        "title": "2024年双十一大促全案与AI客服首战复盘",
        "content": (
            "## 活动节奏与增长策略\n"
            "活动周期：2024年10月14日（抢先购预售）至11月11日，总目标 GMV 600 万元，实际投流预算 62 万元。\n"
            "核心打法：提前 10 天启动短视频测款与达人切片分销（签约 45 名腰部穿搭与居家达人）；"
            "主打秋冬高客单爆品：跃动户外三合一防风防水冲锋衣（DY-O-001，269元）、轻奢韩系双面呢大衣、星辰380g重磅连帽卫衣（KS-M-001）。\n\n"
            "## 核心战绩与AI客服表现\n"
            "1. 销售成绩：6 店累计实现支付 GMV 685 万元（达成率 114.2%），其中跃动户外三合一冲锋衣单品售出 7,800+ 件，成为年度头号爆品。\n"
            "2. AI 客服首战表现：双十一单日峰值买家咨询达 2,480 次，新上线的智能客服系统承接了 64.2% 的自动回复，首次响应时间从分钟级压缩至 11.4 秒，人工客服零通宵加班。\n\n"
            "## 复盘问题与优化沉淀\n"
            "1. 女装退货率偏高：轻奢韩系女装双面呢大衣退货率达 24.5%，主因是买家对版型宽松度与干洗要求预期不足；复盘后在知识库强制要求尺码表整块召回并前置洗涤提醒。\n"
            "2. 日报效率低：大促期间运营每日需手工整理 6 店销量、退货与断货表耗时 1.5 小时，决定在 2025 年全面推行 n8n 每日经营日报自动化。"
        ),
    },
    {
        "doc_id": "internal_campaign_2025_annual_plan",
        "shop_id": "INTERNAL",
        "doc_type": "campaign_plan",
        "title": "2025年全年核心营销节奏与双十一升级方案",
        "content": (
            "## 全年四大核心战役规划\n"
            "1. 38 女王节（3月1日-3月8日）：主推素雅通勤女装棉麻衬衫与轻奢韩系针织开衫，目标 GMV 220 万元；\n"
            "2. 618 年中大促（5月18日-6月20日）：主推户外速干裤、男装纯棉基础款与厨房/居家收纳组合装，目标 GMV 520 万元；\n"
            "3. 99 换季上新（9月5日-9月15日）：提前测款秋冬卫衣、毛衣与冲锋衣，锁定东阳/义乌工厂核心面料产能；\n"
            "4. 双十一与双十二年终大促（10月15日-12月12日）：冲刺 6 店累计 GMV 850 万元，综合毛利率目标提升至 42% 以上。\n\n"
            "## 2025年双十一升级动作\n"
            "1. 货盘升级：增加高复购、低退货率家居百货占比至 35%（重点推 316 保温杯、免手洗拖把、太空铝置物架），对冲服饰退货损耗；\n"
            "2. 价格与利润保护：所有大促调价方案须先通过运营 Agent 的 `simulate_pricing_margin` 测算退货损耗后净毛利，严禁跌破盈亏平衡价；\n"
            "3. 智能化目标：依托 Milvus 知识库实时同步与问答飞轮，力争全年 AI 自动回复率稳定在 67% 以上、纯 AI 独立闭环解决率达到 45% 以上、首次响应稳定在 10 秒内。"
        ),
    },
    # =========================================================================
    # 4. 公司组织架构与人员信息 (INTERNAL — 仅内部运营 Agent 与知识库检索可见)
    # =========================================================================
    {
        "doc_id": "internal_staff_org_directory",
        "shop_id": "INTERNAL",
        "doc_type": "staff_directory",
        "title": "东阳渠锦贸易有限公司组织架构与核心人员岗位通讯录（模拟数据）",
        "content": (
            "## 组织架构概览\n"
            "东阳渠锦贸易有限公司现设 5 大核心部门，在职团队约 32 人（办公主址：浙江省东阳市白云街道电商产业园 B 栋 4 楼）：\n"
            "1. 总经办（公司战略、大额财务与合作终审）；\n"
            "2. 电商运营部（下设快手运营组、抖店运营组、视觉与直播编导组）；\n"
            "3. 商品供应链与仓储部（东阳/义乌源头工厂采购、质检与白云主仓发货）；\n"
            "4. 智能客服与售后部（一线客服轮班、复杂售后仲裁、AI 知识库维护）；\n"
            "5. 综合财务人事部（财务核算、报销打款、招聘考勤与行政）。\n\n"
            "## 管理层与运营部核心人员\n"
            "- 林致远（工号 QJ-001）| 总经办 / 总经理 | 统筹公司战略规划、年度经营目标及 10,000 元以上大额审批 | 邮箱 lin.zhiyuan@qujin-trade.example.com | 内线 8001\n"
            "- 周明轩（工号 QJ-002）| 电商运营部 / 运营总监 | 统筹 6 家快手/抖店店铺 GMV、大促节奏与 2,001-10,000 元投流/备货审批 | 邮箱 zhou.mingxuan@qujin-trade.example.com | 内线 8101\n"
            "- 陈思涵（工号 QJ-003）| 电商运营部 / 快手运营组长 | 负责快手 3 店日常运营（ks_apparel_01 星辰潮流男装、ks_apparel_02 轻奢韩系女装、ks_general_01 居美实用百货）及磁力金牛投放 | 邮箱 chen.sihan@qujin-trade.example.com | 内线 8102\n"
            "- 陆嘉豪（工号 QJ-004）| 电商运营部 / 抖店运营组长 | 负责抖店 3 店日常运营（dy_apparel_01 素雅通勤女装、dy_apparel_02 跃动户外运动精选、dy_general_01 极简生活收纳）及千川投放 | 邮箱 lu.jiahao@qujin-trade.example.com | 内线 8103\n"
            "- 许若琳（工号 QJ-005）| 电商运营部 / 资深选品与定价专员 | 负责爆品数据分析、竞品比价、大促毛利测算与新品上新节奏 | 邮箱 xu.ruolin@qujin-trade.example.com | 内线 8105\n"
            "- 何宇辰（工号 QJ-012）| 电商运营部 / 短视频与直播编导 | 负责爆品测款短视频脚本、达人切片分销对接与直播间话术统筹 | 邮箱 he.yuchen@qujin-trade.example.com | 内线 8108\n\n"
            "## 供应链、仓储与客服技术团队\n"
            "- 赵建国（工号 QJ-006）| 商品供应链与仓储部 / 供应链采购主管 | 负责东阳及义乌合作工厂排产、面料品控与断货款紧急补单 | 邮箱 zhao.jianguo@qujin-trade.example.com | 内线 8201\n"
            "- 王志强（工号 QJ-007）| 商品供应链与仓储部 / 仓储物流主管 | 负责东阳白云主仓（2800㎡）日常打单发货、库存盘点及中通/圆通/极兔/韵达快递结算 | 邮箱 wang.zhiqiang@qujin-trade.example.com | 内线 8202\n"
            "- 沈晓彤（工号 QJ-008）| 智能客服与售后部 / 客服与售后主管 | 负责客服早晚班排班、50 元以内售后赔付审批、复杂纠纷处理及每周 AI 知识库问答晋升审核 | 邮箱 shen.xiaotong@qujin-trade.example.com | 内线 8301\n"
            "- 顾言（工号 QJ-009）| 智能客服与售后部 / AI 与自动化工程师 | 负责 ecom-copilot 智能客服引擎、Milvus 向量知识库、Langfuse 监控及 n8n/Dify 自动化工作流运维 | 邮箱 gu.yan@qujin-trade.example.com | 内线 8302\n\n"
            "## 综合财务与人事行政团队\n"
            "- 宋丽华（工号 QJ-010）| 综合财务人事部 / 财务经理 | 负责全公司账务核算、平台对账、月度报销审核（每月15日打款）及发票税务管理 | 邮箱 song.lihua@qujin-trade.example.com | 内线 8401\n"
            "- 唐宁（工号 QJ-011）| 综合财务人事部 / 人事行政专员 | 负责员工入离职办理、钉钉考勤休假统计、月度薪资核算（每月10日发薪）及办公行政采购 | 邮箱 tang.ning@qujin-trade.example.com | 内线 8402"
        ),
    },
]


async def run_seed_company_kb(*, force_sync: bool = False) -> dict[str, Any]:
    settings = get_settings()
    setup_logging(settings.log_level)
    container = AppContainer.from_settings(settings)

    try:
        collections = await container.milvus.ensure_collections()
        logger.info("Milvus collections ready: %s", collections)

        ingest = IngestService(container)
        items = [KBDocumentIngestItem(**d) for d in COMPANY_KB_DOCS_SEED]
        res = await ingest.ingest_kb_documents(items, force_sync=force_sync)
        logger.info(
            "Company KB ingested: total=%s synced=%s skipped=%s failed=%s",
            res["total"],
            res["synced"],
            res["skipped"],
            res["failed"],
        )
        return res
    finally:
        await container.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed Dongyang Qujin Trade Co., Ltd. enterprise RAG knowledge base into PG + Milvus."
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force re-embedding and Milvus re-sync even when content_hash is unchanged.",
    )
    args = parser.parse_args()
    asyncio.run(run_seed_company_kb(force_sync=args.force))


if __name__ == "__main__":
    main()
