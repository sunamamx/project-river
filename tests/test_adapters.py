"""Offline unit tests for Kuaishou and Douyin platform adapters."""

import hashlib
import hmac

import pytest

from app.adapters import DouyinAdapter, KuaishouAdapter, OutboundReply, get_adapter
from app.core.config import Settings


def _sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_kuaishou_sandbox_bypass_and_hmac_verification() -> None:
    sandbox_settings = Settings(_env_file=None, platform_sandbox_mode=True)
    ks_sandbox = KuaishouAdapter(sandbox_settings)
    assert ks_sandbox.verify_signature(b"{}", {}) is True

    prod_settings = Settings(
        _env_file=None,
        platform_sandbox_mode=False,
        kuaishou_app_secret="ks_secret_123",
    )
    ks_prod = KuaishouAdapter(prod_settings)
    raw = b'{"shop_id":"ks_apparel_01","buyer_id":"b1","content":"hi"}'
    valid_sig = _sign(raw, "ks_secret_123")

    assert ks_prod.verify_signature(raw, {"X-Kuaishou-Signature": valid_sig}) is True
    assert ks_prod.verify_signature(raw, {"x-ks-signature": f"sha256={valid_sig}"}) is True
    assert ks_prod.verify_signature(raw, {"X-Kuaishou-Signature": "bad_sig"}) is False
    assert ks_prod.verify_signature(raw, {}) is False


def test_douyin_hmac_verification_and_parse_nested() -> None:
    prod_settings = Settings(
        _env_file=None,
        platform_sandbox_mode=False,
        douyin_app_secret="dy_secret_456",
    )
    dy = DouyinAdapter(prod_settings)
    raw = (
        '{"log_id":"log_1","msg":{"shop_id":"dy_apparel_01",'
        '"pigeon_cid":"u9","msg_content":"170穿什么码"}}'
    ).encode()
    sig = _sign(raw, "dy_secret_456")
    assert dy.verify_signature(raw, {"X-Douyin-Signature": sig}) is True
    assert dy.verify_signature(raw, {"Event-Sign": "wrong"}) is False

    msg = dy.parse_webhook(
        {
            "log_id": "log_1",
            "msg": {
                "shop_id": "dy_apparel_01",
                "pigeon_cid": "u9",
                "msg_content": "170穿什么码",
                "order_id": "DY202612230001",
            },
        }
    )
    assert msg.platform == "douyin"
    assert msg.shop_id == "dy_apparel_01"
    assert msg.buyer_id == "u9"
    assert msg.external_msg_id == "log_1"
    assert msg.order_id == "DY202612230001"


def test_adapter_parse_validation_and_format_outbound() -> None:
    settings = Settings(_env_file=None, platform_sandbox_mode=True)
    ks = get_adapter("kuaishou", settings)
    with pytest.raises(ValueError, match="shop_id"):
        ks.parse_webhook({"shop_id": "ks_apparel_01"})

    with pytest.raises(ValueError, match="Unsupported platform"):
        get_adapter("taobao", settings)

    reply = OutboundReply(
        platform="kuaishou",
        shop_id="ks_apparel_01",
        buyer_id="b1",
        conv_id="conv_1",
        reply_text="推荐L码",
        decision="auto_replied",
    )
    out = ks.format_outbound(reply)
    assert out["result"] == 1
    assert out["reply"]["content"] == "推荐L码"
