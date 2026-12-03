"""saltbrine-12 停工联防操作面：停工铜牌、渡板钉平验收双签、朱印冷却竹简。

约束落地：
  - 渡板钉平验收单须双签（钉板匠 + 盐政验收），缺签则双池写口保持灰态、铜牌不得摘；
  - 停工铜牌编号与池号同窗对读（同一 status 对象 / 同一横幅）；
  - A 池朱印未干冷却计时器未归零，禁翻盖邻池册（B 池），失败落争用痕；
  - 纳潮池账服务只见证池锁态，不替绑证放行（见 tide_flow 的只读锁态查询）。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from backend.bindings import StoreBindingMixin
from backend.identity import OperatorProfile
from backend.policy import PolicyViolation
from backend.store import SaltbrineStore

ACCEPT_MISSING_CODE = "SB12_ACCEPTANCE_MISSING"
ACCEPT_SIGN_CODE = "SB12_ACCEPTANCE_SIGN"
PLATE_MISSING_CODE = "SB12_PLATE_MISSING"
SLIP_MISSING_CODE = "SB12_SLIP_MISSING"
ZHUSHA_WET_CODE = "SB12_ZHUSHA_WET"
SIGN_SLOT_CODE = "SB12_SIGN_SLOT"


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value[:-1] if value.endswith("Z") else value
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


class WorkStopService(StoreBindingMixin):
    def __init__(self, store: Optional[SaltbrineStore] = None) -> None:
        super().__init__(store)

    # ------------------------------------------------------------------
    # 总状态：五页前端灰态/倒计时/同窗对读的唯一数据源
    # ------------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        plate = self.store.fetch_one(
            "SELECT * FROM sb_sb12_stop_plate ORDER BY id DESC LIMIT 1"
        )
        acceptance = None
        if plate and plate.get("accept_no"):
            acceptance = self.get_acceptance(plate["accept_no"])
        slips = [self._enrich_slip(dict(r)) for r in self.store.fetch_all(
            "SELECT * FROM sb_sb12_joint_slip ORDER BY id"
        )]
        today = datetime.utcnow().strftime("%Y-%m-%d")
        blacklist_today = [
            r["cert_code"]
            for r in self.store.fetch_all(
                "SELECT cert_code FROM sb_sb12_cert_blacklist WHERE ban_date=?",
                (today,),
            )
        ]

        write_ports: List[Dict[str, Any]] = []
        plate_view: Optional[Dict[str, Any]] = None
        if plate:
            codes = [x.strip() for x in (plate["pond_codes"] or "").split(",") if x.strip()]
            plate_view = dict(plate)
            plate_view["pond_codes"] = codes  # 同窗对读：编号与池号列表同一对象
            sign_count = 0
            if acceptance:
                sign_count = int(bool(acceptance.get("sign_worker"))) + int(
                    bool(acceptance.get("sign_inspector"))
                )
            for code in codes:
                locked = plate["status"] == "hung"
                reason = (
                    f"停工铜牌 {plate['plate_no']} 悬挂中（编号与池号同窗对读）；"
                    f"渡板验收单 {plate.get('accept_no') or '—'} 双签 {sign_count}/2，"
                    f"{'缺签，双池写口保持灰态' if sign_count < 2 else '已双签，待摘牌'}"
                ) if locked else f"铜牌 {plate['plate_no']} 已摘除，池 {code} 写口放行"
                write_ports.append(
                    {"pond_code": code, "locked": locked, "reason": reason,
                     "plate_no": plate["plate_no"], "accept_no": plate.get("accept_no")}
                )

        return {
            "plate": plate_view,
            "acceptance": acceptance,
            "write_ports": write_ports,
            "any_write_locked": any(p["locked"] for p in write_ports),
            "slips": slips,
            "blacklist_today": blacklist_today,
            "cooldown_default_seconds": 300,
        }

    def get_acceptance(self, accept_no: str) -> Optional[Dict[str, Any]]:
        row = self.store.fetch_one(
            "SELECT * FROM sb_sb12_board_acceptance WHERE accept_no=?", (accept_no,)
        )
        if not row:
            return None
        acc = dict(row)
        acc["sign_count"] = int(bool(acc.get("sign_worker"))) + int(bool(acc.get("sign_inspector")))
        acc["dual_signed"] = bool(acc.get("sign_worker") and acc.get("sign_inspector"))
        return acc

    def _enrich_slip(self, slip: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
        ref = now or datetime.utcnow()
        until = _parse_iso(slip.get("cooldown_until"))
        remaining = max(0, int((until - ref).total_seconds())) if until else 0
        slip["cooldown_remaining_seconds"] = remaining
        slip["cooldown_zero"] = remaining == 0
        slip["seal_dry"] = int(slip.get("seal_dry") or 0) or (1 if remaining == 0 else 0)
        return slip

    def list_slips(self) -> List[Dict[str, Any]]:
        return [self._enrich_slip(dict(r)) for r in self.store.fetch_all(
            "SELECT * FROM sb_sb12_joint_slip ORDER BY id"
        )]

    # ------------------------------------------------------------------
    # 渡板验收双签 + 摘牌
    # ------------------------------------------------------------------
    def sign_acceptance(
        self,
        actor: OperatorProfile,
        accept_no: str,
        slot: str,
        signer_name: str = "",
    ) -> Dict[str, Any]:
        acc = self.get_acceptance(accept_no)
        if not acc:
            raise PolicyViolation(
                ACCEPT_MISSING_CODE, f"渡板钉平验收单 {accept_no} 不存在"
            )
        name = signer_name.strip() or actor.display_name
        now_iso = self.store.now_iso()
        if slot == "worker":
            self.store.execute(
                "UPDATE sb_sb12_board_acceptance SET sign_worker=?, signed_at_worker=? "
                "WHERE accept_no=?",
                (name, now_iso, accept_no),
            )
        elif slot == "inspector":
            self.store.execute(
                "UPDATE sb_sb12_board_acceptance SET sign_inspector=?, signed_at_inspector=? "
                "WHERE accept_no=?",
                (name, now_iso, accept_no),
            )
        else:
            raise PolicyViolation(SIGN_SLOT_CODE, "验收签位只能是 worker（钉板匠）或 inspector（盐政）")
        acc = self.get_acceptance(accept_no) or {}
        if acc.get("sign_worker") and acc.get("sign_inspector"):
            # 双签齐备即认定渡板已钉平，验收单闭环
            self.store.execute(
                "UPDATE sb_sb12_board_acceptance SET board_fixed=1 WHERE accept_no=?",
                (accept_no,),
            )
        self.store.audit(
            "sb12_acceptance_sign",
            "sb_sb12_board_acceptance",
            None,
            actor.username,
            {"accept_no": accept_no, "slot": slot, "signer": name},
        )
        return self.get_acceptance(accept_no) or {}

    def remove_plate(
        self,
        actor: OperatorProfile,
        plate_no: str,
        accept_no: str,
    ) -> Dict[str, Any]:
        plate = self.store.fetch_one(
            "SELECT * FROM sb_sb12_stop_plate WHERE plate_no=?", (plate_no,)
        )
        if not plate:
            raise PolicyViolation(PLATE_MISSING_CODE, f"停工铜牌 {plate_no} 不存在")
        acc = self.get_acceptance(accept_no)
        if not acc or acc.get("plate_no") != plate_no:
            raise PolicyViolation(
                ACCEPT_SIGN_CODE,
                f"渡板钉平验收单 {accept_no} 缺失或与铜牌 {plate_no} 不匹配，禁止摘牌",
            )
        if not (acc.get("sign_worker") and acc.get("sign_inspector") and int(acc.get("board_fixed") or 0) == 1):
            raise PolicyViolation(
                ACCEPT_SIGN_CODE,
                f"渡板钉平验收单 {accept_no} 须双签（当前 {acc['sign_count']}/2），"
                f"缺签双池写口保持灰态，禁止摘除铜牌 {plate_no}",
            )
        if plate["status"] == "hung":
            self.store.execute(
                "UPDATE sb_sb12_stop_plate SET status='removed', removed_at=?, accept_no=? "
                "WHERE plate_no=?",
                (self.store.now_iso(), accept_no, plate_no),
            )
            self.store.audit(
                "sb12_plate_removed",
                "sb_sb12_stop_plate",
                None,
                actor.username,
                {"plate_no": plate_no, "accept_no": accept_no},
            )
        return self.store.fetch_one(
            "SELECT * FROM sb_sb12_stop_plate WHERE plate_no=?", (plate_no,)
        ) or {}

    # ------------------------------------------------------------------
    # 朱印冷却 / 翻盖邻池册
    # ------------------------------------------------------------------
    def flip_ledger(
        self,
        actor: OperatorProfile,
        slip_no: str,
        target_pond_code: str,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        slip = self.store.fetch_one(
            "SELECT * FROM sb_sb12_joint_slip WHERE slip_no=?", (slip_no,)
        )
        if not slip:
            raise PolicyViolation(SLIP_MISSING_CODE, f"联绑册竹简 {slip_no} 不存在")
        slip = self._enrich_slip(dict(slip), now=now)
        target = (target_pond_code or "").strip().upper()
        own = (slip["pond_code"] or "").strip().upper()

        if target != own and slip["cooldown_remaining_seconds"] > 0:
            self._trace_cooldown(actor, slip, target)
            raise PolicyViolation(
                ZHUSHA_WET_CODE,
                f"{own} 池朱印未干，冷却计时器剩余 {slip['cooldown_remaining_seconds']} 秒未归零，"
                f"禁翻盖邻池册 {target}",
            )
        if slip["cooldown_remaining_seconds"] == 0 and not slip["seal_dry"]:
            self.store.execute(
                "UPDATE sb_sb12_joint_slip SET seal_dry=1 WHERE slip_no=?", (slip_no,)
            )
        self.store.audit(
            "sb12_flip_ledger",
            "sb_sb12_joint_slip",
            None,
            actor.username,
            {"slip_no": slip_no, "own_pond": own, "target_pond": target, "allowed": True},
        )
        return {
            "allowed": True,
            "slip_no": slip_no,
            "own_pond": own,
            "target_pond": target,
            "seal_dry": 1,
        }

    def _trace_cooldown(self, actor: OperatorProfile, slip: Dict[str, Any], target: str) -> None:
        trace_no = "TRACE-SB12-" + __import__("secrets").token_hex(4).upper()
        detail = {
            "code": ZHUSHA_WET_CODE,
            "slip_no": slip["slip_no"],
            "own_pond": slip["pond_code"],
            "target_pond": target,
            "cooldown_remaining_seconds": slip["cooldown_remaining_seconds"],
        }
        try:
            self.store.execute(
                """
                INSERT INTO sb_sb12_contention_trace(
                    trace_no, kind, resource_key, card_no, pond_code, snapshot_pond,
                    seal_id, actor, detail_json, logged_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    trace_no, "zhusha_cooldown", slip["slip_no"], slip.get("card_no"),
                    slip["pond_code"], None, None, actor.username,
                    json.dumps(detail, ensure_ascii=False), self.store.now_iso(),
                ),
            )
            self.store.audit(
                "sb12_contention_zhusha_cooldown",
                "sb_sb12_joint_slip",
                None,
                actor.username,
                {"trace_no": trace_no, **detail},
            )
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 纳潮池账服务见证池锁态（只读；不得替绑证放行）
    # ------------------------------------------------------------------
    def witness_pond_lock(self, pond_code: str) -> Optional[Dict[str, Any]]:
        code = (pond_code or "").strip().upper()
        plate = self.store.fetch_one(
            "SELECT * FROM sb_sb12_stop_plate WHERE status='hung'"
        )
        if not plate:
            return None
        codes = {
            x.strip().upper()
            for x in (plate["pond_codes"] or "").split(",")
            if x.strip()
        }
        if code in codes:
            return {
                "pond_code": code,
                "locked": True,
                "plate_no": plate["plate_no"],
                "accept_no": plate.get("accept_no"),
                "reason": plate["reason"],
            }
        return None


# ---------------------------------------------------------------------------
# 盐政抽查留影：朱印与池号同框的 SVG（单一 <svg> 帧）
# ---------------------------------------------------------------------------
def render_inspection_photo_svg(card: Dict[str, Any]) -> str:
    card_no = escape(str(card.get("card_no") or ""))
    card_pond = escape(str(card.get("pond_code") or ""))
    snap_pond = escape(str(card.get("snapshot_pond") or card.get("pond_code") or ""))
    plate_no = escape(str(card.get("plate_no") or "SB12-PLATE-012"))
    match_text = "对照一致" if card.get("match") else "跨池误绑·朱印盖错册"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="680" height="380" viewBox="0 0 680 380" role="img" aria-label="盐政抽查留影 saltbrine-12">
  <rect x="6" y="6" width="668" height="368" rx="12" fill="#f7f1e3" stroke="#0c3d5c" stroke-width="3"/>
  <text x="340" y="44" text-anchor="middle" font-size="24" fill="#0c3d5c" font-family="serif" font-weight="bold">盐政抽查留影 · 编号 saltbrine-12</text>
  <text x="340" y="72" text-anchor="middle" font-size="15" fill="#5a4a32" font-family="serif">朱印与池号同框 · 跨池卤度快照误绑取证</text>
  <rect x="56" y="104" width="168" height="168" rx="10" fill="#fff" stroke="#b3261e" stroke-width="7"/>
  <text x="140" y="182" text-anchor="middle" font-size="40" fill="#b3261e" font-family="serif" font-weight="bold">朱印</text>
  <text x="140" y="224" text-anchor="middle" font-size="18" fill="#b3261e" font-family="serif">朱印·A池</text>
  <text x="140" y="252" text-anchor="middle" font-size="14" fill="#b3261e" font-family="serif">cinnabar seal</text>
  <text x="262" y="128" font-size="20" fill="#1f2937" font-family="sans-serif">朱印所在快照池号：<tspan font-weight="bold" fill="#b3261e">{snap_pond}</tspan></text>
  <text x="262" y="170" font-size="20" fill="#1f2937" font-family="sans-serif">朱印盖入册池号：<tspan font-weight="bold" fill="#0c3d5c">{card_pond}</tspan></text>
  <text x="262" y="212" font-size="20" fill="#1f2937" font-family="sans-serif">跨池绑证卡：{card_no}</text>
  <text x="262" y="254" font-size="20" fill="#1f2937" font-family="sans-serif">停工铜牌：{plate_no}</text>
  <text x="262" y="296" font-size="20" fill="#1f2937" font-family="sans-serif">绑定对照：<tspan font-weight="bold" fill="#b3261e">{escape(match_text)}</tspan></text>
  <text x="340" y="352" text-anchor="middle" font-size="15" fill="#6b5d48" font-family="serif">盐政抽查见A池快照朱印盖进B池册 · 渡板翘起双池停工</text>
</svg>
"""
