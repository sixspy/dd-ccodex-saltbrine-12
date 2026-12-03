#!/usr/bin/env python3
"""saltbrine-12 并发双请求脚本：核「跨池绑证卡」争用面。

用法：
    python race_sb_f12_bind_cross_pond.py [--db /tmp/race.db] [--port 0] [--timeout 90]

流程（真实 uvicorn + 两个并发 HTTP 请求）：
  阶段一：对误绑卡 SB12-CARD-012（A池快照 -> B池卡面）同时发两个签发请求，
          甲口径下两者都必须在池号同事务断言处 409 SB12_CROSS_POND_BIND，正式证零增；
  阶段二：双签验收并摘除停工铜牌后，对同池正绑争用卡 SB12-CARD-RACE 同时发两个请求，
          原子认领只许一个 200，另一个必须 409 SB12_CARD_ALREADY_BOUND（双绑皆过即红）。

收口打印 RACE_SB12_RESULT=GUARDED 并退出 0；任一 invariant 被突破打印 BREACH 退出 1。
pytest tests/sb_f12_bind_race.py::test_race_http_script_guards_double_bind 会拉起本脚本。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from backend.sb12_world import (  # noqa: E402
    SB12_ACCEPT_NO,
    SB12_CARD_CROSS,
    SB12_CARD_RACE,
    SB12_PLATE_NO,
    build_sb12_world,
)
from backend.store import SaltbrineStore  # noqa: E402

SEED_PATH = ROOT / "fixtures" / "seed.json"


def pick_free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def wait_health(base: str, timeout_s: int, log_path: Path) -> None:
    deadline = time.time() + timeout_s
    last_err = ""
    while time.time() < deadline:
        try:
            r = httpx.get(base + "/api/health", timeout=2)
            if r.status_code == 200 and r.json().get("status") == "ok":
                return
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(0.4)
    raise RuntimeError(f"uvicorn 未在 {timeout_s}s 内就绪：{last_err}；日志见 {log_path}")


def concurrent_posts(url: str, payload: dict, token: str, workers: int = 2):
    """Barrier 对齐的并发双请求，返回 [(index, status_code, code_or_none, body), ...]。"""
    barrier = threading.Barrier(workers)
    headers = {"X-Saltbrine-Token": token, "Content-Type": "application/json"}

    def one(idx: int):
        barrier.wait(timeout=15)
        try:
            r = httpx.post(url, json=payload, headers=headers, timeout=30)
            code = None
            try:
                detail = r.json().get("detail")
                if isinstance(detail, dict):
                    code = detail.get("code")
            except Exception:  # noqa: BLE001
                pass
            return idx, r.status_code, code, r.text[:400]
        except Exception as exc:  # noqa: BLE001
            return idx, -1, "CLIENT_ERROR", str(exc)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, range(workers)))


def db_counts(db_path: str) -> dict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        total_certs = conn.execute("SELECT COUNT(*) AS c FROM sb_crystal_grade").fetchone()["c"]
        cross_card = conn.execute(
            "SELECT status, bound_cert_id FROM sb_sb12_bind_card WHERE card_no=?",
            (SB12_CARD_CROSS,),
        ).fetchone()
        race_card = conn.execute(
            "SELECT status, bound_cert_id FROM sb_sb12_bind_card WHERE card_no=?",
            (SB12_CARD_RACE,),
        ).fetchone()
        cross_traces = conn.execute(
            "SELECT COUNT(*) AS c FROM sb_sb12_contention_trace "
            "WHERE card_no=? AND kind='cross_pond_mismatch'",
            (SB12_CARD_CROSS,),
        ).fetchone()["c"]
        double_traces = conn.execute(
            "SELECT COUNT(*) AS c FROM sb_sb12_contention_trace WHERE kind='double_bind'"
        ).fetchone()["c"]
        return {
            # 甲口径：误绑卡自身永远 rejected 且从未绑定任何正式证
            "cross_card_status": cross_card["status"] if cross_card else None,
            "cross_card_bound_cert": cross_card["bound_cert_id"] if cross_card else None,
            "total_certs": total_certs,
            "cross_mismatch_traces": cross_traces,
            "double_bind_traces": double_traces,
            "race_card_status": race_card["status"] if race_card else None,
            "race_card_bound_cert": race_card["bound_cert_id"] if race_card else None,
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="saltbrine-12 跨池绑证卡并发双请求争用脚本")
    parser.add_argument("--db", default=None, help="SQLite 路径（默认临时库）")
    parser.add_argument("--port", type=int, default=0, help="监听端口（0=自动选空闲端口）")
    parser.add_argument("--timeout", type=int, default=90, help="服务就绪/请求超时秒数")
    args = parser.parse_args(argv)

    db_path = args.db or str(Path(tempfile.mkdtemp(prefix="sb12-race-")) / "race.db")
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(db_path):
        os.remove(db_path)

    print(f"[race-sb12] db={db_path}")
    store = SaltbrineStore(db_path)
    store.load_seed_file(SEED_PATH)
    world = build_sb12_world(store)
    print(f"[race-sb12] 夹具就绪：A池={world['pond_a']} 快照主键={world['seal_a_id']}，"
          f"B池={world['pond_b']}，误绑卡={SB12_CARD_CROSS}，铜牌={SB12_PLATE_NO}")

    port = args.port or pick_free_port()
    base = f"http://127.0.0.1:{port}"
    log_path = Path(db_path + ".uvicorn.log")
    log_fh = open(log_path, "wb")
    env = os.environ.copy()
    env["SALTBRINE_DB"] = db_path
    env["SALTBRINE_PORT"] = str(port)
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT),
        env=env,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
    )
    breach = False
    try:
        wait_health(base, args.timeout, log_path)
        print(f"[race-sb12] uvicorn 就绪 {base}（日志 {log_path}）")

        login = httpx.post(
            base + "/api/auth/login",
            json={"username": "salter", "password": "brine-demo"},
            timeout=15,
        )
        login.raise_for_status()
        token = login.json()["token"]
        headers = {"X-Saltbrine-Token": token}

        def call(method: str, path: str, payload: dict | None = None):
            r = httpx.request(method, base + path, json=payload, headers=headers, timeout=30)
            try:
                detail = r.json().get("detail")
                code = detail.get("code") if isinstance(detail, dict) else None
            except Exception:  # noqa: BLE001
                code = None
            return r.status_code, code, r.text[:300]

        # ---- 阶段一：跨池误绑卡并发双请求（必须双双被池号断言拒绝） ----
        print("[race-sb12] 阶段一：SB12-CARD-012 跨池误绑 并发双请求 ...")
        phase1 = concurrent_posts(
            base + "/api/sb12/bind-issue",
            {"card_no": SB12_CARD_CROSS, "grade_class": "一级",
             "net_ton": 7.0, "moisture_pct": 0.2},
            token,
        )
        for idx, status, code, body in phase1:
            print(f"[race-sb12]   req{idx + 1}: HTTP {status} code={code}")
        cross_rejected = sum(
            1 for _, status, code, _ in phase1
            if status == 409 and code == "SB12_CROSS_POND_BIND"
        )
        if cross_rejected != 2:
            breach = True
            print("[race-sb12]   !! 跨池误绑双请求未被双双拒绝（双绑/误签皆过）-> BREACH")

        # ---- 整改通路：双签验收 + 摘铜牌（缺签拒摘已由 pytest 覆盖） ----
        s1 = call("POST", "/api/sb12/acceptance/sign",
                  {"accept_no": SB12_ACCEPT_NO, "slot": "worker", "signer_name": "钉板匠·铁柱"})
        s2 = call("POST", "/api/sb12/acceptance/sign",
                  {"accept_no": SB12_ACCEPT_NO, "slot": "inspector", "signer_name": "盐政抽查·裴巡"})
        s3 = call("POST", "/api/sb12/plate/remove",
                  {"plate_no": SB12_PLATE_NO, "accept_no": SB12_ACCEPT_NO})
        print(f"[race-sb12] 双签/摘牌: worker={s1[0]} inspector={s2[0]} remove={s3[0]}({s3[1]})")
        if s3[0] != 200:
            breach = True
            print(f"[race-sb12]   !! 双签后摘牌失败: {s3[2]}")

        # ---- 阶段二：同池正绑争用卡并发双请求（只许一个胜者） ----
        print("[race-sb12] 阶段二：SB12-CARD-RACE 同池正绑 并发双请求 ...")
        phase2 = concurrent_posts(
            base + "/api/sb12/bind-issue",
            {"card_no": SB12_CARD_RACE, "grade_class": "一级",
             "net_ton": 8.0, "moisture_pct": 0.2},
            token,
        )
        for idx, status, code, body in phase2:
            print(f"[race-sb12]   req{idx + 1}: HTTP {status} code={code}")
        winners = [p for p in phase2 if p[1] == 200]
        losers = [p for p in phase2 if p[1] == 409 and p[2] in
                  ("SB12_CARD_ALREADY_BOUND", "SB12_GRADE_DUP")]
        single_winner = len(winners) == 1 and len(losers) == 1
        if not single_winner:
            breach = True
            print("[race-sb12]   !! 跨池绑证卡双绑未被原子认领（双绑皆过）-> BREACH")

        counts = db_counts(db_path)
        print(f"[race-sb12] 落库核对: {json.dumps(counts, ensure_ascii=False)}")
        if counts["cross_card_status"] != "rejected" or counts["cross_card_bound_cert"] is not None:
            breach = True
            print("[race-sb12]   !! 误绑卡未保持 rejected/零绑证（甲口径正式证零增被破坏）-> BREACH")
        if counts["cross_mismatch_traces"] < 2:
            breach = True
            print("[race-sb12]   !! 跨池池号校验失败争用痕不足 2 条 -> BREACH")
        if counts["race_card_status"] != "bound" or not counts["race_card_bound_cert"]:
            breach = True
            print("[race-sb12]   !! 争用卡未形成唯一 bound 落证 -> BREACH")

        result = "BREACH" if breach else "GUARDED"
        print(f"RACE_SB12_RESULT={result} cross_rejected={cross_rejected}/2 "
              f"single_winner={1 if single_winner else 0} "
              f"cross_traces={counts['cross_mismatch_traces']} double_traces={counts['double_bind_traces']}")
        return 1 if breach else 0
    except Exception as exc:  # noqa: BLE001
        print(f"[race-sb12] 脚本异常: {exc}")
        try:
            print(log_path.read_text(encoding="utf-8", errors="replace")[-2000:])
        except Exception:  # noqa: BLE001
            pass
        print("RACE_SB12_RESULT=ERROR")
        return 2
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
        log_fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
