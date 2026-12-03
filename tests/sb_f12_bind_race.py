"""saltbrine-12 争用失败测：争用面「跨池绑证卡」。

核法：
  1. 同一张【同池正绑】卡被两个并发请求同时绑定 -> 原子认领只许一个胜者，
     另一个必须 409/PolicyViolation，正式证只增一张；若双绑皆过，本测必须红。
  2. 同一张【跨池误绑】卡并发双请求 -> 两个都必须在池号断言处失败，正式证零增，
     争用痕齐备（与 race_sb_f12_bind_cross_pond.py 的 HTTP 双请求同构）。
  3. 端到端跑并发双请求脚本，脚本以 GUARDED 退出码 0 收口；
     若脚本里双绑皆过，脚本退出码非 0，本测红。
"""
from __future__ import annotations

import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.bind_compare import BindingCompareService
from backend.identity import OperatorProfile
from backend.policy import PolicyViolation
from backend.sb12_ops import WorkStopService
from backend.sb12_world import (
    SB12_CARD_CROSS,
    SB12_CARD_RACE,
    build_sb12_world,
)
from backend.store import SaltbrineStore

ROOT = Path(__file__).resolve().parent.parent
RACE_SCRIPT = ROOT / "race_sb_f12_bind_cross_pond.py"
SEED = ROOT / "fixtures" / "seed.json"

ACTOR = OperatorProfile(
    id=1, username="salter", role="writer", display_name="晒盐员·韩潮"
)


def _open_plate(store, world) -> None:
    ops = WorkStopService(store)
    ops.sign_acceptance(ACTOR, world["accept_no"], "worker", "钉板匠·铁柱")
    ops.sign_acceptance(ACTOR, world["accept_no"], "inspector", "盐政抽查·裴巡")
    ops.remove_plate(ACTOR, world["plate_no"], world["accept_no"])


def test_race_matching_card_concurrent_double_bind_single_winner(tmp_path):
    db = str(tmp_path / "race_bind.db")
    store = SaltbrineStore(db)
    store.load_seed_file(SEED)
    world = build_sb12_world(store)
    _open_plate(store, world)
    svc = BindingCompareService(store)

    results: list[tuple[str, str]] = []
    barrier = threading.Barrier(2)

    def one_bind() -> tuple[str, str]:
        barrier.wait(timeout=10)
        try:
            row = svc.bind_and_issue(
                ACTOR,
                card_no=SB12_CARD_RACE,
                grade_class="一级",
                net_ton=8.0,
                moisture_pct=0.2,
            )
            return ("ok", str(row["id"]))
        except PolicyViolation as exc:
            return ("err", exc.code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _i: one_bind(), range(2)))

    oks = [r for r in results if r[0] == "ok"]
    errs = [r for r in results if r[0] == "err"]
    # 双绑皆过 = 红：这里必须恰好一个胜者
    assert len(oks) == 1, f"跨池绑证卡双绑结果异常: {results}"
    assert len(errs) == 1
    assert errs[0][1] in {"SB12_CARD_ALREADY_BOUND", "SB12_GRADE_DUP"}

    certs = store.fetch_all(
        "SELECT id FROM sb_crystal_grade WHERE brine_seal_id=?",
        (world["seal_a_id"],),
    )
    assert len(certs) == 1  # 正式证只增一张
    card = store.fetch_one(
        "SELECT status, bound_cert_id FROM sb_sb12_bind_card WHERE card_no=?",
        (SB12_CARD_RACE,),
    )
    assert card["status"] == "bound"
    assert card["bound_cert_id"] == int(oks[0][1])
    traces = store.fetch_all(
        "SELECT kind FROM sb_sb12_contention_trace WHERE kind='double_bind'"
    )
    assert traces  # 败者争用落痕


def test_race_cross_pond_card_concurrent_double_request_both_rejected(tmp_path):
    db = str(tmp_path / "race_cross.db")
    store = SaltbrineStore(db)
    store.load_seed_file(SEED)
    world = build_sb12_world(store)  # 铜牌仍悬挂，但池号断言先于铜牌闸门
    svc = BindingCompareService(store)

    before = store.fetch_one("SELECT COUNT(*) c FROM sb_crystal_grade")["c"]
    results: list[str] = []
    barrier = threading.Barrier(2)

    def one_cross() -> str:
        barrier.wait(timeout=10)
        try:
            svc.bind_and_issue(
                ACTOR,
                card_no=SB12_CARD_CROSS,
                grade_class="一级",
                net_ton=7.0,
                moisture_pct=0.2,
            )
            return "PASS"  # 误绑竟通过 —— 必须红
        except PolicyViolation as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _i: one_cross(), range(2)))

    assert results == ["SB12_CROSS_POND_BIND", "SB12_CROSS_POND_BIND"], results
    after = store.fetch_one("SELECT COUNT(*) c FROM sb_crystal_grade")["c"]
    assert after == before  # 正式证零增
    traces = store.fetch_all(
        "SELECT COUNT(*) c FROM sb_sb12_contention_trace "
        "WHERE card_no=? AND kind='cross_pond_mismatch'",
        (SB12_CARD_CROSS,),
    )
    assert traces[0]["c"] >= 2


def test_race_http_script_guards_double_bind(tmp_path):
    assert RACE_SCRIPT.is_file(), "race_sb_f12_bind_cross_pond.py 必须存在"
    db_path = tmp_path / "race_http.db"
    proc = subprocess.run(
        [
            sys.executable,
            str(RACE_SCRIPT),
            "--db",
            str(db_path),
            "--timeout",
            "90",
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"并发双请求脚本未守住争用:\n{output}"
    assert "RACE_SB12_RESULT=GUARDED" in output, output
    assert "CROSS_POND_BIND" in output
