# ruff: noqa: E501
"""Seed 6 realistic Kuaishou / Douyin shops, products, orders, and KB docs (PG + Milvus).

Idempotent: safe to re-run without duplicating rows or re-embedding unchanged docs.
Usage:
    python -m scripts.seed_data
    python -m scripts.seed_data --force-sync
"""

import argparse
import asyncio
import logging
from decimal import Decimal
from typing import Any

from app.core.config import get_settings
from app.core.container import AppContainer
from app.core.logging import setup_logging
from app.db.models import Base, Shop
from app.services.ingest import (
    IngestService,
    KBDocumentIngestItem,
    OrderIngestItem,
    ProductIngestItem,
)

logger = logging.getLogger(__name__)

SHOPS_SEED: list[dict[str, Any]] = [
    {
        "shop_id": "ks_apparel_01",
        "name": "星辰潮流男装旗舰店",
        "platform": "kuaishou",
        "category": "apparel",
        "config_json": {
            "ship_hours": 48,
            "default_carrier": "中通快递",
            "freight_insurance": True,
            "working_hours": "09:00-23:00",
        },
    },
    {
        "shop_id": "ks_apparel_02",
        "name": "轻奢女装甄选馆",
        "platform": "kuaishou",
        "category": "apparel",
        "config_json": {
            "ship_hours": 48,
            "default_carrier": "圆通快递",
            "freight_insurance": True,
            "working_hours": "09:00-23:30",
        },
    },
    {
        "shop_id": "ks_general_01",
        "name": "居家好物百货铺",
        "platform": "kuaishou",
        "category": "general",
        "config_json": {
            "ship_hours": 24,
            "default_carrier": "极兔速递",
            "freight_insurance": True,
            "working_hours": "08:30-22:30",
        },
    },
    {
        "shop_id": "dy_apparel_01",
        "name": "森系休闲服饰专营店",
        "platform": "douyin",
        "category": "apparel",
        "config_json": {
            "ship_hours": 48,
            "default_carrier": "中通快递",
            "freight_insurance": True,
            "working_hours": "09:00-23:00",
        },
    },
    {
        "shop_id": "dy_apparel_02",
        "name": "跃动户外运动精选",
        "platform": "douyin",
        "category": "apparel",
        "config_json": {
            "ship_hours": 48,
            "default_carrier": "顺丰/中通随机",
            "freight_insurance": True,
            "working_hours": "09:00-23:00",
        },
    },
    {
        "shop_id": "dy_general_01",
        "name": "极简收纳生活馆",
        "platform": "douyin",
        "category": "general",
        "config_json": {
            "ship_hours": 24,
            "default_carrier": "韵达快递",
            "freight_insurance": True,
            "working_hours": "09:00-22:00",
        },
    },
]

PRODUCTS_SEED: list[dict[str, Any]] = [
    # --- ks_apparel_01 (快手男装) ---
    {
        "product_id": "KS-M-001",
        "shop_id": "ks_apparel_01",
        "sku_code": "XCM-HD-380",
        "title": "重磅380g纯棉连帽卫衣（宽松落肩版）",
        "category": "卫衣",
        "price": Decimal("129.00"),
        "cost": Decimal("54.00"),
        "stock": 22,  # 低库存热销款 -> 断货预警测试
        "sales_7d": 340,
        "return_rate_30d": Decimal("0.1120"),
        "status": "low_stock",
        "selling_points": "380g高克重精梳纯棉，不起球不变形；微落肩oversize剪裁遮肉显瘦；双层立体帽型不塌陷，秋冬内搭单穿皆宜。",
        "specs_json": {
            "fabric": "100%精梳纯棉（380g重磅毛圈，无加绒款）",
            "fit": "宽松落肩版型，微偏大",
            "colors": ["炭黑色", "燕麦灰", "藏青色", "雾霾蓝"],
            "size_chart": [
                {"尺码": "M", "建议身高": "165-172cm", "建议体重": "100-125斤", "衣长": "69cm", "胸围": "116cm"},
                {"尺码": "L", "建议身高": "170-178cm", "建议体重": "125-145斤", "衣长": "71cm", "胸围": "120cm"},
                {"尺码": "XL", "建议身高": "175-183cm", "建议体重": "145-165斤", "衣长": "73cm", "胸围": "124cm"},
                {"尺码": "2XL", "建议身高": "180-188cm", "建议体重": "165-190斤", "衣长": "75cm", "胸围": "128cm"},
            ],
            "size_tip": "本身偏宽松，日常合身按建议体重选即可；喜欢特别宽松嘻哈风可拍大一码。",
            "care": "建议30度以下冷水机洗或手洗，深浅色分开洗涤，平铺晾干避免暴晒。",
        },
    },
    {
        "product_id": "KS-M-002",
        "shop_id": "ks_apparel_01",
        "sku_code": "XCM-JN-009",
        "title": "复古水洗直筒阔腿牛仔裤（男款四季）",
        "category": "牛仔裤",
        "price": Decimal("149.00"),
        "cost": Decimal("62.00"),
        "stock": 185,
        "sales_7d": 195,
        "return_rate_30d": Decimal("0.2350"),  # 高退货率预警测试
        "status": "on_sale",
        "selling_points": "12盎司挺括牛仔布，复古怀旧水洗工艺；高腰直筒修饰腿型，四季实穿耐造。",
        "specs_json": {
            "fabric": "85%棉 + 15%聚酯纤维（无弹力挺括牛仔布）",
            "fit": "直筒微阔腿，腰围偏标准",
            "colors": ["复古浅蓝", "怀旧中蓝", "水洗黑灰"],
            "size_chart": [
                {"尺码": "29(M)", "腰围": "74cm", "建议体重": "105-120斤", "裤长": "101cm"},
                {"尺码": "30(L)", "腰围": "77cm", "建议体重": "120-135斤", "裤长": "102cm"},
                {"尺码": "32(XL)", "腰围": "82cm", "建议体重": "135-150斤", "裤长": "104cm"},
                {"尺码": "34(2XL)", "腰围": "87cm", "建议体重": "150-170斤", "裤长": "105cm"},
            ],
            "size_tip": "无弹力面料，肚子偏胖或大腿粗建议拍大一码。",
            "care": "首次洗涤建议翻面冷水轻柔洗，轻微浮色属牛仔正常工艺现象。",
        },
    },
    {
        "product_id": "KS-M-003",
        "shop_id": "ks_apparel_01",
        "sku_code": "XCM-JK-204",
        "title": "防风立领工装夹克外套（薄夹棉）",
        "category": "外套",
        "price": Decimal("199.00"),
        "cost": Decimal("88.00"),
        "stock": 260,
        "sales_7d": 4,  # 高库存滞销测试
        "return_rate_30d": Decimal("0.0950"),
        "status": "on_sale",
        "selling_points": "防风防泼水高密锦纶面料，内里轻薄夹棉保暖不臃肿，多口袋实用工装设计。",
        "specs_json": {
            "fabric": "外层100%锦纶防泼水，里料100%聚酯纤维夹棉",
            "fit": "标准合身微宽松",
            "colors": ["军绿色", "卡其色", "曜石黑"],
            "size_chart": [
                {"尺码": "L", "建议身高": "168-175cm", "建议体重": "120-140斤"},
                {"尺码": "XL", "建议身高": "173-180cm", "建议体重": "140-160斤"},
                {"尺码": "2XL", "建议身高": "178-186cm", "建议体重": "160-180斤"},
            ],
            "care": "不可干洗、不可漂白，湿布擦拭或轻柔机洗。",
        },
    },
    # --- ks_apparel_02 (快手女装) ---
    {
        "product_id": "KS-W-001",
        "shop_id": "ks_apparel_02",
        "sku_code": "QSW-KN-101",
        "title": "法式温柔软糯坑条针织打底衫",
        "category": "针织衫",
        "price": Decimal("89.00"),
        "cost": Decimal("33.00"),
        "stock": 18,  # 断货预警
        "sales_7d": 410,
        "return_rate_30d": Decimal("0.1280"),
        "status": "low_stock",
        "selling_points": "亲肤包芯纱软糯不扎人，竖坑条视觉显瘦，半高领修饰脖颈线条，单穿叠穿大衣都很高级。",
        "specs_json": {
            "fabric": "50%粘纤 + 28%聚酯纤维 + 22%锦纶（高弹亲肤包芯纱）",
            "fit": "修身弹力版型",
            "colors": ["奶杏色", "摩卡棕", "经典黑", "酒红色"],
            "size_chart": [
                {"尺码": "S", "建议体重": "80-98斤", "衣长": "55cm"},
                {"尺码": "M", "建议体重": "98-112斤", "衣长": "56cm"},
                {"尺码": "L", "建议体重": "112-128斤", "衣长": "58cm"},
                {"尺码": "XL", "建议体重": "128-145斤", "衣长": "59cm"},
            ],
            "size_tip": "弹力很大，喜欢修身按正常码，介意紧身可拍大一码。",
            "care": "建议装洗衣袋轻柔机洗或冷水手洗，勿挂晒以防拉长变形。",
        },
    },
    {
        "product_id": "KS-W-002",
        "shop_id": "ks_apparel_02",
        "sku_code": "QSW-SK-205",
        "title": "高腰A字垂感西装阔腿拖地裤（小个子/常规可选）",
        "category": "女裤",
        "price": Decimal("119.00"),
        "cost": Decimal("46.00"),
        "stock": 140,
        "sales_7d": 265,
        "return_rate_30d": Decimal("0.1620"),
        "status": "on_sale",
        "selling_points": "高垂感抗皱西装面料，双褶高腰拉长腿部比例，特设小个子版与常规版裤长可选。",
        "specs_json": {
            "fabric": "92%聚酯纤维 + 8%氨纶（免烫垂感西装料）",
            "fit": "高腰直筒阔腿",
            "colors": ["燕麦奶白", "深炭灰", "曜石黑"],
            "size_chart": [
                {"尺码": "S", "腰围": "64cm", "建议体重": "85-98斤", "小个子裤长": "96cm", "常规裤长": "102cm"},
                {"尺码": "M", "腰围": "68cm", "建议体重": "98-110斤", "小个子裤长": "97cm", "常规裤长": "103cm"},
                {"尺码": "L", "腰围": "72cm", "建议体重": "110-124斤", "小个子裤长": "98cm", "常规裤长": "104cm"},
                {"尺码": "XL", "腰围": "76cm", "建议体重": "124-138斤", "小个子裤长": "99cm", "常规裤长": "105cm"},
            ],
            "size_tip": "身高158cm及以下建议选小个子版，160cm以上选常规版。",
            "care": "常规机洗，悬挂晾干基本免熨烫。",
        },
    },
    {
        "product_id": "KS-W-003",
        "shop_id": "ks_apparel_02",
        "sku_code": "QSW-CT-309",
        "title": "双面呢中长款羊毛混纺大衣",
        "category": "大衣",
        "price": Decimal("359.00"),
        "cost": Decimal("178.00"),
        "stock": 75,
        "sales_7d": 88,
        "return_rate_30d": Decimal("0.2480"),  # 高退货率预警
        "status": "on_sale",
        "selling_points": "50%绵羊毛混纺双面呢，轻盈保暖挺括有型，附赠同色系腰带可系带可敞穿。",
        "specs_json": {
            "fabric": "50%绵羊毛 + 50%聚酯纤维",
            "fit": "直筒H版型",
            "colors": ["驼色", "经典黑", "奶咖色"],
            "size_chart": [
                {"尺码": "S", "建议身高": "155-163cm", "建议体重": "85-105斤"},
                {"尺码": "M", "建议身高": "160-168cm", "建议体重": "105-120斤"},
                {"尺码": "L", "建议身高": "165-173cm", "建议体重": "120-138斤"},
            ],
            "care": "请送专业干洗店干洗，切勿水洗机洗以防缩水变形。",
        },
    },
    # --- ks_general_01 (快手百货) ---
    {
        "product_id": "KS-G-001",
        "shop_id": "ks_general_01",
        "sku_code": "JJB-BX-01",
        "title": "加厚可折叠磁吸前开式收纳箱（60L特大号3只装）",
        "category": "家居收纳",
        "price": Decimal("79.90"),
        "cost": Decimal("34.50"),
        "stock": 310,
        "sales_7d": 520,
        "return_rate_30d": Decimal("0.0420"),
        "status": "on_sale",
        "selling_points": "食品级加厚PP材质无异味，顶部+正面双开门磁吸设计，底部带静音万向滑轮，不用时3秒折叠省空间。",
        "specs_json": {
            "fabric": "环保全新加厚PP + HIPS透明面板",
            "dimensions": "单只展开 52×36×31cm（约60L），折叠后厚度仅7cm，承重约40kg",
            "colors": ["奶油白茶色门", "纯白透明门"],
            "package_contents": "60L收纳箱×3、底轮×12（4个带刹车）、中文安装说明书×1",
            "care": "湿布擦拭即可，避免靠近明火高温。",
        },
    },
    {
        "product_id": "KS-G-002",
        "shop_id": "ks_general_01",
        "sku_code": "JJB-MG-02",
        "title": "316不锈钢真空保温杯（500ml车载便携款）",
        "category": "水杯餐具",
        "price": Decimal("49.90"),
        "cost": Decimal("19.00"),
        "stock": 25,  # 断货预警
        "sales_7d": 290,
        "return_rate_30d": Decimal("0.0310"),
        "status": "low_stock",
        "selling_points": "母婴级316不锈钢内胆耐酸碱可泡茶咖啡，6小时长效保温≥68℃，一键弹盖防漏锁扣，适配多数车载杯架。",
        "specs_json": {
            "fabric": "内胆SUS316不锈钢，外壳304不锈钢，硅胶密封圈",
            "dimensions": "容量500ml，杯高22.5cm，杯底直径6.5cm，净重约260g",
            "colors": ["云朵白", "雾霾蓝", "樱花粉", "曜石黑"],
            "care": "请勿装碳酸饮料或干冰；清洗时勿用钢丝球，温水加中性洗洁精清洗即可。",
        },
    },
    {
        "product_id": "KS-G-003",
        "shop_id": "ks_general_01",
        "sku_code": "JJB-CL-03",
        "title": "免手洗平板拖把（含4块加厚超细纤维替换布）",
        "category": "清洁工具",
        "price": Decimal("39.90"),
        "cost": Decimal("16.50"),
        "stock": 420,
        "sales_7d": 2,  # 滞销预警
        "return_rate_30d": Decimal("0.0550"),
        "status": "on_sale",
        "selling_points": "360度万向旋转拖把头轻松深入床底沙发底，推拉刮水免脏手，干湿两用不留水渍。",
        "specs_json": {
            "fabric": "加粗不锈钢杆 + ABS刮水头 + 超细纤维拖布",
            "dimensions": "杆长128cm，面板36×12cm",
            "package_contents": "拖把杆×1、拖把面板×1、替换拖布×4",
            "care": "拖布可拆卸手洗或机洗晾干。",
        },
    },
    # --- dy_apparel_01 (抖店森系女装/休闲) ---
    {
        "product_id": "DY-S-001",
        "shop_id": "dy_apparel_01",
        "sku_code": "SX-SH-108",
        "title": "森系亚麻棉长袖宽松衬衫（防晒透气款）",
        "category": "衬衫",
        "price": Decimal("109.00"),
        "cost": Decimal("44.00"),
        "stock": 160,
        "sales_7d": 230,
        "return_rate_30d": Decimal("0.1380"),
        "status": "on_sale",
        "selling_points": "天然棉麻混纺清爽透气不闷汗，文艺宽松版型，可单穿可做外搭防晒衫。",
        "specs_json": {
            "fabric": "55%亚麻 + 45%棉",
            "fit": "宽松文艺版型",
            "colors": ["本白色", "浅卡其", "鼠尾草绿"],
            "size_chart": [
                {"尺码": "M", "建议体重": "85-110斤", "胸围": "106cm", "衣长": "66cm"},
                {"尺码": "L", "建议体重": "110-130斤", "胸围": "112cm", "衣长": "68cm"},
                {"尺码": "XL", "建议体重": "130-150斤", "胸围": "118cm", "衣长": "70cm"},
            ],
            "size_tip": "天然棉麻洗后可能有1-2cm正常微缩，介意可拍大一码。",
            "care": "冷水手洗，勿用力拧干，自然垂挂阴干后低温蒸汽熨烫。",
        },
    },
    {
        "product_id": "DY-S-002",
        "shop_id": "dy_apparel_01",
        "sku_code": "SX-SW-211",
        "title": "复古麻花绞花圆领毛衣（男女同款情侣装）",
        "category": "毛衣",
        "price": Decimal("139.00"),
        "cost": Decimal("58.00"),
        "stock": 95,
        "sales_7d": 175,
        "return_rate_30d": Decimal("0.1450"),
        "status": "on_sale",
        "selling_points": "经典立体麻花编织工艺，厚实软糯保暖性佳，宽松男女同款轻松搭出氛围感情侣装。",
        "specs_json": {
            "fabric": "45%晴纶 + 30%锦纶 + 25%聚酯纤维（仿羊绒手感）",
            "fit": "宽松中性版型",
            "colors": ["米白色", "焦糖棕", "复古墨绿"],
            "size_chart": [
                {"尺码": "M", "建议身高": "155-168cm", "建议体重": "90-120斤"},
                {"尺码": "L", "建议身高": "165-176cm", "建议体重": "120-145斤"},
                {"尺码": "XL", "建议身高": "173-185cm", "建议体重": "145-175斤"},
            ],
            "care": "冷水轻柔手洗，平铺网兜晾干防变形。",
        },
    },
    # --- dy_apparel_02 (抖店运动户外) ---
    {
        "product_id": "DY-O-001",
        "shop_id": "dy_apparel_02",
        "sku_code": "YD-SF-301",
        "title": "三合一防风防水冲锋衣（可拆卸抓绒内胆）",
        "category": "冲锋衣",
        "price": Decimal("269.00"),
        "cost": Decimal("125.00"),
        "stock": 14,  # 断货预警
        "sales_7d": 385,
        "return_rate_30d": Decimal("0.0980"),
        "status": "low_stock",
        "selling_points": "暴雨级防泼水科技面料（防水指数10000mmH2O）+ 透气膜不闷热；280g摇粒绒内胆可单穿可组合，一衣三穿覆盖春秋冬季。",
        "specs_json": {
            "fabric": "外壳100%聚酯纤维防风防水压胶，内胆280g抗静电摇粒绒",
            "fit": "户外立体剪裁，男女同款",
            "colors": ["象牙白拼灰", "曜石黑", "山野绿", "丹霞橙"],
            "size_chart": [
                {"尺码": "M", "建议身高": "160-168cm", "建议体重": "95-115斤"},
                {"尺码": "L", "建议身高": "165-174cm", "建议体重": "115-135斤"},
                {"尺码": "XL", "建议身高": "172-180cm", "建议体重": "135-155斤"},
                {"尺码": "2XL", "建议身高": "178-186cm", "建议体重": "155-175斤"},
                {"尺码": "3XL", "建议身高": "182-192cm", "建议体重": "175-200斤"},
            ],
            "size_tip": "冬季内搭厚毛衣建议拍大一码，单穿内胆按正常码选。",
            "care": "外层建议30度以下中性洗涤剂手洗，勿用柔顺剂以免影响防水涂层。",
        },
    },
    {
        "product_id": "DY-O-002",
        "shop_id": "dy_apparel_02",
        "sku_code": "YD-PT-302",
        "title": "速干四面弹户外登山裤（防泼水耐磨）",
        "category": "运动裤",
        "price": Decimal("139.00"),
        "cost": Decimal("56.00"),
        "stock": 130,
        "sales_7d": 150,
        "return_rate_30d": Decimal("0.1150"),
        "status": "on_sale",
        "selling_points": "四面高弹锦氨面料抬腿无束缚，荷叶拒水防污易打理，膝部立体褶皱适合徒步露营通勤。",
        "specs_json": {
            "fabric": "88%锦纶 + 12%氨纶（四面弹速干）",
            "fit": "直筒修身微弹",
            "colors": ["深灰色", "黑色", "军卡其"],
            "size_chart": [
                {"尺码": "L", "建议体重": "115-132斤", "腰围": "76cm"},
                {"尺码": "XL", "建议体重": "132-150斤", "腰围": "80cm"},
                {"尺码": "2XL", "建议体重": "150-168斤", "腰围": "84cm"},
                {"尺码": "3XL", "建议体重": "168-188斤", "腰围": "88cm"},
            ],
            "care": "可机洗，快速阴干即可。",
        },
    },
    # --- dy_general_01 (抖店极简收纳) ---
    {
        "product_id": "DY-G-001",
        "shop_id": "dy_general_01",
        "sku_code": "JJ-KR-01",
        "title": "厨房免打孔太空铝置物架（壁挂调料刀架一体）",
        "category": "厨房收纳",
        "price": Decimal("59.00"),
        "cost": Decimal("23.00"),
        "stock": 210,
        "sales_7d": 275,
        "return_rate_30d": Decimal("0.0480"),
        "status": "on_sale",
        "selling_points": "加厚氧化太空铝防潮不生锈，配送德国配方免钉胶（也支持打孔安装），承重20kg稳固不掉。",
        "specs_json": {
            "fabric": "加厚航空太空铝（枪灰/雅黑烤漆）",
            "dimensions": "长50cm × 宽12.5cm × 高10cm，含6个活动挂钩与筷子筒",
            "colors": ["枪灰色", "雅致黑"],
            "package_contents": "置物架主体×1、免钉胶×1、辅助贴×2、膨胀螺丝包×1",
            "care": "涂免钉胶后请贴上辅助贴静置72小时再放重物；适用光滑瓷砖/玻璃/大理石，不适用粉刷掉灰白墙。",
        },
    },
    {
        "product_id": "DY-G-002",
        "shop_id": "dy_general_01",
        "sku_code": "JJ-DR-02",
        "title": "衣柜分层抽屉式衣服收纳盒（水洗棉麻可叠放3个装）",
        "category": "衣柜收纳",
        "price": Decimal("45.00"),
        "cost": Decimal("18.50"),
        "stock": 175,
        "sales_7d": 190,
        "return_rate_30d": Decimal("0.0390"),
        "status": "on_sale",
        "selling_points": "内置PP硬质支撑板挺括不塌，全身可水洗无异味，专治衣柜凌乱，轻松分类毛衣牛仔裤。",
        "specs_json": {
            "fabric": "加厚仿棉麻无纺布 + 内置水洗PP支撑板",
            "dimensions": "大号 47×28×20cm（3只装）",
            "colors": ["暖灰色", "米白色"],
            "care": "可直接清水刷洗阴干，切勿机洗甩干。",
        },
    },
]

ORDERS_SEED: list[dict[str, Any]] = [
    {
        "order_id": "KS202612230001",
        "shop_id": "ks_apparel_01",
        "buyer_id": "buyer_ks_101",
        "product_id": "KS-M-001",
        "sku_spec": "炭黑色 / L码",
        "quantity": 1,
        "pay_amount": Decimal("129.00"),
        "order_status": "shipped",
        "carrier": "中通快递",
        "tracking_no": "ZTO789001234561",
        "after_sales_status": "none",
        "logistics_json": [
            {"time": "2026-12-21 18:10", "desc": "【杭州萧山转运中心】已揽收"},
            {"time": "2026-12-22 04:30", "desc": "【杭州转运中心】已发出，下一站【上海浦东转运中心】"},
            {"time": "2026-12-23 08:15", "desc": "【上海浦东派件点】快递员正在派送中"},
        ],
    },
    {
        "order_id": "KS202612230002",
        "shop_id": "ks_apparel_01",
        "buyer_id": "buyer_ks_102",
        "product_id": "KS-M-002",
        "sku_spec": "复古浅蓝 / 32(XL)",
        "quantity": 1,
        "pay_amount": Decimal("149.00"),
        "order_status": "paid",
        "carrier": "",
        "tracking_no": "",
        "after_sales_status": "none",
        "logistics_json": [{"time": "2026-12-23 14:20", "desc": "仓库已接单，正在打单拣货，预计24小时内发出"}],
    },
    {
        "order_id": "KS202612230003",
        "shop_id": "ks_apparel_02",
        "buyer_id": "buyer_ks_201",
        "product_id": "KS-W-001",
        "sku_spec": "奶杏色 / M码",
        "quantity": 2,
        "pay_amount": Decimal("168.00"),
        "order_status": "delivered",
        "carrier": "圆通快递",
        "tracking_no": "YT998877665511",
        "after_sales_status": "none",
        "logistics_json": [
            {"time": "2026-12-20 15:00", "desc": "【广州白云分拨】已揽收"},
            {"time": "2026-12-22 11:42", "desc": "已签收，签收人：菜鸟驿站代收"},
        ],
    },
    {
        "order_id": "KS202612230004",
        "shop_id": "ks_apparel_02",
        "buyer_id": "buyer_ks_202",
        "product_id": "KS-W-003",
        "sku_spec": "驼色 / M码",
        "quantity": 1,
        "pay_amount": Decimal("359.00"),
        "order_status": "refunding",
        "carrier": "圆通快递",
        "tracking_no": "YT998877665522",
        "after_sales_status": "dispute",  # 售后纠纷 -> Gate 2 触发转人工
        "logistics_json": [
            {"time": "2026-12-19 10:00", "desc": "已签收"},
            {"time": "2026-12-22 19:30", "desc": "买家发起质量问题退货退款争议"},
        ],
    },
    {
        "order_id": "KS202612230005",
        "shop_id": "ks_general_01",
        "buyer_id": "buyer_ks_301",
        "product_id": "KS-G-001",
        "sku_spec": "奶油白茶色门 / 60L×3只装",
        "quantity": 1,
        "pay_amount": Decimal("79.90"),
        "order_status": "shipped",
        "carrier": "极兔速递",
        "tracking_no": "JT556677889900",
        "after_sales_status": "none",
        "logistics_json": [
            {"time": "2026-12-22 16:40", "desc": "【义乌转运中心】已揽收"},
            {"time": "2026-12-23 09:05", "desc": "【南京转运中心】运输中，预计明日送达"},
        ],
    },
    {
        "order_id": "DY202612230001",
        "shop_id": "dy_apparel_01",
        "buyer_id": "buyer_dy_101",
        "product_id": "DY-S-001",
        "sku_spec": "鼠尾草绿 / L码",
        "quantity": 1,
        "pay_amount": Decimal("109.00"),
        "order_status": "delivered",
        "carrier": "中通快递",
        "tracking_no": "ZTO665544332211",
        "after_sales_status": "return_requested",
        "logistics_json": [
            {"time": "2026-12-20 12:15", "desc": "已签收"},
            {"time": "2026-12-22 20:00", "desc": "买家申请7天无理由换尺码（已自动审核通过）"},
        ],
    },
    {
        "order_id": "DY202612230002",
        "shop_id": "dy_apparel_02",
        "buyer_id": "buyer_dy_201",
        "product_id": "DY-O-001",
        "sku_spec": "象牙白拼灰 / XL码",
        "quantity": 1,
        "pay_amount": Decimal("269.00"),
        "order_status": "shipped",
        "carrier": "顺丰速运",
        "tracking_no": "SF102938475601",
        "after_sales_status": "none",
        "logistics_json": [
            {"time": "2026-12-22 11:20", "desc": "【泉州晋江营业点】已收件"},
            {"time": "2026-12-23 07:45", "desc": "【北京顺义集散中心】已到达，正在分拣派送"},
        ],
    },
    {
        "order_id": "DY202612230003",
        "shop_id": "dy_general_01",
        "buyer_id": "buyer_dy_301",
        "product_id": "DY-G-001",
        "sku_spec": "枪灰色 / 50cm款",
        "quantity": 1,
        "pay_amount": Decimal("59.00"),
        "order_status": "paid",
        "carrier": "",
        "tracking_no": "",
        "after_sales_status": "none",
        "logistics_json": [{"time": "2026-12-23 16:05", "desc": "已付款，预计今日20:00前出库"}],
    },
]

KB_DOCS_SEED: list[dict[str, Any]] = [
    {
        "doc_id": "global_policy_after_sales",
        "shop_id": "GLOBAL",
        "doc_type": "policy",
        "title": "全店通用7天无理由退换货与运费险规则",
        "content": (
            "## 7天无理由退换货条件\n"
            "签收次日起7天内，商品吊牌完整、未经穿着洗涤、不影响二次销售，均支持7天无理由退货或换尺码。\n"
            "服饰类试穿请勿剪掉吊牌或沾染化妆品/香水味；百货类请保留原包装及配件齐全。\n\n"
            "## 运费险与退货流程\n"
            "本店所有正价商品均赠送平台运费险（偏远地区及特殊清仓款以订单页展示为准）。\n"
            "退货邮费规则：有运费险的订单由平台运费险抵扣首重运费（超重或无运费险的个人原因退换邮费由买家承担，商品质量/错发漏发问题邮费由店铺承担）。\n"
            "退货操作：在订单详情页点击【申请售后】→ 选择【退货退款】或【换货】→ 预约官方快递上门取件，"
            "符合平台运费险直抵条件时无需买家先垫付首重运费（若选择自行寄回则需先垫付邮费，退货签收后由保险公司按保额自动理赔至原账户）。\n"
            "快递员揽收后极速退款通道一般24小时内原路退回，常规退货在仓库签收验货后48小时内完成退款。\n\n"
            "## 换货说明\n"
            "如需更换尺码或颜色，请优先在订单页直接申请【换货】并预约上门取件（支持运费险抵扣首重运费，无需垫付首重；自寄需先垫付后理赔）；若当前库存紧张，建议直接退货并重新拍下心仪尺码以锁定库存。"
        ),
    },
    {
        "doc_id": "global_logistics_rules",
        "shop_id": "GLOBAL",
        "doc_type": "logistics",
        "title": "全店发货时效与快递配送规则",
        "content": (
            "## 发货与配送时效\n"
            "现货商品每日16:00前付款通常当天发出，最晚不超过付款后48小时（百货类24小时内发出）。"
            "大促期间按付款顺序依次发出，最晚不超过平台承诺时效。\n"
            "快递发出后预计送达时效：江浙沪及周边地区一般1-3天送达，全国其他大部分地区2-4天送达，偏远地区约4-7天送达（具体以快递实际派送进度为准）。\n\n"
            "## 快递与偏远地区包邮说明\n"
            "仓库默认发中通、圆通、极兔或韵达快递，暂不支持指定快递公司（如需发顺丰到付请先联系人工客服备注）。"
            "全国大部分地区包邮；新疆、西藏、青海、海南等偏远地区不参与默认包邮，需按系统下单结算页展示补齐基础运费（配送时效通常延长2-4天）。\n\n"
            "## 修改收货地址与拦截\n"
            "未发货订单如需修改地址，请尽快联系人工客服协助登记；已揽收发出的包裹无法直接修改地址，需转人工联系快递尝试拦截。"
        ),
    },
    {
        "doc_id": "global_faq_common",
        "shop_id": "GLOBAL",
        "doc_type": "faq",
        "title": "全店高频售后与活动FAQ",
        "content": (
            "Q: 买了两件有满减优惠或者优惠券吗？\n"
            "A: 店铺首页可领取满199减15、满299减30通用券，可与平台官方立减叠加（具体以结算页自动抵扣为准），客服无手动改价权限。\n\n"
            "Q: 可以开发票吗？怎么开？\n"
            "A: 支持开具电子普通发票（个人或企业抬头）。确认收货后在订单详情页点击【申请开票】填写抬头和邮箱，3个工作日内自动发送至您的邮箱。\n\n"
            "Q: 买贵了支持价保吗？\n"
            "A: 若订单带平台【价保】标识且在价保期内，可在订单页一键申请退差价，系统将自动核验并退回差额。\n\n"
            "Q: 拍错尺码或颜色还没发货能改吗？\n"
            "A: 若订单尚未打单出库，最快的办法是直接取消原订单并重新拍下正确规格，避免仓库误发。"
        ),
    },
    {
        "doc_id": "ks_apparel_01_faq",
        "shop_id": "ks_apparel_01",
        "doc_type": "faq",
        "title": "星辰潮流男装专属FAQ",
        "content": (
            "Q: 380g重磅卫衣是加绒的还是毛圈的？冬天能穿吗？\n"
            "A: 这款380g连帽卫衣是高克重精梳纯棉毛圈款（不加绒），质感厚实挺括；春秋单穿舒适，北方深冬建议外搭羽绒服或冲锋衣叠穿。\n\n"
            "Q: 男装牛仔裤洗了会掉色或者缩水吗？\n"
            "A: 复古水洗牛仔裤出厂前已做固色与预缩水洗处理，首次冷水翻面洗涤可能有轻微浮色属正常现象，避免高温烘干即可保持版型。"
        ),
    },
    {
        "doc_id": "dy_apparel_02_faq",
        "shop_id": "dy_apparel_02",
        "doc_type": "faq",
        "title": "跃动户外运动精选专属FAQ",
        "content": (
            "Q: 三合一冲锋衣下大雨会淋湿吗？能防风保暖到零下多少度？\n"
            "A: 外壳采用10000mmH2O防水透湿压胶工艺，日常中雨到短时大雨均可有效防泼水；组合280g摇粒绒内胆适合约-5℃至15℃穿着，严寒地区建议内搭保暖内衣或薄羽绒。\n\n"
            "Q: 冲锋衣内胆可以拆下来单独穿吗？\n"
            "A: 可以的，外壳与280g摇粒绒内胆通过拉链和袖口暗扣连接，拆下后可分别作为春秋防风外壳和单穿抓绒外套，一衣三穿。"
        ),
    },
    {
        "doc_id": "dy_general_01_faq",
        "shop_id": "dy_general_01",
        "doc_type": "faq",
        "title": "极简收纳生活馆安装与使用FAQ",
        "content": (
            "Q: 厨房免打孔置物架贴在什么墙面上不会掉？贴完多久能放东西？\n"
            "A: 适用光滑瓷砖、玻璃、大理石、金属面板等平整硬质墙面；不建议贴在容易掉灰的乳胶漆白墙或壁纸上。涂免钉胶并贴好辅助贴后，务必静置72小时待胶完全固化再放调料瓶。\n\n"
            "Q: 60L收纳箱有塑料异味吗？承重怎么样？\n"
            "A: 采用全新食品级加厚PP材质，开箱基本无异味，通风片刻即可收纳衣物被褥；单只顶盖静态承重约40kg，可多层叠放使用。"
        ),
    },
]


async def seed_all(*, skip_milvus: bool = False, force_sync: bool = False) -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    container = AppContainer.from_settings(settings)

    try:
        # 1. Ensure PG tables & Milvus collections exist
        async with container.postgres.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        if not skip_milvus:
            mv_status = await container.milvus.ensure_collections()
            logger.info("Milvus collections ready: %s", mv_status)

        # 2. Upsert 6 shops
        async with container.postgres.session() as session:
            for item in SHOPS_SEED:
                existing = await session.get(Shop, item["shop_id"])
                if existing is None:
                    session.add(Shop(**item))
                else:
                    existing.name = item["name"]
                    existing.platform = item["platform"]
                    existing.category = item["category"]
                    existing.config_json = item["config_json"]
            await session.commit()
        logger.info("Upserted %d shops.", len(SHOPS_SEED))

        # 3. Ingest products (+ auto sync product KB docs to Milvus)
        ingest = IngestService(container)
        product_items = [ProductIngestItem(**p) for p in PRODUCTS_SEED]
        prod_summary = await ingest.ingest_products(
            product_items,
            sync_kb=not skip_milvus,
            force_sync=force_sync,
        )
        logger.info(
            "Products ingested: total=%d upserted=%d kb_synced=%d kb_skipped=%d failed=%d",
            prod_summary["total"],
            prod_summary["upserted"],
            prod_summary["kb_synced"],
            prod_summary["kb_skipped"],
            prod_summary["failed"],
        )

        # 4. Ingest orders
        order_items = [OrderIngestItem(**o) for o in ORDERS_SEED]
        order_summary = await ingest.ingest_orders(order_items)
        logger.info(
            "Orders ingested: total=%d upserted=%d failed=%d",
            order_summary["total"],
            order_summary["upserted"],
            order_summary["failed"],
        )

        # 5. Ingest global & shop KB documents (policy / logistics / faq)
        if not skip_milvus:
            kb_items = [KBDocumentIngestItem(**d) for d in KB_DOCS_SEED]
            kb_summary = await ingest.ingest_kb_documents(kb_items, force_sync=force_sync)
            logger.info(
                "KB docs ingested: total=%d synced=%d skipped=%d failed=%d",
                kb_summary["total"],
                kb_summary["synced"],
                kb_summary["skipped"],
                kb_summary["failed"],
            )
    finally:
        await container.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed 6-shop ecom-copilot sandbox data.")
    parser.add_argument("--skip-milvus", action="store_true", help="Only seed PostgreSQL tables.")
    parser.add_argument("--force-sync", action="store_true", help="Force re-embedding all KB docs.")
    args = parser.parse_args()
    asyncio.run(seed_all(skip_milvus=args.skip_milvus, force_sync=args.force_sync))


if __name__ == "__main__":
    main()
