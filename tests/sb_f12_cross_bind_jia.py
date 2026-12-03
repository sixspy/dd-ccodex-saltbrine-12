"""saltbrine-12 失败测 · 甲写法。

主链路：跨池卤度快照误绑导致错证（A池快照朱印盖进B池册，编号 saltbrine-12）。

甲口径（本仓库唯一落库正确性口径，禁止与乙影子匣混用）：
    签发结晶证前，绑定对照服务必须在【同一事务】内断言
    「快照解析池号 == 跨池绑证卡卡面池号」；
    外键断裂 / 池号不一致 -> 整段失败回滚 -> 正式证零增；
    同时把争用痕落编年（独立审计事务，不受业务回滚影响）。

本文件盯死：绑定对照服务不得误签正式证。
"""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.bind_compare import BindingCompareService
from backend.identity import OperatorProfile
from backend.policy import PolicyViolation
from backend.sb12_world import (
    SB12_CARD_CROSS,
    SB12_CARD_OK_A,
    SB12_POND_A,
    SB12_POND_B,
    SB12_SEAL_A_CODE,
    build_sb12_world,
)
from conftest import login_writer

ACTOR = OperatorProfile(
    id=1, username="salter", role="writer", display_name="晒盐员·韩潮"
)


def _world(client, **kwargs):
    c, store = client
    world = build_sb12_world(store, **kwargs)
    return c, store, world


def _cert_count(store) -> int:
    return store.fetch_one("SELECT COUNT(*) AS c FROM sb_crystal_grade")["c"]


# ---------------------------------------------------------------------------
# 1. 先复现：A池快照经B池绑证卡，甲服务必须拒绝且正式证零增
# ---------------------------------------------------------------------------


def test_jia_reproduce_a_pond_snapshot_bound_as_b_pond_cert(client):
    c, store, w = _world(client)
    svc = BindingCompareService(store)

    # 复现链路的事实底座：A 快照主键解析出的池号必须是 A 池，且主键不得被改写
    seal_a = store.fetch_one(
        "SELECT id FROM sb_brine_seal WHERE seal_code=?", (SB12_SEAL_A_CODE,)
    )
    resolved = svc.resolve_snapshot_pond(seal_a["id"])
    assert resolved["pond_code"] == SB12_POND_A
    assert w["pond_a"] == "NC-SB12A" and w["pond_b"] == "NC-SB12B"

    before = _cert_count(store)
    with pytest.raises(PolicyViolation) as exc:
        svc.bind_and_issue(
            ACTOR,
            card_no=SB12_CARD_CROSS,
            grade_class="一级",
            net_ton=12.0,
            moisture_pct=0.21,
        )
    assert exc.value.code == "SB12_CROSS_POND_BIND"
    assert "池号" in exc.value.message

    # 甲口径核心：整段失败 -> 正式证数量零增，A 快照下没有任何正式证
    assert _cert_count(store) == before
    dangling = store.fetch_all(
        "SELECT id, cert_code FROM sb_crystal_grade WHERE brine_seal_id=?",
        (w["seal_a_id"],),
    )
    assert dangling == []

    # 争用痕必须落编年（独立留痕，不随业务事务回滚消失）
    traces = store.fetch_all(
        "SELECT kind, resource_key FROM sb_sb12_contention_trace WHERE card_no=?",
        (SB12_CARD_CROSS,),
    )
    assert any(t["kind"] == "cross_pond_mismatch" for t in traces)
    audits = store.fetch_all(
        "SELECT action FROM sb_audit_trail WHERE entity='sb12_bind_card'"
    )
    assert any("contention" in a["action"] for a in audits)

    # 误绑卡被钉为 rejected；A 池快照主键原封不动，绝无手工改写成 B 池
    card = store.fetch_one(
        "SELECT * FROM sb_sb12_bind_card WHERE card_no=?", (SB12_CARD_CROSS,)
    )
    assert card["status"] == "rejected"
    assert card["seal_id"] == seal_a["id"]
    still_a = svc.resolve_snapshot_pond(card["seal_id"])
    assert still_a["pond_code"] == SB12_POND_A


# ---------------------------------------------------------------------------
# 2. HTTP 层：新绑证签发端点与旧 /api/crystal/issue 带卡走同一甲断言
# ---------------------------------------------------------------------------


def test_jia_http_cross_card_409_and_formal_cert_zero_growth(client):
    c, store, w = _world(client)
    login_writer(c)
    before = _cert_count(store)

    r1 = c.post(
        "/api/sb12/bind-issue",
        json={
            "card_no": SB12_CARD_CROSS,
            "grade_class": "一级",
            "net_ton": 12.0,
            "moisture_pct": 0.21,
        },
    )
    assert r1.status_code == 409
    assert r1.json()["detail"]["code"] == "SB12_CROSS_POND_BIND"
    assert _cert_count(store) == before

    # 结晶分级旧签发口若携带跨池绑证卡号，也必须被同一甲断言拦下
    r2 = c.post(
        "/api/crystal/issue",
        json={
            "brine_seal_id": w["seal_a_id"],
            "grade_class": "一级",
            "net_ton": 12.0,
            "moisture_pct": 0.21,
            "bind_card_no": SB12_CARD_CROSS,
        },
    )
    assert r2.status_code == 409
    assert r2.json()["detail"]["code"] == "SB12_CROSS_POND_BIND"
    assert _cert_count(store) == before

    # 只读对照接口把错绑明确标成 match=false（前端红/绿判定的唯一依据）
    cards = c.get("/api/sb12/cards").json()["items"]
    cross = next(x for x in cards if x["card_no"] == SB12_CARD_CROSS)
    assert cross["match"] is False
    assert cross["snapshot_pond"] == SB12_POND_A
    assert cross["pond_code"] == SB12_POND_B


# ---------------------------------------------------------------------------
# 3. 快照外键断裂：校验失败也要落争用痕
# ---------------------------------------------------------------------------


def test_jia_snapshot_foreign_key_failure_writes_contention_trace(client):
    c, store, w = _world(client)
    store.execute(
        """
        INSERT INTO sb_sb12_bind_card(card_no, pond_code, seal_id, plate_no, status, created_at)
        VALUES ('SB12-CARD-FK-BROKEN', ?, 999999, ?, 'open', ?)
        """,
        (SB12_POND_B, w["plate_no"], store.now_iso()),
    )
    svc = BindingCompareService(store)
    with pytest.raises(PolicyViolation) as exc:
        svc.bind_and_issue(
            ACTOR,
            card_no="SB12-CARD-FK-BROKEN",
            grade_class="一级",
            net_ton=5.0,
            moisture_pct=0.2,
        )
    assert exc.value.code == "SB12_SNAPSHOT_FK"
    traces = store.fetch_all(
        "SELECT kind FROM sb_sb12_contention_trace WHERE card_no='SB12-CARD-FK-BROKEN'"
    )
    assert any(t["kind"] == "snapshot_fk_broken" for t in traces)


# ---------------------------------------------------------------------------
# 4. 甲的正向通路：双签验收 -> 摘铜牌 -> 同池对照一致 -> 同事务签发正式证
#    误绑卡即使在整改后也永远失败（甲没有影子匣/升正第二条路）
# ---------------------------------------------------------------------------


def test_jia_matching_card_succeeds_only_after_dual_sign_and_plate_removed(client):
    c, store, w = _world(client)
    login_writer(c)

    # 缺双签：摘牌必须被拒，双池写口保持灰
    r = c.post(
        "/api/sb12/plate/remove",
        json={"plate_no": w["plate_no"], "accept_no": w["accept_no"]},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "SB12_ACCEPTANCE_SIGN"

    # 只签一签仍然缺签
    r1 = c.post(
        "/api/sb12/acceptance/sign",
        json={"accept_no": w["accept_no"], "slot": "worker", "signer_name": "钉板匠·铁柱"},
    )
    assert r1.status_code == 200
    r_half = c.post(
        "/api/sb12/plate/remove",
        json={"plate_no": w["plate_no"], "accept_no": w["accept_no"]},
    )
    assert r_half.status_code == 409
    assert r_half.json()["detail"]["code"] == "SB12_ACCEPTANCE_SIGN"

    # 第二签（盐政验收）齐双签，验收单编号与铜牌同窗可对读
    r2 = c.post(
        "/api/sb12/acceptance/sign",
        json={"accept_no": w["accept_no"], "slot": "inspector", "signer_name": "盐政抽查·裴巡"},
    )
    assert r2.status_code == 200
    acc = r2.json()["item"]
    assert acc["dual_signed"] is True
    assert acc["board_fixed"] == 1

    r_remove = c.post(
        "/api/sb12/plate/remove",
        json={"plate_no": w["plate_no"], "accept_no": w["accept_no"]},
    )
    assert r_remove.status_code == 200
    assert r_remove.json()["item"]["status"] == "removed"

    # 同窗对读：ops 状态里铜牌编号与池号仍在同一对象
    st = c.get("/api/sb12/ops/status").json()["item"]
    assert st["plate"]["plate_no"] == w["plate_no"]
    assert set(st["plate"]["pond_codes"]) == {SB12_POND_A, SB12_POND_B}
    assert st["any_write_locked"] is False

    before = _cert_count(store)
    ok = c.post(
        "/api/sb12/bind-issue",
        json={
            "card_no": SB12_CARD_OK_A,
            "grade_class": "优级",
            "net_ton": 15.0,
            "moisture_pct": 0.18,
        },
    )
    assert ok.status_code == 200, ok.text
    cert = ok.json()["item"]
    assert cert["qualified"] == 1 and cert["voided"] == 0
    assert _cert_count(store) == before + 1

    card = c.get(f"/api/sb12/cards/{SB12_CARD_OK_A}").json()["item"]
    assert card["status"] == "bound"
    assert card["bound_cert_id"] == cert["id"]

    # 钉死甲：跨池误绑卡不存在「校正后进影子匣再升正」的第二路，依旧整段失败
    bad = c.post(
        "/api/sb12/bind-issue",
        json={
            "card_no": SB12_CARD_CROSS,
            "grade_class": "一级",
            "net_ton": 9.0,
            "moisture_pct": 0.2,
        },
    )
    assert bad.status_code == 409
    assert bad.json()["detail"]["code"] == "SB12_CROSS_POND_BIND"
    assert _cert_count(store) == before + 1


# ---------------------------------------------------------------------------
# 5. 错证整证号拉黑：当日不可再签发同号
# ---------------------------------------------------------------------------


def test_jia_blacklisted_cert_code_rejected_same_day(client):
    c, store, w = _world(client, dirty=True)
    svc = BindingCompareService(store)
    today = datetime.utcnow().strftime("%Y-%m-%d")

    blacklisted = svc.blacklist_cert(
        cert_code=w["dirty_cert_ab"],
        actor=ACTOR,
        reason="saltbrine-12 跨池误绑错证，整证号拉黑",
    )
    assert blacklisted["blacklist"]["ban_date"] == today
    cert = store.fetch_one(
        "SELECT voided, qualified FROM sb_crystal_grade WHERE cert_code=?",
        (w["dirty_cert_ab"],),
    )
    assert cert["voided"] == 1 and cert["qualified"] == 0

    with pytest.raises(PolicyViolation) as exc:
        svc.bind_and_issue(
            ACTOR,
            card_no=SB12_CARD_OK_A,
            grade_class="一级",
            net_ton=8.0,
            moisture_pct=0.2,
            cert_code=w["dirty_cert_ab"],
        )
    assert exc.value.code == "SB12_CERT_BLACKLIST"


# ---------------------------------------------------------------------------
# 6. 职责边界：卤度封存服务只提供快照主键，表上无池号外键可越权改写
# ---------------------------------------------------------------------------


def test_jia_seal_service_only_provides_snapshot_primary_key(client):
    import inspect

    from backend.brine_seal_flow import BrineSealFlow

    _c, store, w = _world(client)
    sig = inspect.signature(BrineSealFlow.seal_reading)
    assert "pond" not in "".join(sig.parameters).lower()

    cols = [r["name"] for r in store.fetch_all("PRAGMA table_info(sb_brine_seal)")]
    assert "pond_code" not in cols
    assert "pond" not in "".join(cols).lower()

    seal_flow = BrineSealFlow(store)
    # 快照服务的读模型只投影主键与封存事实，不产出池号绑定结论
    ref = seal_flow.get_seal(w["seal_a_id"])
    assert ref["id"] == w["seal_a_id"]
    assert ref["seal_code"] == SB12_SEAL_A_CODE
