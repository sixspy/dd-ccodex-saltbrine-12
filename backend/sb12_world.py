"""saltbrine-12 跨池误绑一键夹具。

叙事锚点：盐政抽查见 A 池快照朱印盖进 B 池册（编号 saltbrine-12），
渡板翘起双池停工。本模块在任意 SaltbrineStore 上幂等铺出：

  A 池 NC-SB12A：纳潮账 -> 蒸发采集 NC-SB12A-EV -> 卤度快照 SEAL-SB12-A
  B 池 NC-SB12B：纳潮账 -> 蒸发采集 NC-SB12B-EV -> 卤度快照 SEAL-SB12-B
  跨池绑证卡 SB12-CARD-012：卡面 B 池，却指向 A 池快照（误绑卡，争用面）
  同池正绑卡 SB12-CARD-OKA / OKB / RACE
  停工铜牌 SB12-PLATE-012（同窗对读 A、B 池号）
  渡板钉平验收单 SB12-ACC-012（默认零签，缺签则双池写口灰）
  联绑册竹简 SB12-SLIP-A（A 池朱印未干冷却）/ SB12-SLIP-B
  dirty=True 时再铺双池脏证与误串 B 垛号的脏坨（一键复现双池脏证）。

卤度封存链路只产生快照主键（sb_brine_seal.id）；本夹具不改写任何池号外键。
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from backend.store import SaltbrineStore

CASE_NO = "saltbrine-12"

SB12_PLATE_NO = "SB12-PLATE-012"
SB12_ACCEPT_NO = "SB12-ACC-012"

SB12_CARD_CROSS = "SB12-CARD-012"   # A 池快照 -> B 池卡面（误绑）
SB12_CARD_OK_A = "SB12-CARD-OKA"   # A 池快照 -> A 池卡面（正绑）
SB12_CARD_OK_B = "SB12-CARD-OKB"   # B 池快照 -> B 池卡面（正绑）
SB12_CARD_RACE = "SB12-CARD-RACE"  # 并发双绑争用卡（A->A）

SB12_SLIP_A = "SB12-SLIP-A"
SB12_SLIP_B = "SB12-SLIP-B"

SB12_POND_A = "NC-SB12A"
SB12_POND_B = "NC-SB12B"
SB12_EVAP_A = "NC-SB12A-EV"
SB12_EVAP_B = "NC-SB12B-EV"
SB12_SEAL_A_CODE = "SEAL-SB12-A"
SB12_SEAL_B_CODE = "SEAL-SB12-B"

SB12_DIRTY_CERT_AB = "CERT-SB12-DIRTY-AB"  # A 快照误绑 B 册的脏证
SB12_DIRTY_CERT_BA = "CERT-SB12-DIRTY-BA"  # B 快照误绑 A 册的脏证
SB12_DIRTY_MOUND_CODE = "MOUND-SB12-DIRTY"
SB12_DIRTY_YARD_SLOT = "YK-SB12-B-垛-09"

SB12_COOLDOWN_SECONDS = 600

SEED_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "seed.json"


def _utc_now() -> datetime:
    return datetime.utcnow().replace(microsecond=0)


def _iso(dt: datetime) -> str:
    return dt.isoformat() + "Z"


def _ensure_id(store: SaltbrineStore, sql: str, params: tuple, lookup_sql: str, lookup_params: tuple) -> int:
    existing = store.fetch_one(lookup_sql, lookup_params)
    if existing:
        return int(existing["id"])
    return store.execute(sql, params)


def build_sb12_world(
    store: SaltbrineStore,
    *,
    dirty: bool = False,
    cooldown_active: bool = True,
) -> Dict[str, Any]:
    """在给定库上铺设 saltbrine-12 世界，返回全部业务编号与主键。"""
    now = _utc_now()
    now_iso = _iso(now)
    if cooldown_active:
        cooldown_until_a = _iso(now + timedelta(seconds=SB12_COOLDOWN_SECONDS))
        seal_dry_a = 0
    else:
        cooldown_until_a = _iso(now - timedelta(seconds=120))
        seal_dry_a = 1
    cooldown_until_b = _iso(now - timedelta(seconds=120))

    # ---- A / B 纳潮池账（验收单编号与朱印冷却时间写入 A 池备注） ----
    note_a = (
        f"{CASE_NO} 盐政抽查留影；渡板钉平验收单 {SB12_ACCEPT_NO}（须双签，缺签双池写口灰）；"
        f"渡板翘起双池停工；A池朱印未干冷却至 {cooldown_until_a}，计时器未归零禁翻盖邻池册"
    )
    tide_a_id = _ensure_id(
        store,
        """
        INSERT INTO sb_tide_ledger(
            pond_code, tide_date, inflow_cubic, salinity_start, salinity_end,
            recorder, note, created_at
        ) VALUES (?,?,?,?,?,?,?,?)
        """,
        (SB12_POND_A, "2026-12-03", 620.5, 2.0, 3.3, "晒盐员·韩潮", note_a, now_iso),
        "SELECT id FROM sb_tide_ledger WHERE pond_code=? AND note LIKE ?",
        (SB12_POND_A, f"%{SB12_ACCEPT_NO}%"),
    )
    tide_b_id = _ensure_id(
        store,
        """
        INSERT INTO sb_tide_ledger(
            pond_code, tide_date, inflow_cubic, salinity_start, salinity_end,
            recorder, note, created_at
        ) VALUES (?,?,?,?,?,?,?,?)
        """,
        (SB12_POND_B, "2026-12-03", 580.0, 2.1, 3.1, "晒盐员·韩潮",
         f"{CASE_NO} B池册；与A池朱印分池，不得混盖", now_iso),
        "SELECT id FROM sb_tide_ledger WHERE pond_code=? AND note LIKE ?",
        (SB12_POND_B, f"%{CASE_NO}%"),
    )

    # ---- 蒸发采集（本夹具只铺数据；蒸发采集页本枪不采点） ----
    evap_a_id = _ensure_id(
        store,
        """
        INSERT INTO sb_evap_reading(
            pool_code, sampled_at, brix_value, surface_temp_c, humidity_pct,
            refract_source, operator_name, tide_ledger_id, humidity_source
        ) VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (SB12_EVAP_A, "2026-12-03T10:05:00Z", 20.6, 31.2, 54.0,
         "manual", "晒盐员·韩潮", tide_a_id, "manual"),
        "SELECT id FROM sb_evap_reading WHERE pool_code=?",
        (SB12_EVAP_A,),
    )
    evap_b_id = _ensure_id(
        store,
        """
        INSERT INTO sb_evap_reading(
            pool_code, sampled_at, brix_value, surface_temp_c, humidity_pct,
            refract_source, operator_name, tide_ledger_id, humidity_source
        ) VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (SB12_EVAP_B, "2026-12-03T10:20:00Z", 19.8, 30.0, 56.0,
         "manual", "晒盐员·韩潮", tide_b_id, "manual"),
        "SELECT id FROM sb_evap_reading WHERE pool_code=?",
        (SB12_EVAP_B,),
    )

    # ---- 卤度快照：封存服务只产出快照主键（seal id），不带池号外键写入口 ----
    seal_a_id = _ensure_id(
        store,
        """
        INSERT INTO sb_brine_seal(
            seal_code, evap_reading_id, sealed_at, sealed_brix, witness, status
        ) VALUES (?,?,?,?,?, 'sealed')
        """,
        (SB12_SEAL_A_CODE, evap_a_id, "2026-12-03T12:00:00Z", 20.6, "质检·周岚"),
        "SELECT id FROM sb_brine_seal WHERE seal_code=?",
        (SB12_SEAL_A_CODE,),
    )
    seal_b_id = _ensure_id(
        store,
        """
        INSERT INTO sb_brine_seal(
            seal_code, evap_reading_id, sealed_at, sealed_brix, witness, status
        ) VALUES (?,?,?,?,?, 'sealed')
        """,
        (SB12_SEAL_B_CODE, evap_b_id, "2026-12-03T12:10:00Z", 19.8, "质检·周岚"),
        "SELECT id FROM sb_brine_seal WHERE seal_code=?",
        (SB12_SEAL_B_CODE,),
    )

    # ---- 停工铜牌（编号与 A/B 池号同窗对读） ----
    store.execute(
        """
        INSERT OR IGNORE INTO sb_sb12_stop_plate(
            plate_no, pond_codes, status, reason, hung_at, removed_at, accept_no, actor
        ) VALUES (?,?, 'hung', ?, ?, NULL, ?, '盐政抽查·裴巡')
        """,
        (
            SB12_PLATE_NO,
            f"{SB12_POND_A},{SB12_POND_B}",
            "渡板翘起，双池停工（saltbrine-12）；A池快照朱印误盖B池册",
            "2026-12-03T12:30:00Z",
            SB12_ACCEPT_NO,
        ),
    )

    # ---- 渡板钉平验收单：默认双签全缺（缺签 -> 双池写口灰，禁摘牌） ----
    store.execute(
        """
        INSERT OR IGNORE INTO sb_sb12_board_acceptance(
            accept_no, plate_no, board_fixed, sign_worker, sign_inspector,
            signed_at_worker, signed_at_inspector, created_at
        ) VALUES (?,?,0,NULL,NULL,NULL,NULL,?)
        """,
        (SB12_ACCEPT_NO, SB12_PLATE_NO, now_iso),
    )

    # ---- 联绑册竹简：朱砂分池；A 简朱印未干，冷却未归零禁翻盖 B 邻池册 ----
    store.execute(
        """
        INSERT OR IGNORE INTO sb_sb12_joint_slip(
            slip_no, pond_code, card_no, zhusha_mark, stamped_at,
            cooldown_seconds, cooldown_until, seal_dry, actor, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            SB12_SLIP_A, SB12_POND_A, SB12_CARD_CROSS, "朱印·A池·SB12",
            "2026-12-03T12:25:00Z", SB12_COOLDOWN_SECONDS, cooldown_until_a,
            seal_dry_a, "盐政抽查·裴巡", now_iso,
        ),
    )
    store.execute(
        """
        INSERT OR IGNORE INTO sb_sb12_joint_slip(
            slip_no, pond_code, card_no, zhusha_mark, stamped_at,
            cooldown_seconds, cooldown_until, seal_dry, actor, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?)
        """,
        (
            SB12_SLIP_B, SB12_POND_B, SB12_CARD_OK_B, "朱印·B池·SB12",
            "2026-12-03T11:00:00Z", SB12_COOLDOWN_SECONDS, cooldown_until_b,
            1, "晒盐员·韩潮", now_iso,
        ),
    )

    # ---- 跨池绑证卡（争用面） ----
    def _card(card_no: str, pond_code: str, seal_id: int) -> None:
        store.execute(
            """
            INSERT OR IGNORE INTO sb_sb12_bind_card(
                card_no, pond_code, seal_id, plate_no, status, created_at
            ) VALUES (?,?,?,?, 'open', ?)
            """,
            (card_no, pond_code, seal_id, SB12_PLATE_NO, now_iso),
        )

    _card(SB12_CARD_CROSS, SB12_POND_B, seal_a_id)   # 误绑：A 快照 + B 卡面
    _card(SB12_CARD_OK_A, SB12_POND_A, seal_a_id)    # 正绑 A
    _card(SB12_CARD_OK_B, SB12_POND_B, seal_b_id)    # 正绑 B
    _card(SB12_CARD_RACE, SB12_POND_A, seal_a_id)    # 并发争用

    world: Dict[str, Any] = {
        "case_no": CASE_NO,
        "db_path": store.db_path,
        "plate_no": SB12_PLATE_NO,
        "accept_no": SB12_ACCEPT_NO,
        "pond_a": SB12_POND_A,
        "pond_b": SB12_POND_B,
        "evap_a": SB12_EVAP_A,
        "evap_b": SB12_EVAP_B,
        "seal_a_code": SB12_SEAL_A_CODE,
        "seal_b_code": SB12_SEAL_B_CODE,
        "seal_a_id": seal_a_id,
        "seal_b_id": seal_b_id,
        "tide_a_id": tide_a_id,
        "tide_b_id": tide_b_id,
        "evap_a_id": evap_a_id,
        "evap_b_id": evap_b_id,
        "card_cross": SB12_CARD_CROSS,
        "card_ok_a": SB12_CARD_OK_A,
        "card_ok_b": SB12_CARD_OK_B,
        "card_race": SB12_CARD_RACE,
        "slip_a": SB12_SLIP_A,
        "slip_b": SB12_SLIP_B,
        "cooldown_until_a": cooldown_until_a,
        "dirty_cert_ab": SB12_DIRTY_CERT_AB,
        "dirty_cert_ba": SB12_DIRTY_CERT_BA,
        "dirty_mound_code": SB12_DIRTY_MOUND_CODE,
        "dirty_yard_slot": SB12_DIRTY_YARD_SLOT,
    }

    if dirty:
        world.update(_seed_dirty_dual_pond(store))

    return world


def _seed_dirty_dual_pond(store: SaltbrineStore) -> Dict[str, Any]:
    """一键复现双池脏证：两张跨池错证 + 一张误串 B 垛号的脏坨（直接落库的既成污染）。"""
    seal_a = store.fetch_one(
        "SELECT id FROM sb_brine_seal WHERE seal_code=?", (SB12_SEAL_A_CODE,)
    )["id"]
    seal_b = store.fetch_one(
        "SELECT id FROM sb_brine_seal WHERE seal_code=?", (SB12_SEAL_B_CODE,)
    )["id"]

    cert_ab = store.fetch_one(
        "SELECT id FROM sb_crystal_grade WHERE cert_code=?", (SB12_DIRTY_CERT_AB,)
    )
    if cert_ab:
        cert_ab_id = int(cert_ab["id"])
    else:
        cert_ab_id = store.execute(
            """
            INSERT INTO sb_crystal_grade(
                cert_code, brine_seal_id, grade_class, net_ton, moisture_pct,
                issued_at, issuer, qualified, voided
            ) VALUES (?,?,?,?,?,?,?,1,0)
            """,
            (
                SB12_DIRTY_CERT_AB, seal_a, "一级", 12.0, 0.22,
                "2026-12-03T09:12:00Z", "误绑链路·朱印盖B册",
            ),
        )
    cert_ba = store.fetch_one(
        "SELECT id FROM sb_crystal_grade WHERE cert_code=?", (SB12_DIRTY_CERT_BA,)
    )
    if not cert_ba:
        store.execute(
            """
            INSERT INTO sb_crystal_grade(
                cert_code, brine_seal_id, grade_class, net_ton, moisture_pct,
                issued_at, issuer, qualified, voided
            ) VALUES (?,?,?,?,?,?,?,1,0)
            """,
            (
                SB12_DIRTY_CERT_BA, seal_b, "一级", 8.0, 0.2,
                "2026-12-03T09:40:00Z", "误绑链路·朱印盖A册",
            ),
        )

    mound = store.fetch_one(
        "SELECT id FROM sb_salt_mound WHERE mound_code=?", (SB12_DIRTY_MOUND_CODE,)
    )
    if not mound:
        store.execute(
            """
            INSERT INTO sb_salt_mound(
                mound_code, yard_slot, grade_cert_id, stacked_ton, remain_ton,
                stacked_at, stacker
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (
                SB12_DIRTY_MOUND_CODE, SB12_DIRTY_YARD_SLOT, cert_ab_id,
                12.0, 12.0, "2026-12-03T15:00:00Z", "误串垛·台账",
            ),
        )
    return {"dirty_cert_ab_id": cert_ab_id}


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="saltbrine-12 跨池误绑夹具一键复现")
    parser.add_argument("--db", default=None, help="SQLite 路径（默认 SALTBRINE_DB 或 data/saltbrine.db）")
    parser.add_argument("--dirty", action="store_true", help="同时铺设双池脏证与误串垛")
    args = parser.parse_args(argv)

    import os

    db_path = args.db or os.environ.get("SALTBRINE_DB")
    store = SaltbrineStore(db_path) if db_path else SaltbrineStore()
    if SEED_PATH.is_file():
        store.load_seed_file(SEED_PATH)
    world = build_sb12_world(store, dirty=args.dirty or True)
    print(json.dumps({"ok": True, "world": world}, ensure_ascii=False, indent=2))
    print("[sb12-world] 一键复现完成：A池快照 -> B池绑证卡；双池脏证已铺设（--dirty 默认开）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
