"""saltbrine-12 失败测 · 乙镜（UI 假绿盯防）。

假绿分属两处，禁止单点救齐：
  1. 绑定对照服务 —— 错池绑证不得产出「对照一致」的齐套结论（见 jia 测）；
  2. 结晶分级页 —— 错池绑证齐套不得渲染成绿色合格，停工铜牌未摘时签发钮必须灰。

本文件用 TestClient 取五页 HTML / app.js 契约 + 页面所依赖的 API 状态，
钉死五个页面（纳潮池页、结晶分级页、卤度封存页、堆坨台账页、蒸发采集页）
的 saltbrine-12 联防控件与只读旁证。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from backend.sb12_world import (
    SB12_CARD_CROSS,
    SB12_DIRTY_CERT_AB,
    SB12_POND_A,
    SB12_POND_B,
    SB12_SLIP_A,
    build_sb12_world,
)
from conftest import login_writer

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT / "frontend"
APP_JS = (FRONT / "assets" / "app.js").read_text(encoding="utf-8")
CSS = (FRONT / "assets" / "app.css").read_text(encoding="utf-8")


def _page(client, name: str) -> str:
    c, _store = client
    r = c.get(f"/{name}")
    assert r.status_code == 200, f"/{name} {r.status_code}"
    return r.text


# ---------------------------------------------------------------------------
# 结晶分级页：铜牌闸门 + 签发钮灰态契约
# ---------------------------------------------------------------------------


def test_yi_crystal_page_gate_markup_and_grey_issue_button(client):
    html = _page(client, "crystal")
    assert 'data-sb-page="crystal"' in html
    # 主签发钮在静态首屏即带 disabled（铜牌未摘前保持灰），JS 仅在 ops 放行后解禁
    m = re.search(r'id="sb-issue-btn"[^>]*', html)
    assert m is not None and "disabled" in m.group(0)
    assert 'id="sb-crystal-plate-gate"' in html
    assert "data-sb-issue-gate" in html
    # 跨池绑证卡面板与照片框
    assert 'id="sb-bind-card-tbody"' in html
    assert 'id="sb-bind-form"' in html
    m2 = re.search(r'id="sb-bind-issue-btn"[^>]*', html)
    assert m2 is not None and "disabled" in m2.group(0)
    assert 'id="sb-inspection-photo"' in html

    # app.js 必须拉 ops 状态并据铜牌态切换禁用，且走甲的 bind-issue 端点
    assert "/api/sb12/ops/status" in APP_JS
    assert "sb-issue-btn" in APP_JS
    assert ".disabled" in APP_JS
    assert "/api/sb12/bind-issue" in APP_JS
    assert "/api/sb12/cards" in APP_JS
    # 红/绿判定只能来自服务端 match + status：错配必须走 danger 红徽
    assert "sb-badge-danger" in APP_JS
    assert "match" in APP_JS and "bound" in APP_JS
    # 作废拉黑动作真实调用整证号拉黑端点，而非只改页面角标
    assert "/api/sb12/certs/blacklist" in APP_JS
    assert "data-sb-blacklist-cert" in APP_JS

    # 灰态/铜牌/朱印样式齐备
    for token in (".sb-write-grey", ".sb-btn-disabled", ".sb-badge-danger",
                  ".sb-plate-banner", ".sb-zhusha"):
        assert token in CSS, token


def test_yi_crystal_cards_api_never_fakes_green_for_cross_pond(client):
    c, store = client
    world = build_sb12_world(store)
    login_writer(c)
    cards = c.get("/api/sb12/cards").json()["items"]
    cross = next(x for x in cards if x["card_no"] == SB12_CARD_CROSS)
    # 错池卡：对照结果必须是 false，UI 据此只能渲染红色拒绑，不得齐套假绿
    assert cross["match"] is False
    assert cross["snapshot_pond"] == SB12_POND_A
    assert cross["pond_code"] == SB12_POND_B
    assert cross["status"] == "open"
    # 同窗对读字段齐备：铜牌编号与池号在同一卡片对象
    assert cross["plate_no"] == world["plate_no"]
    assert SB12_POND_A in cross["plate_pond_codes"] and SB12_POND_B in cross["plate_pond_codes"]

    st = c.get("/api/sb12/ops/status").json()["item"]
    assert st["plate"]["status"] == "hung"
    assert st["any_write_locked"] is True
    port_a = next(p for p in st["write_ports"] if p["pond_code"] == SB12_POND_A)
    assert port_a["locked"] is True
    assert world["plate_no"] in port_a["reason"]


def test_yi_dirty_complete_set_fake_green_must_be_blacklisted_and_rendered_void(client):
    c, store = client
    world = build_sb12_world(store, dirty=True)
    login_writer(c)

    # 一键复现的双池脏证在处置前确实是「齐套假绿」：qualified=1 且未作废
    certs = c.get("/api/crystal/certs").json()["items"]
    dirty = next(x for x in certs if x["cert_code"] == SB12_DIRTY_CERT_AB)
    assert dirty["qualified"] == 1 and dirty["voided"] == 0
    assert dirty["snapshot_pond"] == SB12_POND_A  # 证挂在 A 快照上，却串进 B 池册

    # 页面处置动作：整证号拉黑 + 作废（服务端落库，不是改角标）
    r = c.post(
        "/api/sb12/certs/blacklist",
        json={"cert_code": SB12_DIRTY_CERT_AB, "reason": "saltbrine-12 错证作废整号拉黑"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["blacklist"]["cert_code"] == SB12_DIRTY_CERT_AB

    certs2 = c.get("/api/crystal/certs").json()["items"]
    dirty2 = next(x for x in certs2 if x["cert_code"] == SB12_DIRTY_CERT_AB)
    assert dirty2["voided"] == 1 and dirty2["qualified"] == 0

    st = c.get("/api/sb12/ops/status").json()["item"]
    assert SB12_DIRTY_CERT_AB in st["blacklist_today"]
    row = store.fetch_one(
        "SELECT ban_date FROM sb_sb12_cert_blacklist WHERE cert_code=?",
        (SB12_DIRTY_CERT_AB,),
    )
    assert row is not None and row["ban_date"]


# ---------------------------------------------------------------------------
# 纳潮池页：验收单编号写入备注 + 朱印冷却计时器 + 翻盖邻池册守卫
# ---------------------------------------------------------------------------


def test_yi_ponds_page_remark_accept_no_and_zhusha_cooldown(client):
    html = _page(client, "ponds")
    assert 'data-sb-page="ponds"' in html
    assert 'id="sb-plate-banner"' in html
    assert 'id="sb-pond-sb12-remark"' in html
    assert "data-sb-accept-no" in html
    assert "data-sb-zhusha-cooldown" in html
    assert 'id="sb-slip-tbody"' in html
    assert 'data-sb-write-port' in html
    assert "/api/sb12/slips/flip" in APP_JS
    assert "cooldown" in APP_JS.lower()

    c, store = client
    world = build_sb12_world(store)
    login_writer(c)

    # 验收单编号写入纳潮池页备注（A 池账 note 与 ops 备注同源可对读）
    ledgers = c.get(f"/api/tide/ledgers?pond_code={SB12_POND_A}").json()["items"]
    a_note = " ".join(x.get("note") or "" for x in ledgers)
    assert world["accept_no"] in a_note

    st = c.get("/api/sb12/ops/status").json()["item"]
    assert st["acceptance"]["accept_no"] == world["accept_no"]
    slip_a = next(s for s in st["slips"] if s["slip_no"] == SB12_SLIP_A)
    assert slip_a["pond_code"] == SB12_POND_A
    assert slip_a["cooldown_remaining_seconds"] > 0
    assert slip_a["seal_dry"] == 0

    # 计时器未归零：翻盖 B 邻池册必须被拒并落争用痕
    r = c.post(
        "/api/sb12/slips/flip",
        json={"slip_no": SB12_SLIP_A, "target_pond_code": SB12_POND_B},
    )
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "SB12_ZHUSHA_WET"
    traces = store.fetch_all(
        "SELECT kind FROM sb_sb12_contention_trace WHERE kind='zhusha_cooldown'"
    )
    assert traces


# ---------------------------------------------------------------------------
# 卤度封存页：快照主键投影与「只给主键、不改池号」契约
# ---------------------------------------------------------------------------


def test_yi_seal_page_shows_snapshot_pk_boundary(client):
    html = _page(client, "seal")
    assert 'data-sb-page="seal"' in html
    assert "<th>快照主键</th>" in html
    assert "data-sb-seal-pk-notice" in html
    # 封存页仍只消费 /api/seal/list（主键 + 只读池名），不提供改池号外键的入口
    assert "/api/seal/create" in APP_JS
    assert 'name="pond_code"' not in html
    assert 'name="pond"' not in html

    c, store = client
    build_sb12_world(store)
    login_writer(c)
    seals = c.get("/api/seal/list").json()["items"]
    a = next(s for s in seals if s["seal_code"] == "SEAL-SB12-A")
    assert a["id"] and a["pool_code"] == "NC-SB12A-EV"


# ---------------------------------------------------------------------------
# 堆坨台账页：本枪不入库，只核错证是否误串垛号
# ---------------------------------------------------------------------------


def test_yi_mounds_page_readonly_misthread_crosscheck(client):
    html = _page(client, "mounds")
    assert 'data-sb-page="mounds"' in html
    assert 'id="sb-mound-crosscheck-btn"' in html
    assert "data-sb-mound-crosscheck" in html
    assert 'id="sb-mound-crosscheck-result"' in html
    assert "data-sb-mound-crosscheck-result" in html
    assert "/api/sb12/mound-crosscheck" in APP_JS

    c, store = client
    world = build_sb12_world(store, dirty=True)
    login_writer(c)
    mound_before = store.fetch_one("SELECT COUNT(*) c FROM sb_salt_mound")["c"]
    r = c.get(f"/api/sb12/mound-crosscheck?cert_code={SB12_DIRTY_CERT_AB}")
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert item["mis_threaded"] is True
    assert any("SB12-B" in slot for slot in item["yard_slots"])
    assert item["snapshot_pond"] == SB12_POND_A
    # 只读核对：堆坨表行数不变（本枪不入库）
    mound_after = store.fetch_one("SELECT COUNT(*) c FROM sb_salt_mound")["c"]
    assert mound_after == mound_before
    assert world["dirty_mound_code"] in [m["mound_code"] for m in item["mounds"]]


# ---------------------------------------------------------------------------
# 蒸发采集页：本枪不采点，末核错证旁证条
# ---------------------------------------------------------------------------


def test_yi_evaporate_page_corroboration_strip_readonly(client):
    html = _page(client, "evaporate")
    assert 'data-sb-page="evaporate"' in html
    assert 'id="sb-corroboration-btn"' in html
    assert "data-sb-corroboration" in html
    assert 'id="sb-corroboration-result"' in html
    assert "data-sb-corroboration-strip" in html
    assert "/api/sb12/cert-corroboration" in APP_JS

    c, store = client
    build_sb12_world(store, dirty=True)
    login_writer(c)
    evap_before = store.fetch_one("SELECT COUNT(*) c FROM sb_evap_reading")["c"]
    r = c.get(f"/api/sb12/cert-corroboration?cert_code={SB12_DIRTY_CERT_AB}")
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    stages = " ".join(str(s.get("value", "")) + str(s.get("label", "")) for s in item["strip"])
    assert "NC-SB12A-EV" in stages          # A 池蒸发采集点
    assert "SEAL-SB12-A" in stages          # A 池卤度快照主键/封存号
    assert any(t["kind"] == "cross_pond_mismatch" for t in item["traces"]) or item["mismatch_found"]
    evap_after = store.fetch_one("SELECT COUNT(*) c FROM sb_evap_reading")["c"]
    assert evap_after == evap_before        # 本枪不采点


# ---------------------------------------------------------------------------
# 盐政抽查留影：朱印与池号必须同框（同一 SVG frame）
# ---------------------------------------------------------------------------


def test_yi_inspection_photo_zhusha_and_pond_same_frame(client):
    c, store = client
    build_sb12_world(store)
    login_writer(c)
    r = c.get(f"/api/sb12/inspection-photo/{SB12_CARD_CROSS}")
    assert r.status_code == 200, r.text
    photo = r.json()["item"]
    svg = photo["svg"]
    assert "朱印" in svg
    assert SB12_POND_A in svg and SB12_POND_B in svg
    # 同一个 <svg> 根框内同框：XML 可解析且所有文本节点都在同一棵树
    root = ET.fromstring(svg)
    texts = "".join(root.itertext())
    assert "朱印" in texts and SB12_POND_A in texts and SB12_POND_B in texts
    assert photo["same_frame"] is True

    rsvg = c.get(f"/api/sb12/inspection-photo-svg/{SB12_CARD_CROSS}")
    assert rsvg.status_code == 200
    assert "image/svg+xml" in rsvg.headers["content-type"]
