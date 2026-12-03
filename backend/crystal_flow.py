"""结晶出盐分级证。"""
from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional

from backend.identity import OperatorProfile
from backend.policy import BrinePolicy, PolicyViolation
from backend.bindings import StoreBindingMixin
from backend.store import SaltbrineStore


def _cert_code() -> str:
    return "CERT-" + secrets.token_hex(4).upper()


class CrystalGradeFlow(StoreBindingMixin):
    def __init__(self, store: Optional[SaltbrineStore] = None, policy: Optional[BrinePolicy] = None) -> None:
        super().__init__(store)
        self._policy_override = policy

    @property
    def policy(self) -> BrinePolicy:
        if self._policy_override is not None:
            return self._policy_override
        return BrinePolicy(self.store)

    def list_certs(
        self,
        only_qualified: bool = False,
        include_voided: bool = True,
        limit: int = 60,
    ) -> List[Dict[str, Any]]:
        # saltbrine-12：联查快照池号，供结晶分级页同窗对读与假绿盯防；
        # 默认带回作废/拉黑证，使「整证号拉黑」在页面以作废态呈现而非消失。
        sql = """
            SELECT g.*, s.seal_code, s.sealed_brix,
                   e.pool_code AS snapshot_pool,
                   t.pond_code AS snapshot_pond
            FROM sb_crystal_grade g
            JOIN sb_brine_seal s ON s.id=g.brine_seal_id
            JOIN sb_evap_reading e ON e.id=s.evap_reading_id
            LEFT JOIN sb_tide_ledger t ON t.id=e.tide_ledger_id
            WHERE 1=1
        """
        params: List[Any] = []
        if only_qualified:
            sql += " AND g.qualified=1 AND g.voided=0"
        elif not include_voided:
            sql += " AND g.voided=0"
        sql += " ORDER BY g.issued_at DESC LIMIT ?"
        params.append(limit)
        return self.store.fetch_all(sql, tuple(params))

    def get_cert(self, cert_id: int) -> Optional[Dict[str, Any]]:
        return self.store.fetch_one(
            """
            SELECT g.*, s.seal_code, s.status AS seal_status
            FROM sb_crystal_grade g
            JOIN sb_brine_seal s ON s.id=g.brine_seal_id
            WHERE g.id=?
            """,
            (cert_id,),
        )

    def assert_sb12_plate_allows_seal(self, brine_seal_id: int) -> None:
        """见证停工铜牌锁态：快照所属池被悬挂铜牌覆盖时禁止签发。

        结晶分级服务只消费锁态结论；绑证池号对照归 BindingCompareService，
        纳潮池账服务只见证池锁，不替本服务放行。
        """
        row = self.store.fetch_one(
            """
            SELECT t.pond_code AS tide_pond, e.pool_code AS evap_pool
            FROM sb_brine_seal s
            JOIN sb_evap_reading e ON e.id = s.evap_reading_id
            LEFT JOIN sb_tide_ledger t ON t.id = e.tide_ledger_id
            WHERE s.id=?
            """,
            (brine_seal_id,),
        )
        if not row:
            return
        pond = (row["tide_pond"] or row["evap_pool"] or "").strip().upper()
        if not pond:
            return
        plates = self.store.fetch_all(
            "SELECT plate_no, pond_codes FROM sb_sb12_stop_plate WHERE status='hung'"
        )
        for plate in plates:
            codes = {
                x.strip().upper()
                for x in (plate["pond_codes"] or "").split(",")
                if x.strip()
            }
            if pond in codes:
                raise PolicyViolation(
                    "SB12_PLATE_LOCKED",
                    f"停工铜牌 {plate['plate_no']} 仍悬挂（池号 {pond}），"
                    f"渡板钉平验收双签摘牌前禁止签发结晶证",
                )

    def issue_formal_grade(
        self,
        actor: OperatorProfile,
        brine_seal_id: int,
        grade_class: str,
        net_ton: float,
        moisture_pct: float,
    ) -> Dict[str, Any]:
        self.policy.assert_sealed_for_grade(brine_seal_id)
        # saltbrine-12：停工铜牌未摘（渡板验收缺双签）时，旧签发口同样禁签；
        # 跨池绑证卡路径由 BindingCompareService 在同一事务内做池号断言与铜牌闸门。
        self.assert_sb12_plate_allows_seal(brine_seal_id)
        qualified = self.policy.evaluate_grade_quality(moisture_pct, net_ton, grade_class)
        if not qualified:
            raise PolicyViolation(
                "GRADE_QUALITY",
                "分级指标未达标，不能签发合格正式分级证",
            )
        code = _cert_code()
        issued = self.store.now_iso()
        cid = self.store.execute(
            """
            INSERT INTO sb_crystal_grade(
                cert_code, brine_seal_id, grade_class, net_ton, moisture_pct,
                issued_at, issuer, qualified, voided
            ) VALUES (?,?,?,?,?,?,?,1,0)
            """,
            (
                code,
                brine_seal_id,
                grade_class,
                net_ton,
                moisture_pct,
                issued,
                actor.display_name,
            ),
        )
        self.store.audit(
            "issue_grade",
            "crystal_grade",
            cid,
            actor.username,
            {"cert_code": code, "grade_class": grade_class, "net_ton": net_ton},
        )
        return self.get_cert(cid) or {}

    def try_draft_without_seal(
        self,
        actor: OperatorProfile,
        brine_seal_id: int,
        grade_class: str,
        net_ton: float,
        moisture_pct: float,
    ) -> Dict[str, Any]:
        """仅用于前端演示被挡路径；绝不写入未封存快照的分级证。"""
        seal = self.store.fetch_one("SELECT status FROM sb_brine_seal WHERE id=?", (brine_seal_id,))
        if not seal:
            raise PolicyViolation("SEAL_MISSING", "快照不存在")
        if seal["status"] != "sealed":
            raise PolicyViolation("SEAL_NOT_SEALED", "未封存卤度快照禁止出正式分级证")
        return self.issue_formal_grade(actor, brine_seal_id, grade_class, net_ton, moisture_pct)

    def void_cert(self, actor: OperatorProfile, cert_id: int, reason: str) -> Dict[str, Any]:
        cert = self.get_cert(cert_id)
        if not cert:
            raise PolicyViolation("CERT_MISSING", "分级证不存在")
        mound = self.store.fetch_one("SELECT id FROM sb_salt_mound WHERE grade_cert_id=?", (cert_id,))
        if mound:
            raise PolicyViolation("CERT_HAS_MOUND", "已入库堆坨，禁止作废分级证")
        self.store.execute("UPDATE sb_crystal_grade SET voided=1, qualified=0 WHERE id=?", (cert_id,))
        self.store.audit("void_cert", "crystal_grade", cert_id, actor.username, {"reason": reason})
        return self.get_cert(cert_id) or {}