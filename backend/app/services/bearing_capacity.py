"""承载力分析领域服务：跨模块约束 — 分析基于原位测试数据，提交前需复核。

业务补充（geotech-survey v3）：
  * 开始分析只允许从“分析依据候选单”中的本孔、已核准测试起始；
    候选单附带测试凭据，邻孔同名测试不进入候选。
  * 开始分析时由承载力入口签发凭据。凭据只对签发它的那次分析有效。
  * 提交结果只发一次原办理号的请求，请求不携带“等待补测/更换试验”之类的选项。
    实际采用的测试必须已核准且数据完整；否则本次结果申请转“待核”保留。
  * 测试被退回只改变候选资格，不推翻已核准的原始读数；
    凭据不被收回，但只对签发它的原办理号原分析有效。
  * 已办完（已受理）的分析重投保持幂等，不得改写关联测试，也不得另开一笔分析。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.services.in_situ_test import InSituTestService
from app.store import store


PENDING_STATUS = "待核"
ACCEPTED = "已受理"
WAITING = "等待补测"
APPLICATION_FIELDS = ("分析对象", "测试编号", "实际采用测试", "采用测试", "测试")
CREDENTIAL_FIELD = "凭据编号"

RESUME_ENTRIES = [
    "补录原始数据",
    "核准原始读数",
    "登记补测",
    "从承载力列表重新打开本次办理号",
]


def _parse_kpa(value: Any) -> float:
    try:
        return float(str(value or "0").replace("kPa", "").strip())
    except (ValueError, TypeError):
        return 0.0


class BearingCapacityService(BaseModuleService):
    MODULE = "bearing_capacity"
    ENTITY = "分析结果"
    OPERATION_TERM = "开始分析"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "分析对象", "测试钻孔", "持力层深度", "承载力特征值", "变形模量",
        "分析依据", "实际采用测试", "受理情况", "分析人", "分析日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["分析对象"]
    STATUS_ORDER = ["待分析", PENDING_STATUS, "分析中", "已提交", "已复核"]
    ACTION_RULES = {
        "开始分析": "分析中",
        "提交结果": "已提交",
        "复核通过": "已复核",
        "撤回申请": PENDING_STATUS,
    }
    ACTION_ALIASES = {
        "撤销": "撤回申请",
        "撤回": "撤回申请",
        "撤销申请": "撤回申请",
    }
    SUBMIT_ACTIONS = {"提交结果"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 候选单 / 凭据
    # ------------------------------------------------------------------

    def _in_situ(self) -> InSituTestService:
        return InSituTestService()

    def candidates(self, borehole_id: str) -> dict[str, Any]:
        return self._in_situ().basis_candidates(borehole_id)

    def basis_candidates(
        self, borehole_id: str, entry: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return self._in_situ().basis_candidates(borehole_id, entry)

    def _find_test(self, borehole_id: str, test_id: str) -> dict[str, Any] | None:
        return self._in_situ()._find_test(borehole_id, test_id)

    def _credential_id(self, entry: dict[str, Any], test_id: str) -> str:
        return f"BCT-{entry.get('id')}-{test_id}"

    def _credential_for(
        self, entry: dict[str, Any], test_id: str
    ) -> dict[str, Any] | None:
        for cred in entry.get("凭据", []):
            if str(cred.get("测试编号")) == str(test_id):
                return cred
        return None

    def _issue_credential(
        self, entry: dict[str, Any], test: dict[str, Any]
    ) -> dict[str, Any]:
        """承载力入口签发凭据；凭据绑定本办理号与当时已核准的测试读数。"""
        existing = self._credential_for(entry, str(test.get("测试编号")))
        if existing:
            return existing
        credential = {
            "凭据编号": self._credential_id(entry, str(test.get("测试编号"))),
            "分析办理号": entry.get("id"),
            "测试编号": test.get("测试编号"),
            "测试钻孔": test.get("测试钻孔"),
            "签发日期": date.today().isoformat(),
            "签发人": "承载力入口",
            "状态": "有效",
            "失效原因": "",
            "测试凭据": self._in_situ().test_credential(test),
        }
        entry.setdefault("凭据", []).append(credential)
        entry["凭据编号"] = credential["凭据编号"]
        return credential

    def _sync_credentials(self, entry: dict[str, Any]) -> None:
        """凭据只对签发它的原分析有效；测试退回不推翻已核准读数，凭据不被收回。"""
        borehole = str(entry.get("测试钻孔") or "")
        for cred in entry.get("凭据", []):
            test = self._find_test(borehole, str(cred.get("测试编号") or ""))
            state, reason = self._in_situ().eligibility(test, borehole)
            if state == "可用":
                cred["状态"] = "有效"
                cred["限制"] = ""
            else:
                cred["状态"] = "有效"
                cred["限制"] = f"仅限本办理号原分析使用（{reason or '测试资格已变更'}）"

    def _credential_owner(self, credential_id: str) -> dict[str, Any] | None:
        for row in store.rows(self.MODULE):
            for cred in row.get("凭据", []):
                if str(cred.get("凭据编号")) == credential_id:
                    return row
        return None

    # ------------------------------------------------------------------
    # 分析起始（候选单 → 所选记录）
    # ------------------------------------------------------------------

    def _resolve_start_test(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str, str | None]:
        test_id = next(
            (str(values.get(f) or "").strip() for f in APPLICATION_FIELDS
             if str(values.get(f) or "").strip()),
            "",
        )
        borehole = str(values.get("测试钻孔") or "").strip()
        if not test_id:
            return None, borehole, "register_missing_分析对象"

        test = self._find_test(borehole, test_id)
        if test is None and not borehole:
            matches = [
                row for row in self._in_situ().all_tests()
                if str(row.get("测试编号")) == test_id
            ]
            if len(matches) > 1:
                return None, borehole, f"cross_constraint_bearing_{test_id}_test_ambiguous"
            test = matches[0] if matches else None
        if test is None:
            suffix = borehole or "未指定钻孔"
            return None, borehole, (
                f"cross_constraint_bearing_{test_id}_test_not_found_in_{suffix}"
            )
        return test, str(test.get("测试钻孔") or borehole), None

    def create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str]]:
        credential_id = str(values.get(CREDENTIAL_FIELD) or "").strip()
        if credential_id:
            owner = self._credential_owner(credential_id)
            if owner:
                return None, [
                    f"cross_constraint_bearing_credential_not_owned_{credential_id}"
                ]
            return None, [f"cross_constraint_bearing_credential_not_found_{credential_id}"]

        test, borehole, error = self._resolve_start_test(values)
        if error:
            return None, [error]
        state, reason = self._in_situ().eligibility(test, borehole)
        if state != "可用":
            return None, [
                f"cross_constraint_bearing_{test.get('测试编号')}_test_not_eligible_{reason}"
            ]

        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["分析对象"] = test.get("测试编号")
        entry["测试钻孔"] = borehole
        entry["status"] = "分析中"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["关联测试"] = test.get("测试编号")
        entry["证据页"] = str(values.get("证据页") or "齐全").strip() or "齐全"
        entry["申请状态"] = ""
        entry["受理情况"] = ""
        entry["挂起原因"] = ""
        entry["恢复入口"] = []
        entry["凭据"] = []
        entry["回执"] = {}
        entry["状态历史"] = [{
            "动作": "开始分析",
            "日期": date.today().isoformat(),
            "凭据编号": "",
        }]
        rows.append(entry)
        credential = self._issue_credential(entry, test)
        entry["状态历史"][-1]["凭据编号"] = credential["凭据编号"]
        entry["回执"] = {
            "结果": "已开始分析",
            "办理号": entry["id"],
            "分析对象": test.get("测试编号"),
            "凭据编号": credential["凭据编号"],
            "凭据": credential["测试凭据"],
            "说明": "已按候选单选中记录开始分析",
        }
        return entry, []

    # ------------------------------------------------------------------
    # 动作：提交结果
    # ------------------------------------------------------------------

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        if action == "开始分析":
            self._sync_credentials(entry)
            test = self._find_test(
                str(entry.get("测试钻孔") or ""), str(entry.get("分析对象") or "")
            )
            state, reason = self._in_situ().eligibility(
                test, str(entry.get("测试钻孔") or "")
            )
            if state != "可用":
                return (
                    f"cross_constraint_bearing_{entry.get('分析对象')}_test_not_eligible_{reason}"
                )
        return None

    def run_action(
        self, entry_id: int, action: str, values: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action == "提交结果":
            with store.edit(self.MODULE):
                return self._submit_result(entry_id, values or {})
        return super().run_action(entry_id, action, values)

    def _requested_test(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str | None]:
        """解析请求中的测试；只认本办理号名下的凭据，租借他人凭据直接拒绝。"""
        if values.get("候选编号") and not values.get(CREDENTIAL_FIELD):
            return None, "cross_constraint_bearing_candidate_number_only"

        explicit = [
            str(values.get(field) or "").strip()
            for field in APPLICATION_FIELDS
            if str(values.get(field) or "").strip()
        ]
        if len(set(explicit)) > 1:
            return None, "cross_constraint_bearing_multiple_tests"

        credential_id = str(values.get(CREDENTIAL_FIELD) or "").strip()
        if credential_id:
            owner = self._credential_owner(credential_id)
            if owner is None:
                return None, f"cross_constraint_bearing_credential_not_found_{credential_id}"
            if owner.get("id") != entry.get("id"):
                return None, f"cross_constraint_bearing_credential_not_owned_{credential_id}"
            credential = next(
                (c for c in entry.get("凭据", [])
                 if str(c.get("凭据编号")) == credential_id), None,
            )
            if credential is None:
                return None, f"cross_constraint_bearing_credential_not_found_{credential_id}"
            if explicit and explicit[0] != str(credential.get("测试编号")):
                return None, "cross_constraint_bearing_multiple_tests"
            return credential, None

        test_id = explicit[0] if explicit else ""
        if not test_id:
            fallback = self._credential_for(
                entry, str(entry.get("实际采用测试") or entry.get("分析对象") or "")
            )
            return fallback, None

        found = next(
            (c for c in entry.get("凭据", []) if str(c.get("测试编号")) == test_id),
            None,
        )
        return found, None

    def _submit_result(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        self._sync_credentials(entry)
        borehole = str(entry.get("测试钻孔") or "")

        credential, error = self._requested_test(entry, values)
        if error:
            return None, error

        requested_id = ""
        if credential is not None:
            requested_id = str(credential.get("测试编号") or "")
        else:
            requested_id = next(
                (str(values.get(field) or "").strip() for field in APPLICATION_FIELDS
                 if str(values.get(field) or "").strip()),
                "",
            )

        # 已完成（已受理）的申请：只做幂等重投，不换测试、不另开分析。
        borrowed_credential = bool(values.get(CREDENTIAL_FIELD)) and credential is None
        if entry.get("申请状态") == ACCEPTED:
            actual = str(entry.get("实际采用测试") or entry.get("关联测试") or "")
            if borrowed_credential:
                return None, (
                    f"cross_constraint_bearing_credential_not_owned_{values.get(CREDENTIAL_FIELD)}"
                )
            requested_kpa = values.get("承载力特征值")
            if requested_kpa is not None and _parse_kpa(requested_kpa) != _parse_kpa(
                entry.get("承载力特征值")
            ):
                return None, "cross_constraint_bearing_completed_result_cannot_change"
            if requested_id and requested_id != actual:
                return None, (
                    f"cross_constraint_bearing_completed_test_{actual}_cannot_change_to_{requested_id}"
                )
            entry["回执"] = {
                "结果": "已受理",
                "办理号": entry.get("id"),
                "实际采用测试": actual,
                "关联测试": entry.get("关联测试"),
                "凭据编号": entry.get("凭据编号"),
                "说明": "重投已完成申请，关联测试保持不变",
            }
            return entry, f"分析结果已受理，实际采用测试 {actual}（未改写关联测试）"

        # 挂起次数控制：原申请挂起后不得凭候选编号提交。
        suspended = entry.get("status") == PENDING_STATUS
        if suspended and not requested_id:
            return None, "cross_constraint_bearing_suspended_request_needs_approved_test"

        test = self._find_test(borehole, requested_id) if requested_id else None
        if requested_id and test is None:
            return None, (
                f"cross_constraint_bearing_{requested_id}_test_not_found_in_{borehole}"
            )
        if test is not None and not borehole:
            borehole = str(test.get("测试钻孔") or "")
            entry["测试钻孔"] = borehole

        state, reason = ("不可用", "缺少分析依据")
        if test is not None:
            state, reason = self._in_situ().eligibility(test, borehole)

        kpa = _parse_kpa(values.get("承载力特征值", entry.get("承载力特征值")))

        # 退回只改变候选资格；本办理号凭据签发的原分析仍按已核准读数办完。
        owned_credential = credential is not None
        if state != "可用" and not (state == "已失去资格" and owned_credential):
            if state == "已失去资格":
                return None, (
                    f"cross_constraint_bearing_{requested_id}_test_not_eligible_{reason}"
                )
            if reason not in ("原始数据待补", "原始读数待核准", "缺少分析依据"):
                return None, (
                    f"cross_constraint_bearing_{requested_id}_test_not_eligible_{reason}"
                )
            if kpa <= 0:
                return None, "cross_constraint_bearing_invalid_kpa"
            # 没有本办理号凭据的新测试：原始证据未齐，不能直接用于提交结果。
            if not owned_credential or not requested_id:
                if not requested_id:
                    return None, "cross_constraint_bearing_submit_needs_test"
                return None, (
                    f"cross_constraint_bearing_{requested_id}_test_not_eligible_{reason}"
                )
            return self._hold_pending(entry, requested_id, values, reason)

        # 原凭据名下、但证据页不全：保留本次申请，转等待补测。
        if owned_credential and (
            str(entry.get("证据页") or "") in ("缺页", "不全", "缺页待补")
            or reason == "原始数据待补"
        ):
            if kpa <= 0:
                return None, "cross_constraint_bearing_invalid_kpa"
            return self._hold_pending(entry, requested_id, values, reason or "证据页不全")

        # 本次计算只采用这一份已核准测试；凭据只对原办理号的原分析有效。
        if credential is None:
            if not requested_id:
                return None, "cross_constraint_bearing_submit_needs_test"
            if suspended and _parse_kpa(values.get("承载力特征值")) <= 0:
                return None, "cross_constraint_bearing_resume_requires_recalculation"
            if kpa <= 0:
                return None, "cross_constraint_bearing_invalid_kpa"
            credential = self._issue_credential(entry, test)
        if borrowed_credential:
            return None, (
                f"cross_constraint_bearing_credential_not_owned_{credential.get('凭据编号')}"
            )
        if kpa <= 0:
            return None, "cross_constraint_bearing_invalid_kpa"

        entry["实际采用测试"] = requested_id
        entry["分析对象"] = requested_id
        entry["承载力特征值"] = values.get("承载力特征值", entry.get("承载力特征值"))
        for field in ("持力层深度", "变形模量", "分析依据", "备注说明"):
            if values.get(field) is not None:
                entry[field] = values.get(field)
        entry["status"] = "已提交"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["申请状态"] = ACCEPTED
        entry["受理情况"] = "已办完"
        entry["挂起原因"] = ""
        entry["恢复入口"] = []
        entry["暂存结果"] = {}
        entry["凭据编号"] = credential.get("凭据编号")
        entry.setdefault("关联测试", requested_id)
        entry["回执"] = {
            "结果": "成功",
            "办理号": entry.get("id"),
            "实际采用测试": requested_id,
            "关联测试": entry.get("关联测试"),
            "凭据编号": credential.get("凭据编号"),
            "凭据": credential.get("测试凭据"),
            "可用资格": [
                item["测试编号"]
                for item in self._in_situ().basis_candidates(borehole, entry)["候选"]
            ],
            "失去资格": [
                {"测试编号": item["测试编号"], "原因": item["原因"]}
                for item in self._in_situ().basis_candidates(borehole, entry)["已失去资格"]
            ],
        }
        entry.setdefault("状态历史", []).append({
            "动作": "提交结果",
            "日期": date.today().isoformat(),
            "实际采用测试": requested_id,
            "凭据编号": credential.get("凭据编号"),
        })
        return entry, f"分析结果已提交，实际采用测试 {requested_id}"

    def _hold_pending(
        self,
        entry: dict[str, Any],
        requested_id: str,
        values: dict[str, Any],
        reason: str,
    ) -> tuple[dict[str, Any] | None, str]:
        """证据页不全：保留本次结果申请，转为等待补测。

        只更新证据/申请字段；已录入的分析结果（承载力特征值等）保持原值不动。
        """
        entry["status"] = PENDING_STATUS
        entry["pending"] = True
        entry["申请状态"] = WAITING
        entry["受理情况"] = "待核"
        entry["挂起原因"] = reason
        entry["申请测试"] = requested_id
        entry["恢复入口"] = list(RESUME_ENTRIES)
        entry.setdefault("关联测试", requested_id)
        entry["暂存结果"] = {
            "承载力特征值": entry.get("承载力特征值"),
            "持力层深度": entry.get("持力层深度"),
            "变形模量": entry.get("变形模量"),
            "日期": date.today().isoformat(),
        }
        entry["回执"] = {
            "结果": "待核",
            "办理号": entry.get("id"),
            "申请测试": requested_id,
            "原因": reason,
            "恢复入口": entry["恢复入口"],
            "说明": "本次结果申请已保留，待测试证据补齐后从原办理号重新提交",
        }
        entry.setdefault("状态历史", []).append({
            "动作": "提交结果（待核）",
            "日期": date.today().isoformat(),
            "申请测试": requested_id,
            "提交结果值": values.get("承载力特征值"),
            "原因": reason,
        })
        return entry, (
            f"测试 {requested_id} 尚不可用（{reason}），本次结果申请已转为待核"
        )

    # ------------------------------------------------------------------
    # 回执 / 办理详情
    # ------------------------------------------------------------------

    def receipt(self, entry: dict[str, Any]) -> dict[str, Any]:
        """从承载力列表打开本次计算的回执：资质、凭据、挂起与恢复入口。"""
        self._sync_credentials(entry)
        borehole = str(entry.get("测试钻孔") or "")
        basis = self._in_situ().basis_candidates(borehole, entry)
        return {
            "办理号": entry.get("id"),
            "测试钻孔": borehole,
            "分析对象": entry.get("分析对象"),
            "关联测试": entry.get("关联测试"),
            "实际采用测试": entry.get("实际采用测试"),
            "状态": entry.get("status"),
            "申请状态": entry.get("申请状态"),
            "受理情况": entry.get("受理情况"),
            "挂起原因": entry.get("挂起原因"),
            "恢复入口": entry.get("恢复入口", []),
            "暂存结果": entry.get("暂存结果", {}),
            "凭据": entry.get("凭据", []),
            "候选": basis["候选"],
            "不可用": basis["不可用"],
            "已失去资格": basis["已失去资格"],
            "先前选择": basis["先前选择"],
            "先前选择状态": basis["先前选择状态"],
            "回执": entry.get("回执", {}),
            "状态历史": entry.get("状态历史", []),
        }

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """复核通过后，将分析结果关联到该测试钻孔的数据归档。"""
        if action != "复核通过":
            return
        test_id = str(entry.get("实际采用测试") or entry.get("分析对象") or "")
        test = self._find_test(str(entry.get("测试钻孔") or ""), test_id)
        if not test:
            return
        borehole_id = test.get("测试钻孔", "")
        with store.edit("borehole_record"):
            bh_rows = store.rows("borehole_record")
            for bh in bh_rows:
                if bh.get("钻孔编号") == borehole_id:
                    bh["pending"] = False
                    break

    def compute_capacity_from_test(
        self, test_id: str, n_value: float | None = None
    ) -> dict[str, Any]:
        """基于标准贯入试验N值计算承载力估算值（Terzaghi简化法）。"""
        result = {"test_id": test_id, "method": "SPT-N值法", "n_value": n_value}
        if n_value is None:
            result["capacity_kpa"] = None
            result["note"] = "缺少N值，无法计算"
            return result
        # 简化公式：fak ≈ 35 * N for N <= 50 (kPa)
        capacity = min(35 * n_value, 2000)
        result["capacity_kpa"] = round(capacity, 1)
        result["bearing_stratum"] = "持力层估值"
        return result
