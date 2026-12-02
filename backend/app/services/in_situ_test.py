"""原位测试领域服务：跨模块约束 — 测试以钻孔为操作场地，测试数据联动承载力分析。

业务补充（geotech-survey v3）：
  * 测试原始读数需经核准（核准状态=已核准）后才可作为承载力分析依据。
  * 试验员可登记签字页缺页并退回测试；退回只影响候选资格，不推翻已核准的原始读数。
  * 退回后可录入同孔补测，补测在核准前只能列为“待核候选”。
  * 测试编号按钻孔区分（同一钻孔内唯一），邻孔同名测试不属于本孔候选。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


APPROVED = "已核准"
PENDING_APPROVAL = "待核准"
RAW_COMPLETE = "完整"
RAW_PENDING = "待补"


class InSituTestService(BaseModuleService):
    MODULE = "in_situ_test"
    ENTITY = "测试记录"
    OPERATION_TERM = "开始测试"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "测试编号", "测试钻孔", "测试类型", "测试深度", "测试结果",
        "核准状态", "原始数据", "补测类型", "原测试编号",
        "操作人", "测试日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["测试编号", "测试钻孔", "测试类型"]
    STATUS_ORDER = ["待测试", "已测试", "已记录", "已退回", "异常数据"]
    ACTION_RULES = {
        "开始测试": "已测试",
        "记录数据": "已记录",
        "核准原始读数": "已记录",
        "登记签字页缺页": "已退回",
        "补录原始数据": "已测试",
        "标记异常": "异常数据",
    }
    ACTION_ALIASES = {
        "核准读数": "核准原始读数",
        "核准原始数据": "核准原始读数",
        "核准": "核准原始读数",
        "登记缺页": "登记签字页缺页",
        "退回缺页": "登记签字页缺页",
        "退回": "登记签字页缺页",
        "录入补测": "登记补测",
        "登记补测记录": "登记补测",
        "提交原始数据": "补录原始数据",
    }
    NEGATIVE_ACTIONS = ["标记异常"]

    # ------------------------------------------------------------------
    # 创建 / 查询
    # ------------------------------------------------------------------

    def _validate_equipment_status(self, values: dict[str, Any]) -> str | None:
        """补测只是把现场已完成的读数补录归档，不新开测试，跳过设备就绪检查。"""
        if str(values.get("补测类型") or "").strip() == "补测":
            return None
        return super()._validate_equipment_status(values)

    def _create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        duplicate = self._find_test(
            str(values.get("测试钻孔") or "").strip(),
            str(values.get("测试编号") or "").strip(),
        )
        if duplicate:
            return None, ["register_duplicate_测试编号_同孔已存在"]

        entry, errors = super()._create_entry(values)
        if errors:
            return entry, errors

        entry["原始数据"] = str(values.get("原始数据") or "").strip() or RAW_PENDING
        entry["核准状态"] = str(values.get("核准状态") or "").strip() or PENDING_APPROVAL
        entry["核准人"] = str(values.get("核准人") or "").strip()
        entry["核准日期"] = str(values.get("核准日期") or "").strip()
        entry["签字页"] = str(values.get("签字页") or "").strip() or "完整"
        entry["补测类型"] = str(values.get("补测类型") or "").strip()
        entry["原测试编号"] = str(values.get("原测试编号") or "").strip()
        entry["补测需求"] = str(values.get("补测需求") or "").strip()
        entry["退回情况"] = str(values.get("退回情况") or "").strip()
        entry["退回记录"] = []
        entry["补测记录"] = []

        if entry["补测类型"] == "补测":
            source_id = entry["原测试编号"]
            source = self._find_test(str(entry.get("测试钻孔") or ""), source_id)
            if not source:
                return None, [f"cross_constraint_supplement_{source_id}_not_found"]
            if not entry["核准状态"]:
                entry["核准状态"] = PENDING_APPROVAL
            entry["status"] = "已测试"
            entry["原始数据"] = str(values.get("原始数据") or "").strip() or (
                RAW_COMPLETE if str(entry.get("测试结果") or "").strip() else RAW_PENDING
            )
            source.setdefault("补测记录", []).append(entry.get("测试编号"))
            source["补测需求"] = "已登记补测"
        return entry, []

    def _find_test(self, borehole_id: str, test_id: str) -> dict[str, Any] | None:
        """按（钻孔, 测试编号）定位测试，避免把邻孔同名测试当成本孔记录。"""
        if not test_id:
            return None
        for row in store.rows(self.MODULE):
            if str(row.get("测试编号", "")) != test_id:
                continue
            if borehole_id and str(row.get("测试钻孔", "")) != borehole_id:
                continue
            return row
        return None

    def tests_for_borehole(self, borehole_id: str) -> list[dict[str, Any]]:
        """本钻孔下的全部测试，严格按钻孔过滤，邻孔同名测试不进入。"""
        if not borehole_id:
            return []
        return [
            row for row in store.rows(self.MODULE)
            if str(row.get("测试钻孔", "")) == str(borehole_id)
        ]

    def all_tests(self) -> list[dict[str, Any]]:
        return list(store.rows(self.MODULE))

    # ------------------------------------------------------------------
    # 候选资格
    # ------------------------------------------------------------------

    def eligibility(
        self, test: dict[str, Any] | None, borehole_id: str | None = None
    ) -> tuple[str, str]:
        """返回（资格, 原因）：可用 / 不可用 / 已失去资格。"""
        if not test:
            return "不可用", "测试不存在"
        if borehole_id and str(test.get("测试钻孔", "")) != str(borehole_id):
            return "不可用", "非本孔测试"
        if test.get("status") == "异常数据":
            return "不可用", "测试数据异常"
        own_returns = [
            r for r in test.get("退回记录", [])
            if str(r.get("原测试编号") or "") == str(test.get("测试编号"))
        ]
        if test.get("status") == "已退回" or own_returns:
            reason = str(
                test.get("退回原因")
                or next(
                    (r.get("退回原因") for r in test.get("退回记录", [])
                     if r.get("退回原因") and str(r.get("原测试编号") or "") == str(test.get("测试编号"))),
                    "",
                )
            )
            return "已失去资格", f"已退回：{reason or '证据页不全'}"
        if str(test.get("原始数据") or RAW_PENDING) != RAW_COMPLETE:
            return "不可用", "原始数据待补"
        if str(test.get("核准状态") or PENDING_APPROVAL) != APPROVED:
            return "不可用", "原始读数待核准"
        return "可用", ""

    def test_credential(self, test: dict[str, Any]) -> dict[str, Any]:
        """测试凭据：核准读数、原始数据、签字页与补测关联的证据快照。"""
        return {
            "凭据编号": f"TCRED-{test.get('id')}",
            "测试编号": test.get("测试编号"),
            "测试钻孔": test.get("测试钻孔"),
            "测试类型": test.get("测试类型"),
            "测试深度": test.get("测试深度"),
            "测试结果": test.get("测试结果"),
            "核准状态": test.get("核准状态") or PENDING_APPROVAL,
            "核准人": test.get("核准人", ""),
            "核准日期": test.get("核准日期", ""),
            "原始数据": test.get("原始数据", RAW_PENDING),
            "签字页": test.get("签字页", "完整"),
            "退回情况": test.get("退回情况", ""),
            "补测类型": test.get("补测类型", ""),
            "原测试编号": test.get("原测试编号", ""),
            "数据状态": test.get("status"),
        }

    def basis_candidates(
        self, borehole_id: str, entry: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """分析依据候选单：本孔测试列表、测试凭据以及已失去的资格。"""
        tests = self.tests_for_borehole(borehole_id)
        candidates: list[dict[str, Any]] = []
        unavailable: list[dict[str, Any]] = []
        lost: list[dict[str, Any]] = []
        previous_id = ""
        if entry:
            previous_id = str(
                entry.get("实际采用测试") or entry.get("分析对象") or ""
            )
            credential = entry.get("凭据") or {}
            previous_id = previous_id or str(credential.get("测试编号") or "")

        for row in tests:
            state, reason = self.eligibility(row, borehole_id)
            item = {
                "测试编号": row.get("测试编号"),
                "测试钻孔": row.get("测试钻孔"),
                "测试类型": row.get("测试类型"),
                "测试深度": row.get("测试深度"),
                "测试结果": row.get("测试结果"),
                "状态": row.get("status"),
                "资格": state,
                "原因": reason,
                "可用": state == "可用",
                "先前选择": bool(previous_id) and str(row.get("测试编号")) == previous_id,
                "凭据": self.test_credential(row),
            }
            if state == "可用":
                candidates.append(item)
            elif state == "已失去资格":
                lost.append(item)
            else:
                unavailable.append(item)

        previous: dict[str, Any] | None = None
        if previous_id:
            for group in (candidates, unavailable, lost):
                previous = next(
                    (i for i in group if str(i["测试编号"]) == previous_id), previous
                )
                if previous:
                    break
            if previous is None:
                previous = {
                    "测试编号": previous_id,
                    "先前选择": True,
                    "资格": "不可用",
                    "原因": "原依据不在本孔测试列表中",
                }

        return {
            "测试钻孔": borehole_id,
            "候选": candidates,
            "不可用": unavailable,
            "已失去资格": lost,
            "先前选择": previous,
            "先前选择状态": (previous or {}).get("资格", ""),
            "可用数量": len(candidates),
        }

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------

    def run_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        action = self.ACTION_ALIASES.get(action, action)
        return super().run_action(entry_id, action, values)

    def _check_action_values(
        self, entry: dict[str, Any], action: str, values: dict[str, Any]
    ) -> str | None:
        if action == "核准原始读数":
            if str(entry.get("原始数据") or RAW_PENDING) != RAW_COMPLETE:
                return (
                    f"cross_constraint_in_situ_{entry.get('测试编号')}_raw_data_pending"
                )
            if not str(entry.get("测试结果") or "").strip():
                return (
                    f"cross_constraint_in_situ_{entry.get('测试编号')}_raw_data_missing"
                )
        if action == "登记签字页缺页":
            if entry.get("status") == "已退回":
                return "该测试已退回，无需重复登记缺页"
        if action == "补录原始数据":
            raw = (
                values.get("测试结果") or values.get("原始数据读数")
                or entry.get("测试结果")
            )
            if not str(raw or "").strip():
                return (
                    f"cross_constraint_in_situ_{entry.get('测试编号')}_raw_data_missing"
                )
            if values.get("测试结果") or values.get("原始数据读数"):
                entry["测试结果"] = str(
                    values.get("测试结果") or values.get("原始数据读数")
                )
        if action == "登记补测":
            new_id = str(values.get("测试编号") or "").strip()
            if not new_id:
                return "登记补测需填写补测测试编号"
            if not str(values.get("测试类型") or "").strip():
                return "登记补测需填写测试类型"
            if self._find_test(str(entry.get("测试钻孔") or ""), new_id):
                return f"register_duplicate_测试编号_{new_id}_同孔已存在"
        return None

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        if action != "登记补测":
            return super()._run_action(entry_id, action, values)

        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        error = self._check_action_values(entry, action, values)
        if error:
            return None, error

        borehole = str(entry.get("测试钻孔") or "")
        new_id = str(values.get("测试编号") or "").strip()
        rows = store.rows(self.MODULE)
        supplement = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            "status": "已测试",
            "pending": True,
            "abnormal": False,
            "测试编号": new_id,
            "测试钻孔": borehole,
            "测试类型": str(values.get("测试类型") or entry.get("测试类型") or ""),
            "测试深度": str(values.get("测试深度") or ""),
            "测试结果": str(values.get("测试结果") or ""),
            "核准状态": PENDING_APPROVAL,
            "原始数据": (
                RAW_COMPLETE
                if str(values.get("原始数据读数") or values.get("测试结果") or "").strip()
                else RAW_PENDING
            ),
            "签字页": str(values.get("签字页") or "完整"),
            "补测类型": "补测",
            "原测试编号": str(entry.get("测试编号") or ""),
            "补测需求": "",
            "退回情况": "",
            "核准人": "",
            "核准日期": "",
            "补测记录": [],
            "补测依据": [{
                "原测试编号": entry.get("测试编号"),
                "退回原因": str(entry.get("退回情况") or "签字页缺页"),
                "登记日期": str(values.get("补测日期") or date.today().isoformat()),
            }],
            "操作人": str(values.get("操作人") or ""),
            "测试日期": str(values.get("测试日期") or date.today().isoformat()),
            "备注说明": str(values.get("备注说明") or "同孔补测"),
        }
        rows.append(supplement)
        entry.setdefault("补测记录", []).append(new_id)
        entry["补测需求"] = "已登记补测"
        entry["补测编号"] = new_id
        return entry, f"已登记同孔补测 {new_id}，待核准"

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """核准/退回/记录数据时补齐证据字段，并联动钻孔异常标记。"""
        if action == "标记异常":
            bh_id = entry.get("测试钻孔", "")
            with store.edit("borehole_record"):
                bh_rows = store.rows("borehole_record")
                for bh in bh_rows:
                    if bh.get("钻孔编号") == bh_id:
                        bh["abnormal"] = True
                        break
        elif action == "记录数据":
            if str(entry.get("测试结果") or "").strip():
                entry["原始数据"] = RAW_COMPLETE
            entry.setdefault("核准状态", PENDING_APPROVAL)
        elif action == "核准原始读数":
            entry["核准状态"] = APPROVED
            entry["核准人"] = str(entry.get("核准人") or "审核员")
            entry["核准日期"] = str(entry.get("核准日期") or date.today().isoformat())
            entry["原始数据"] = RAW_COMPLETE
            entry["签字页"] = str(entry.get("签字页") or "完整")
            source_id = str(entry.get("原测试编号") or "")
            if source_id:
                source = self._find_test(str(entry.get("测试钻孔") or ""), source_id)
                if source:
                    source["补测需求"] = "补测已核准"
                    source["补测核准"] = {
                        "测试编号": entry.get("测试编号"),
                        "核准日期": entry.get("核准日期"),
                    }
        elif action == "登记签字页缺页":
            reason = str(entry.get("退回原因") or "签字页缺页")
            entry["status"] = "已退回"
            entry["pending"] = True
            entry["签字页"] = "缺页"
            entry["退回原因"] = reason
            entry["退回情况"] = f"{reason}，已退回"
            entry["补测需求"] = "待补测"
            entry.setdefault("退回记录", []).append({
                "退回人": str(entry.get("退回人") or "试验员"),
                "退回原因": reason,
                "退回日期": str(entry.get("退回日期") or date.today().isoformat()),
                "原状态": "已记录",
                "原核准状态": entry.get("核准状态") or PENDING_APPROVAL,
            })
        elif action == "补录原始数据":
            entry["原始数据"] = RAW_COMPLETE
            entry["补录日期"] = str(entry.get("补录日期") or date.today().isoformat())

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """开始测试前钻孔须已钻进；记录数据前设备须已标定。"""
        if action == "开始测试":
            bh_id = entry.get("测试钻孔", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_in_situ_{bh_id}_borehole_not_started"
        if action == "记录数据":
            equip_rows = store.rows("equipment_calib")
            valid_equip = any(
                r.get("status") == "已标定" and not r.get("abnormal")
                for r in equip_rows
            )
            if not valid_equip and equip_rows:
                return "cross_constraint_in_situ_no_valid_equipment"
        return None

    # ------------------------------------------------------------------
    # 旧接口保留
    # ------------------------------------------------------------------

    def get_tests_for_bearing_capacity(self, borehole_id: str) -> list[dict[str, Any]]:
        """获取可用于承载力分析的测试数据（仅本孔、已核准、原始数据完整）。"""
        return [
            row for row in self.tests_for_borehole(borehole_id)
            if self.eligibility(row, borehole_id)[0] == "可用"
        ]
