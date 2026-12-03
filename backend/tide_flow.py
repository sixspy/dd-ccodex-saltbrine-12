"""纳潮池账登记。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.identity import OperatorProfile
from backend.policy import BrinePolicy, PolicyViolation
from backend.bindings import StoreBindingMixin
from backend.store import SaltbrineStore


class TideLedgerFlow(StoreBindingMixin):
    def __init__(self, store: Optional[SaltbrineStore] = None, policy: Optional[BrinePolicy] = None) -> None:
        super().__init__(store)
        self._policy_override = policy

    @property
    def policy(self) -> BrinePolicy:
        if self._policy_override is not None:
            return self._policy_override
        return BrinePolicy(self.store)

    def list_ledgers(self, pond_code: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        if pond_code:
            return self.store.fetch_all(
                """
                SELECT * FROM sb_tide_ledger
                WHERE pond_code LIKE ?
                ORDER BY tide_date DESC, id DESC LIMIT ?
                """,
                (f"{pond_code}%", limit),
            )
        return self.store.fetch_all(
            "SELECT * FROM sb_tide_ledger ORDER BY tide_date DESC, id DESC LIMIT ?",
            (limit,),
        )

    def get_ledger(self, ledger_id: int) -> Optional[Dict[str, Any]]:
        return self.store.fetch_one("SELECT * FROM sb_tide_ledger WHERE id=?", (ledger_id,))

    def assert_sb12_pond_write_open(self, pond_code: str) -> None:
        """saltbrine-12 池锁见证：停工铜牌覆盖的池号，纳潮写口保持灰态拒写。"""
        code = (pond_code or "").strip().upper()
        plate = self.store.fetch_one(
            "SELECT plate_no, pond_codes FROM sb_sb12_stop_plate WHERE status='hung'"
        )
        if not plate:
            return
        codes = {
            x.strip().upper()
            for x in (plate["pond_codes"] or "").split(",")
            if x.strip()
        }
        if code in codes:
            raise PolicyViolation(
                "SB12_PLATE_LOCKED",
                f"池 {code} 处于停工铜牌 {plate['plate_no']} 锁态"
                f"（渡板钉平验收缺双签），双池写口灰态，纳潮池账禁止登记",
            )

    def witness_pond_lock(self, pond_code: str) -> Optional[Dict[str, Any]]:
        """只读见证池锁态，供页面/绑证服务对读；不产生任何放行结论。"""
        code = (pond_code or "").strip().upper()
        plate = self.store.fetch_one(
            "SELECT plate_no, pond_codes, accept_no, reason FROM sb_sb12_stop_plate "
            "WHERE status='hung'"
        )
        if not plate:
            return None
        codes = {
            x.strip().upper()
            for x in (plate["pond_codes"] or "").split(",")
            if x.strip()
        }
        if code in codes:
            return {"pond_code": code, "locked": True, **dict(plate)}
        return None

    def register_tide(
        self,
        actor: OperatorProfile,
        pond_code: str,
        tide_date: str,
        inflow_cubic: float,
        salinity_start: float,
        salinity_end: float,
        note: str = "",
    ) -> Dict[str, Any]:
        if not pond_code or len(pond_code) < 3:
            raise PolicyViolation("POND_CODE", "纳潮池编码过短")
        if inflow_cubic <= 0:
            raise PolicyViolation("INFLOW", "进潮水量须大于零")
        # saltbrine-12：纳潮池账服务见证池锁态；铜牌悬挂覆盖本池时写口灰态拒登。
        # 它只见证锁态，绝不替跨池绑证对照放行。
        self.assert_sb12_pond_write_open(pond_code)
        self.policy.tide_salinity_monotone(salinity_start, salinity_end)
        created = self.store.now_iso()
        lid = self.store.execute(
            """
            INSERT INTO sb_tide_ledger(
                pond_code, tide_date, inflow_cubic, salinity_start, salinity_end,
                recorder, note, created_at
            ) VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                pond_code.strip().upper(),
                tide_date,
                inflow_cubic,
                salinity_start,
                salinity_end,
                actor.display_name,
                note,
                created,
            ),
        )
        self.store.audit(
            "register_tide",
            "tide_ledger",
            lid,
            actor.username,
            {"pond_code": pond_code, "inflow_cubic": inflow_cubic},
        )
        return self.get_ledger(lid) or {}

    def summarize_pond(self, pond_code: str) -> Dict[str, Any]:
        rows = self.store.fetch_all(
            """
            SELECT COUNT(*) AS cnt,
                   COALESCE(SUM(inflow_cubic),0) AS total_inflow,
                   COALESCE(AVG(salinity_end),0) AS avg_salinity
            FROM sb_tide_ledger WHERE pond_code=?
            """,
            (pond_code,),
        )
        base = rows[0] if rows else {"cnt": 0, "total_inflow": 0, "avg_salinity": 0}
        latest = self.store.fetch_one(
            "SELECT * FROM sb_tide_ledger WHERE pond_code=? ORDER BY id DESC LIMIT 1",
            (pond_code,),
        )
        return {"pond_code": pond_code, "stats": base, "latest": latest}

    def ponds_catalog(self) -> List[Dict[str, Any]]:
        return self.store.fetch_all(
            """
            SELECT pond_code,
                   COUNT(*) AS records,
                   MAX(tide_date) AS last_tide_date
            FROM sb_tide_ledger
            GROUP BY pond_code
            ORDER BY pond_code
            """
        )