"""saltbrine-12 绑定对照服务（甲写法 · 本仓库唯一落库正确性口径）。

甲口径（钉死，禁止半写乙的影子绑证匣/校正升正两路）：
    签发结晶证前，在【同一个 SQLite 事务】内完成：
      1. 跨池绑证卡装载；
      2. 卤度快照主键 -> 蒸发采集 -> 纳潮池账的外键链只读校验；
      3. 断言「快照解析池号 == 绑证卡卡面池号」；
      4. 停工铜牌闸门；
      5. 绑证卡原子认领（条件 UPDATE，争用面双绑只许一个胜者）；
      6. 分级质量与快照状态校验；
      7. 正式结晶证 INSERT。
    任一步失败 -> 事务回滚 -> 正式证零增；失败原因经独立事务落
    sb_sb12_contention_trace 争用痕并镜像 sb_audit_trail 编年。

职责边界：
    - 卤度封存服务只提供快照主键（sb_brine_seal.id），本服务只读解析池号，
      绝不 UPDATE sb_brine_seal / 不改池号外键、不手工改写 A 池快照主键；
    - 纳潮池账服务只见证池锁态，不替本服务放行绑证；
    - 本服务不实现影子匣，误绑没有「先沉底再升正」的第二条写路。
"""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime
from typing import Any, Dict, List, Optional

from backend.bindings import StoreBindingMixin
from backend.identity import OperatorProfile
from backend.policy import BrinePolicy, PolicyViolation
from backend.store import SaltbrineStore

# ---- 业务错误码（HTTP 409 detail.code 与测试共同契约） ----
CROSS_POND_CODE = "SB12_CROSS_POND_BIND"
SNAPSHOT_FK_CODE = "SB12_SNAPSHOT_FK"
CARD_MISSING_CODE = "SB12_CARD_MISSING"
CARD_BOUND_CODE = "SB12_CARD_ALREADY_BOUND"
CARD_NOT_OPEN_CODE = "SB12_CARD_NOT_OPEN"
PLATE_LOCKED_CODE = "SB12_PLATE_LOCKED"
BLACKLIST_CODE = "SB12_CERT_BLACKLIST"
GRADE_DUP_CODE = "SB12_GRADE_DUP"

_SNAPSHOT_CHAIN_SQL = """
SELECT s.id AS seal_id, s.seal_code, s.status AS seal_status,
       s.evap_reading_id, s.sealed_brix,
       e.id AS evap_id, e.pool_code AS evap_pool, e.sampled_at, e.brix_value,
       e.tide_ledger_id,
       t.pond_code AS tide_pond, t.tide_date
FROM sb_brine_seal s
JOIN sb_evap_reading e ON e.id = s.evap_reading_id
LEFT JOIN sb_tide_ledger t ON t.id = e.tide_ledger_id
WHERE s.id = ?
"""

_POND_TOKEN_RE = re.compile(r"SB12-?([AB])(?![A-Za-z0-9])")


def _norm(code: Optional[str]) -> str:
    return (code or "").strip().upper()


def sb12_pond_token(code: Optional[str]) -> Optional[str]:
    """从池号/垛位文本中抽取 SB12-A / SB12-B 池别标记。"""
    if not code:
        return None
    m = _POND_TOKEN_RE.search(code.upper())
    return m.group(1) if m else None


def _trace_no() -> str:
    return "TRACE-SB12-" + secrets.token_hex(4).upper()


def _cert_code() -> str:
    return "CERT-" + secrets.token_hex(4).upper()


class BindingCompareService(StoreBindingMixin):
    """跨池绑证卡对照与甲式同事务签发。"""

    def __init__(self, store: Optional[SaltbrineStore] = None) -> None:
        super().__init__(store)
        self._policy = BrinePolicy(self.store)

    # ------------------------------------------------------------------
    # 只读对照
    # ------------------------------------------------------------------
    def resolve_snapshot_pond(self, seal_id: int, conn: Any = None) -> Dict[str, Any]:
        """沿 快照主键 -> 采集 -> 池账 外键链解析权威池号（只读）。

        外键链断裂（快照不存在 / 采集缺失）抛 SB12_SNAPSHOT_FK。
        """
        if conn is not None:
            row = conn.execute(_SNAPSHOT_CHAIN_SQL, (seal_id,)).fetchone()
            row = dict(row) if row else None
        else:
            row = self.store.fetch_one(_SNAPSHOT_CHAIN_SQL, (seal_id,))
        if not row:
            raise PolicyViolation(
                SNAPSHOT_FK_CODE,
                f"卤度快照主键 {seal_id} 外键校验失败：快照或其蒸发采集记录不存在",
            )
        pond = row.get("tide_pond") or row.get("evap_pool")
        row["pond_code"] = _norm(pond)
        row["resolved_by"] = "tide_ledger" if row.get("tide_pond") else "evap_pool"
        return row

    def _plate_for_card(self, card: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        plate = None
        if card.get("plate_no"):
            plate = self.store.fetch_one(
                "SELECT * FROM sb_sb12_stop_plate WHERE plate_no=?",
                (card["plate_no"],),
            )
        if plate is None:
            plate = self.store.fetch_one(
                "SELECT * FROM sb_sb12_stop_plate ORDER BY id DESC LIMIT 1"
            )
        return plate

    def _enrich_card(self, card: Dict[str, Any]) -> Dict[str, Any]:
        snapshot: Optional[Dict[str, Any]] = None
        try:
            if card.get("seal_id") is not None:
                snapshot = self.resolve_snapshot_pond(card["seal_id"])
        except PolicyViolation:
            snapshot = None
        card["snapshot_ok"] = snapshot is not None
        card["snapshot_pond"] = snapshot["pond_code"] if snapshot else None
        card["snapshot_pool"] = snapshot["evap_pool"] if snapshot else None
        card["snapshot_seal_code"] = snapshot["seal_code"] if snapshot else None
        card["match"] = bool(
            snapshot and _norm(snapshot["pond_code"]) == _norm(card.get("pond_code"))
        )
        plate = self._plate_for_card(card)
        if plate:
            card["plate_status"] = plate["status"]
            card["plate_pond_codes"] = [
                x.strip() for x in (plate["pond_codes"] or "").split(",") if x.strip()
            ]
            card["plate_no"] = card.get("plate_no") or plate["plate_no"]
        else:
            card["plate_status"] = None
            card["plate_pond_codes"] = []
        return card

    def list_cards(self, limit: int = 100) -> List[Dict[str, Any]]:
        cards = self.store.fetch_all(
            "SELECT * FROM sb_sb12_bind_card ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [self._enrich_card(dict(c)) for c in cards]

    def get_card(self, card_no: str) -> Optional[Dict[str, Any]]:
        card = self.store.fetch_one(
            "SELECT * FROM sb_sb12_bind_card WHERE card_no=?", (card_no,)
        )
        return self._enrich_card(dict(card)) if card else None

    # ------------------------------------------------------------------
    # 争用痕 / 编年
    # ------------------------------------------------------------------
    def record_trace(
        self,
        kind: str,
        resource_key: str,
        actor: str = "system",
        detail: Optional[Dict[str, Any]] = None,
        card_no: Optional[str] = None,
        pond_code: Optional[str] = None,
        snapshot_pond: Optional[str] = None,
        seal_id: Optional[int] = None,
    ) -> str:
        """独立事务写争用痕 + 镜像审计编年；业务回滚不影响留痕。"""
        trace_no = _trace_no()
        payload = json.dumps(detail or {}, ensure_ascii=False)
        self.store.execute(
            """
            INSERT INTO sb_sb12_contention_trace(
                trace_no, kind, resource_key, card_no, pond_code, snapshot_pond,
                seal_id, actor, detail_json, logged_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                trace_no, kind, resource_key, card_no, pond_code, snapshot_pond,
                seal_id, actor, payload, self.store.now_iso(),
            ),
        )
        self.store.audit(
            f"sb12_contention_{kind}",
            "sb12_bind_card",
            None,
            actor,
            {"trace_no": trace_no, "kind": kind, "resource_key": resource_key, **(detail or {})},
        )
        return trace_no

    def list_traces(self, limit: int = 80) -> List[Dict[str, Any]]:
        rows = self.store.fetch_all(
            "SELECT * FROM sb_sb12_contention_trace ORDER BY id DESC LIMIT ?", (limit,)
        )
        for row in rows:
            try:
                row["detail"] = json.loads(row.pop("detail_json", "{}"))
            except json.JSONDecodeError:
                row["detail"] = {}
        return rows

    # ------------------------------------------------------------------
    # 黑名单
    # ------------------------------------------------------------------
    def blacklist_today(self, today: Optional[str] = None) -> List[str]:
        day = today or datetime.utcnow().strftime("%Y-%m-%d")
        rows = self.store.fetch_all(
            "SELECT cert_code FROM sb_sb12_cert_blacklist WHERE ban_date=?", (day,)
        )
        return [r["cert_code"] for r in rows]

    def _assert_cert_not_blacklisted(self, cert_code: Optional[str]) -> None:
        if not cert_code:
            return
        day = datetime.utcnow().strftime("%Y-%m-%d")
        row = self.store.fetch_one(
            "SELECT id FROM sb_sb12_cert_blacklist WHERE cert_code=? AND ban_date=?",
            (cert_code, day),
        )
        if row:
            raise PolicyViolation(
                BLACKLIST_CODE,
                f"错证 {cert_code} 已整证号拉黑，拉黑当日不可再签发同号",
            )

    def blacklist_cert(
        self,
        cert_code: str,
        actor: OperatorProfile,
        reason: str,
    ) -> Dict[str, Any]:
        """错证作废：整证号拉黑（不是只改页面角标），并把正式证置作废。"""
        day = datetime.utcnow().strftime("%Y-%m-%d")
        existing = self.store.fetch_one(
            "SELECT id FROM sb_sb12_cert_blacklist WHERE cert_code=?", (cert_code,)
        )
        if existing:
            self.store.execute(
                """
                UPDATE sb_sb12_cert_blacklist
                SET reason=?, actor=?, ban_date=?, created_at=?
                WHERE cert_code=?
                """,
                (reason, actor.username, day, self.store.now_iso(), cert_code),
            )
        else:
            self.store.execute(
                """
                INSERT INTO sb_sb12_cert_blacklist(
                    cert_code, reason, actor, ban_date, created_at
                ) VALUES (?,?,?,?,?)
                """,
                (cert_code, reason, actor.username, day, self.store.now_iso()),
            )
        cert = self.store.fetch_one(
            "SELECT * FROM sb_crystal_grade WHERE cert_code=?", (cert_code,)
        )
        if cert:
            # 跨池脏证可能已误串堆坨；本枪堆坨页只读核对，故拉黑动作强制作废整证
            self.store.execute(
                "UPDATE sb_crystal_grade SET voided=1, qualified=0 WHERE cert_code=?",
                (cert_code,),
            )
        self.store.audit(
            "sb12_blacklist_cert",
            "crystal_grade",
            cert["id"] if cert else None,
            actor.username,
            {"cert_code": cert_code, "reason": reason, "ban_date": day},
        )
        self.record_trace(
            "cert_blacklist",
            cert_code,
            actor=actor.username,
            detail={"cert_code": cert_code, "reason": reason, "ban_date": day},
            card_no=None,
        )
        blacklist_row = self.store.fetch_one(
            "SELECT * FROM sb_sb12_cert_blacklist WHERE cert_code=?", (cert_code,)
        )
        return {"cert": self.store.fetch_one(
            "SELECT * FROM sb_crystal_grade WHERE cert_code=?", (cert_code,)
        ), "blacklist": blacklist_row}

    # ------------------------------------------------------------------
    # 甲式核心：同事务对照 + 原子认领 + 签发
    # ------------------------------------------------------------------
    def bind_and_issue(
        self,
        actor: OperatorProfile,
        *,
        card_no: str,
        grade_class: str,
        net_ton: float,
        moisture_pct: float,
        cert_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        try:
            return self._bind_and_issue_tx(
                actor, card_no, grade_class, net_ton, moisture_pct, cert_code
            )
        except PolicyViolation as exc:
            # 业务事务已回滚；争用痕/卡态 rejected 走独立事务落编年
            self._record_failure(card_no, exc, actor.username)
            raise

    def _bind_and_issue_tx(
        self,
        actor: OperatorProfile,
        card_no: str,
        grade_class: str,
        net_ton: float,
        moisture_pct: float,
        cert_code: Optional[str],
    ) -> Dict[str, Any]:
        with self.store.transaction() as conn:
            card = conn.execute(
                "SELECT * FROM sb_sb12_bind_card WHERE card_no=?", (card_no,)
            ).fetchone()
            if not card:
                raise PolicyViolation(
                    CARD_MISSING_CODE, f"跨池绑证卡 {card_no} 不存在"
                )
            card = dict(card)

            # 0) 拉黑名单（同号当日禁签）——先于一切放行
            self._assert_cert_not_blacklisted(cert_code)

            # 1) 快照外键链校验（只读，断链即失败留痕）
            snapshot = self.resolve_snapshot_pond(card["seal_id"], conn=conn)

            # 2) 甲的命门：绑定对照与池号一致，必须同事务断言
            card_pond = _norm(card["pond_code"])
            snap_pond = _norm(snapshot["pond_code"])
            if card_pond != snap_pond:
                raise PolicyViolation(
                    CROSS_POND_CODE,
                    f"跨池卤度快照误绑：快照 {snapshot['seal_code']} 解析池号为 "
                    f"{snap_pond}，绑证卡 {card_no} 卡面池号为 {card_pond}；"
                    f"池号不一致，同事务断言失败，整段签发中止且正式证零增",
                )

            # 3) 停工铜牌闸门：铜牌悬挂且覆盖本池 -> 禁止签发
            plate = self._hung_plate_covering(conn, {card_pond, snap_pond})
            if plate is not None:
                raise PolicyViolation(
                    PLATE_LOCKED_CODE,
                    f"停工铜牌 {plate['plate_no']} 仍悬挂（池号 "
                    f"{plate['pond_codes']}），渡板钉平验收双签摘牌前禁止签发结晶证",
                )

            # 4) 跨池绑证卡原子认领（争用面）：条件 UPDATE 保证并发双绑只许一个胜者。
            #    认领与后续校验/插证在同一事务；任一步失败整体回滚，卡仍为 open。
            claimed = conn.execute(
                """
                UPDATE sb_sb12_bind_card
                SET status='bound', bind_actor=?, bound_at=?
                WHERE card_no=? AND status='open'
                """,
                (actor.username, self.store.now_iso(), card_no),
            )
            if claimed.rowcount != 1:
                current = conn.execute(
                    "SELECT status FROM sb_sb12_bind_card WHERE card_no=?", (card_no,)
                ).fetchone()
                raise PolicyViolation(
                    CARD_BOUND_CODE,
                    f"跨池绑证卡 {card_no} 已被绑定（status={current['status'] if current else '?'}），"
                    f"禁止双绑",
                )

            # 5) 快照状态与重复证校验
            if snapshot["seal_status"] != "sealed":
                raise PolicyViolation(
                    "SEAL_NOT_SEALED", "卤度快照未处于封存状态，禁止签发正式分级证"
                )
            prior = conn.execute(
                """
                SELECT id FROM sb_crystal_grade
                WHERE brine_seal_id=? AND voided=0
                """,
                (card["seal_id"],),
            ).fetchone()
            if prior:
                raise PolicyViolation(
                    GRADE_DUP_CODE, "该封存快照已关联未作废分级证，禁止重复签发"
                )

            # 6) 分级质量口径（与结晶分级服务同一策略）
            if not self._policy.evaluate_grade_quality(moisture_pct, net_ton, grade_class):
                raise PolicyViolation(
                    "GRADE_QUALITY", "分级指标未达标，不能签发合格正式分级证"
                )

            # 7) 同事务插入正式证（甲：断言与签发不可分割）
            code = cert_code or _cert_code()
            issued_at = self.store.now_iso()
            cur = conn.execute(
                """
                INSERT INTO sb_crystal_grade(
                    cert_code, brine_seal_id, grade_class, net_ton, moisture_pct,
                    issued_at, issuer, qualified, voided
                ) VALUES (?,?,?,?,?,?,?,1,0)
                """,
                (
                    code,
                    card["seal_id"],
                    grade_class,
                    net_ton,
                    moisture_pct,
                    issued_at,
                    actor.display_name,
                ),
            )
            cert_id = int(cur.lastrowid or 0)
            conn.execute(
                "UPDATE sb_sb12_bind_card SET bound_cert_id=? WHERE card_no=?",
                (cert_id, card_no),
            )
            conn.execute(
                """
                INSERT INTO sb_audit_trail(
                    action, entity, entity_id, actor, detail_json, logged_at
                ) VALUES ('issue_grade_sb12','crystal_grade',?,?,?,?)
                """,
                (
                    cert_id,
                    actor.username,
                    json.dumps(
                        {
                            "cert_code": code,
                            "card_no": card_no,
                            "pond_code": card_pond,
                            "snapshot_pond": snap_pond,
                            "grade_class": grade_class,
                            "net_ton": net_ton,
                        },
                        ensure_ascii=False,
                    ),
                    issued_at,
                ),
            )
            row = conn.execute(
                "SELECT * FROM sb_crystal_grade WHERE id=?", (cert_id,)
            ).fetchone()
            return dict(row)

    def _hung_plate_covering(self, conn: Any, ponds: set[str]) -> Optional[Dict[str, Any]]:
        rows = conn.execute(
            "SELECT * FROM sb_sb12_stop_plate WHERE status='hung'"
        ).fetchall()
        for row in rows:
            plate = dict(row)
            codes = {
                x.strip().upper()
                for x in (plate.get("pond_codes") or "").split(",")
                if x.strip()
            }
            if codes & ponds:
                return plate
        return None

    def _record_failure(
        self, card_no: str, exc: PolicyViolation, actor: str
    ) -> None:
        kind_map = {
            CROSS_POND_CODE: "cross_pond_mismatch",
            SNAPSHOT_FK_CODE: "snapshot_fk_broken",
            CARD_BOUND_CODE: "double_bind",
            CARD_NOT_OPEN_CODE: "double_bind",
            GRADE_DUP_CODE: "double_bind",
            PLATE_LOCKED_CODE: "plate_locked",
            BLACKLIST_CODE: "cert_blacklist",
        }
        kind = kind_map.get(exc.code, "bind_failure")
        card = self.store.fetch_one(
            "SELECT * FROM sb_sb12_bind_card WHERE card_no=?", (card_no,)
        ) if card_no else None
        try:
            self.record_trace(
                kind,
                card_no or exc.code,
                actor=actor,
                detail={"code": exc.code, "message": exc.message},
                card_no=card_no,
                pond_code=card["pond_code"] if card else None,
                snapshot_pond=None,
                seal_id=card["seal_id"] if card else None,
            )
        except Exception:
            # 留痕本身不得掩盖原始业务拒绝
            pass
        if exc.code in (CROSS_POND_CODE, SNAPSHOT_FK_CODE) and card and card["status"] == "open":
            try:
                self.store.execute(
                    """
                    UPDATE sb_sb12_bind_card
                    SET status='rejected', reject_code=?, reject_message=?
                    WHERE card_no=? AND status='open'
                    """,
                    (exc.code, exc.message, card_no),
                )
            except Exception:
                pass

    # ------------------------------------------------------------------
    # 堆坨台账页只读核对：错证是否误串垛号（本枪不入库）
    # ------------------------------------------------------------------
    def mound_crosscheck(self, cert_code: str) -> Dict[str, Any]:
        cert = self.store.fetch_one(
            "SELECT * FROM sb_crystal_grade WHERE cert_code=?", (cert_code,)
        )
        if not cert:
            raise PolicyViolation("CERT_MISSING", f"分级证 {cert_code} 不存在")
        snapshot = None
        try:
            snapshot = self.resolve_snapshot_pond(cert["brine_seal_id"])
        except PolicyViolation:
            snapshot = None
        mounds = self.store.fetch_all(
            "SELECT id, mound_code, yard_slot, grade_cert_id, stacked_ton, remain_ton "
            "FROM sb_salt_mound WHERE grade_cert_id=? ORDER BY id",
            (cert["id"],),
        )
        yard_slots = [m["yard_slot"] for m in mounds]
        snap_token = sb12_pond_token(snapshot["pond_code"] if snapshot else None)
        mis_threaded = False
        findings: List[str] = []
        for slot in yard_slots:
            slot_token = sb12_pond_token(slot)
            if snap_token and slot_token and slot_token != snap_token:
                mis_threaded = True
                findings.append(
                    f"错证快照属 {snapshot['pond_code']}（{snap_token}池），"
                    f"却串入 {slot}（{slot_token}池垛位）"
                )
        return {
            "cert_code": cert_code,
            "cert_id": cert["id"],
            "grade_class": cert["grade_class"],
            "qualified": cert["qualified"],
            "voided": cert["voided"],
            "snapshot_pond": snapshot["pond_code"] if snapshot else None,
            "snapshot_pool": snapshot["evap_pool"] if snapshot else None,
            "seal_code": snapshot["seal_code"] if snapshot else None,
            "mounds": mounds,
            "yard_slots": yard_slots,
            "mis_threaded": mis_threaded,
            "findings": findings,
        }

    # ------------------------------------------------------------------
    # 蒸发采集页末核：错证旁证条（本枪不采点）
    # ------------------------------------------------------------------
    def cert_corroboration(self, cert_code: str) -> Dict[str, Any]:
        cert = self.store.fetch_one(
            "SELECT * FROM sb_crystal_grade WHERE cert_code=?", (cert_code,)
        )
        if not cert:
            raise PolicyViolation("CERT_MISSING", f"分级证 {cert_code} 不存在")
        snapshot = self.resolve_snapshot_pond(cert["brine_seal_id"])
        cards = self.store.fetch_all(
            "SELECT * FROM sb_sb12_bind_card WHERE seal_id=? ORDER BY id",
            (cert["brine_seal_id"],),
        )
        card_views = [self._enrich_card(dict(c)) for c in cards]
        card_nos = [c["card_no"] for c in cards]
        if card_nos:
            placeholders = ",".join("?" * len(card_nos))
            traces = self.store.fetch_all(
                f"SELECT * FROM sb_sb12_contention_trace "
                f"WHERE seal_id=? OR card_no IN ({placeholders}) ORDER BY id",
                tuple([cert["brine_seal_id"], *card_nos]),
            )
        else:
            traces = self.store.fetch_all(
                "SELECT * FROM sb_sb12_contention_trace WHERE seal_id=? ORDER BY id",
                (cert["brine_seal_id"],),
            )
        for t in traces:
            try:
                t["detail"] = json.loads(t.pop("detail_json", "{}"))
            except json.JSONDecodeError:
                t["detail"] = {}
        strip = [
            {"stage": "纳潮池账", "label": "纳潮池编码", "value": snapshot.get("tide_pond") or "（未关联潮账）",
             "pond": snapshot.get("tide_pond")},
            {"stage": "蒸发采集", "label": "蒸发池编码 / 采样",
             "value": f"{snapshot['evap_pool']} @ {snapshot['sampled_at']} / {snapshot['brix_value']}°Brix",
             "pond": _norm(snapshot["evap_pool"])},
            {"stage": "卤度封存", "label": "快照主键 / 封存号",
             "value": f"seal_id={snapshot['seal_id']} / {snapshot['seal_code']} / {snapshot['sealed_brix']}°Brix",
             "pond": snapshot["pond_code"]},
            {"stage": "结晶分级", "label": "正式证号 / 等级",
             "value": f"{cert['cert_code']} / {cert['grade_class']} / 合格={cert['qualified']} / 作废={cert['voided']}",
             "pond": snapshot["pond_code"]},
        ]
        for cv in card_views:
            strip.append({
                "stage": "绑定对照",
                "label": f"跨池绑证卡 {cv['card_no']}",
                "value": f"卡面池={cv['pond_code']}；快照池={cv.get('snapshot_pond')}；对照一致={cv['match']}；卡态={cv['status']}",
                "pond": cv["pond_code"],
            })
        mismatch_found = any(not c["match"] for c in card_views) or any(
            t["kind"] == "cross_pond_mismatch" for t in traces
        )
        return {
            "cert_code": cert_code,
            "strip": strip,
            "cards": card_views,
            "traces": traces,
            "mismatch_found": mismatch_found,
        }
