"""室内试验领域服务。

报告生命周期（v3：报告重做与复核）：
  待试验 → 试验中 → 已报告（报告发放，可被确认回执领取）
  已报告 → 申请重做 → 重做中（原报告进入暂缓发放：不能再被新回执领取，
           但已交给原回执的签署凭据不撤销）
  重做中 → 提交报告 → 待复核（结果已录入但未复核，不能参与确认）
  待复核 → 复核通过 → 已复核（新报告发放，可被确认使用）
  待复核 → 复核不通过 → 重做中（继续复测）

每条试验记录通过「重做批次/原报告编号」关联：
  原报告（version=1, 原报告编号=自身编号）
  重做记录（version>1, 原报告编号=原报告编号, 重做批次递增）
室内试验列表因此可以同时关联原报告、重做记录与复核结果。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


# 重做期间原报告的发放状态：已交给原确认的凭据仍有效，但停止向其他确认发放
HOLD_ISSUE = "暂缓发放"
ISSUE_OPEN = "正常发放"


class LabTestService(BaseModuleService):
    MODULE = "lab_test"
    ENTITY = "试验记录"
    OPERATION_TERM = "开始试验"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "试验编号", "样品编号", "试验项目", "试验方法", "试验结果",
        "试验人", "试验日期", "备注说明",
        # 溯源扩展字段（列表直接关联原报告、重做记录与复核结果）
        "报告版本", "原报告编号", "重做批次", "报告发放状态", "复核结论", "复核人", "复核日期",
    ]
    REQUIRED_FIELDS = ["试验编号", "样品编号", "试验项目"]
    STATUS_ORDER = ["待试验", "试验中", "已报告", "重做中", "待复核", "已复核"]
    ACTION_RULES = {
        "开始试验": "试验中",
        "提交报告": "已报告",
        "申请重做": "重做中",
        "重做登记": "重做中",
        "复核通过": "已复核",
        "复核不通过": "重做中",
        "录入结果": "",  # 只写结果字段，不改变状态（供重做记录录入复测值）
    }
    NEGATIVE_ACTIONS = ["申请重做", "复核不通过"]

    # ------------------------------------------------------------------
    # 登记补全：新试验记录默认是首版报告
    # ------------------------------------------------------------------
    def _post_create(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> None:
        entry.setdefault("报告版本", 1)
        entry.setdefault("原报告编号", entry.get("试验编号", ""))
        entry.setdefault("重做批次", 0)
        entry.setdefault("报告发放状态", ISSUE_OPEN)
        entry.setdefault("复核结论", "")
        entry.setdefault("复核人", "")
        entry.setdefault("复核日期", "")

    # ------------------------------------------------------------------
    # 约束检查
    # ------------------------------------------------------------------
    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """开始试验前：样品必须已送检，设备标定须有效。"""
        if action == "开始试验":
            sample_id = entry.get("样品编号", "")
            soil_rows = store.rows("soil_sample")
            soil = next((r for r in soil_rows if r.get("样品编号") == sample_id), None)
            if not soil:
                return f"cross_constraint_lab_test_{sample_id}_sample_not_found"
            if soil.get("status") not in ("已送检", "检测完成"):
                return f"cross_constraint_lab_test_{sample_id}_sample_not_sent"
            equip_rows = store.rows("equipment_calib")
            valid_equip = any(
                r.get("status") == "已标定" and not r.get("abnormal")
                for r in equip_rows
            )
            if not valid_equip and equip_rows:
                return "cross_constraint_lab_test_no_valid_equipment"

        if action == "提交报告":
            if not str(entry.get("试验结果", "")).strip():
                return "cross_constraint_lab_test_no_result"
            # 重做记录（报告版本 > 1）提交后在 _submit_report 中改写为「待复核」

        if action == "申请重做":
            if entry.get("status") != "已报告":
                return f"cross_constraint_lab_test_{entry.get('试验编号')}_redo_not_reported"

        if action in ("复核通过", "复核不通过"):
            if entry.get("status") != "待复核":
                return f"cross_constraint_lab_test_{entry.get('试验编号')}_review_not_pending"
        return None

    # ------------------------------------------------------------------
    # 动作分发（重写基类：重做链路有额外副作用与状态改写）
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            return self._run_lab_action(entry_id, action, payload or {})

    def _run_lab_action(
        self,
        entry_id: int,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        constraint_err = self._check_cross_constraint(entry, action, target)
        if constraint_err:
            return None, constraint_err

        rows = store.rows(self.MODULE)

        if action == "录入结果":
            return self._enter_result(entry, payload or {})
        if action == "申请重做":
            return self._apply_redo(entry, rows)
        if action == "重做登记":
            return self._register_redo(entry, rows)
        if action == "提交报告":
            return self._submit_report(entry, rows, target)
        if action in ("复核通过", "复核不通过"):
            return self._apply_review(entry, rows, action, target)
        if action == "开始试验":
            entry["status"] = target
            entry["pending"] = True
            return entry, f"{self.ENTITY}已{action}"

        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _enter_result(
        self, entry: dict[str, Any], payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """录入复测结果（如重做直剪 0.46），不改变状态；提交报告后才进入待复核。"""
        if entry.get("status") not in ("试验中", "重做中"):
            return None, (
                f"cross_constraint_lab_test_{entry.get('试验编号')}_result_not_enterable"
            )
        values = payload.get("values") or {}
        result = str(values.get("试验结果", "")).strip()
        if not result:
            return None, "cross_constraint_lab_test_no_result"
        entry["试验结果"] = result
        if values.get("试验日期"):
            entry["试验日期"] = str(values["试验日期"])
        if values.get("试验人"):
            entry["试验人"] = str(values["试验人"])
        if values.get("备注说明"):
            entry["备注说明"] = str(values["备注说明"])
        return entry, f"试验记录{entry['试验编号']}已录入结果{result}"

    def _apply_redo(
        self, entry: dict[str, Any], rows: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], str]:
        """受理重做：原报告暂缓发放，等待重做登记。

        不撤销已交给确认回执的签署凭据（回执里保存的快照仍然可打开），
        仅阻止其他确认再领取这份报告。
        """
        entry["status"] = "重做中"
        entry["pending"] = True
        entry["abnormal"] = True
        entry["报告发放状态"] = HOLD_ISSUE
        return entry, f"试验记录已受理重做，原报告{entry['试验编号']}暂缓发放"

    def _register_redo(
        self, entry: dict[str, Any], rows: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, str]:
        """从一条「重做中」的原报告登记同批次重做记录。"""
        if entry.get("status") != "重做中":
            return None, (
                f"cross_constraint_lab_test_{entry.get('试验编号')}_redo_not_accepted"
            )
        origin_code = entry["试验编号"]
        batch = int(entry.get("重做批次", 0) or 0) + 1
        new_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        redo = {
            "id": new_id,
            "status": "重做中",
            "pending": True,
            "abnormal": True,
            "试验编号": f"{origin_code}-R{batch}",
            "样品编号": entry.get("样品编号", ""),
            "试验项目": entry.get("试验项目", ""),
            "试验方法": entry.get("试验方法", ""),
            "试验结果": "",
            "试验人": entry.get("试验人", ""),
            "试验日期": "",
            "备注说明": f"重做批次{batch}，核对同一试样复测一致性",
            "报告版本": int(entry.get("报告版本", 1) or 1) + batch,
            "原报告编号": origin_code,
            "重做批次": batch,
            "报告发放状态": HOLD_ISSUE,
            "复核结论": "",
            "复核人": "",
            "复核日期": "",
        }
        entry["重做批次"] = batch
        rows.append(redo)
        return redo, f"已登记重做记录{redo['试验编号']}，关联原报告{origin_code}"

    def _submit_report(
        self,
        entry: dict[str, Any],
        rows: list[dict[str, Any]],
        target: str,
    ) -> tuple[dict[str, Any], str]:
        """提交报告：首次报告直接发放；重做报告进入待复核，复核前不能参与确认。"""
        is_redo = int(entry.get("报告版本", 1) or 1) > 1
        if is_redo:
            entry["status"] = "待复核"
            entry["pending"] = True
            entry["abnormal"] = True
            entry["报告发放状态"] = HOLD_ISSUE
            return entry, (
                f"重做结果{entry['试验编号']}已录入，待室内复核；"
                "复核通过前不得作为确认依据"
            )
        entry["status"] = target
        entry["pending"] = False
        entry["abnormal"] = False
        entry.setdefault("报告版本", 1)
        entry.setdefault("原报告编号", entry["试验编号"])
        entry.setdefault("重做批次", 0)
        entry["报告发放状态"] = ISSUE_OPEN
        self._propagate_sample_reported(entry)
        return entry, f"{self.ENTITY}已提交报告"

    def _apply_review(
        self,
        entry: dict[str, Any],
        rows: list[dict[str, Any]],
        action: str,
        target: str,
    ) -> tuple[dict[str, Any], str]:
        """复核重做结果：通过后新报告发放，同项目原报告停止发放。"""
        entry["复核日期"] = entry.get("复核日期") or ""
        if action == "复核通过":
            entry["status"] = "已复核"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["报告发放状态"] = ISSUE_OPEN
            entry["复核结论"] = "复核通过，复测一致性合格"
            # 同一试样同一项目的历史报告停止发放（已领取的凭据不受影响）
            for other in rows:
                if (
                    other is not entry
                    and other.get("样品编号") == entry.get("样品编号")
                    and other.get("试验项目") == entry.get("试验项目")
                ):
                    other["报告发放状态"] = HOLD_ISSUE
            self._propagate_sample_reported(entry)
            return entry, f"重做报告{entry['试验编号']}复核通过并发放"

        entry["status"] = target  # 重做中
        entry["pending"] = True
        entry["abnormal"] = True
        entry["复核结论"] = "复核不通过，需继续复测"
        entry["报告发放状态"] = HOLD_ISSUE
        return entry, f"重做报告{entry['试验编号']}复核不通过，继续重做"

    def _propagate_sample_reported(self, entry: dict[str, Any]) -> None:
        sample_id = entry.get("样品编号", "")
        with store.edit("soil_sample"):
            for soil in store.rows("soil_sample"):
                if soil.get("样品编号") == sample_id:
                    # 土样是否检测完成由确认回执决定，这里只清除待办/异常标记
                    soil["pending"] = False
                    soil["abnormal"] = False
                    break

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """保留给基类契约的空实现；级联在各动作内处理。"""
        return None

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def get_tests_by_sample(self, sample_id: str) -> list[dict[str, Any]]:
        """获取某样品的所有试验记录（含原报告与重做记录）。"""
        rows = store.rows(self.MODULE)
        return [r for r in rows if r.get("样品编号") == sample_id]

    def get_report_chain(self, report_code: str) -> list[dict[str, Any]]:
        """按原报告编号取回整组报告：原报告 + 各次重做记录 + 复核结果。"""
        rows = store.rows(self.MODULE)
        return [
            r for r in rows
            if r.get("试验编号") == report_code or r.get("原报告编号") == report_code
        ]

    def eligible_reports(self, sample_id: str) -> list[dict[str, Any]]:
        """样品当前可被确认回执领取的合格报告。

        合格条件：已报告/已复核、报告发放状态为正常发放、重做结果须已复核。
        每个试验项目只返回最新一份合格报告。
        """
        latest: dict[str, dict[str, Any]] = {}
        for row in store.rows(self.MODULE):
            if row.get("样品编号") != sample_id:
                continue
            if row.get("status") not in ("已报告", "已复核"):
                continue
            if row.get("报告发放状态") != ISSUE_OPEN:
                continue
            project = str(row.get("试验项目", ""))
            old = latest.get(project)
            if old is None or int(row.get("报告版本", 1) or 1) >= int(
                old.get("报告版本", 1) or 1
            ):
                latest[project] = row
        return list(latest.values())

    def compute_test_summary(self, sample_id: str) -> dict[str, Any]:
        """对一个样品所有试验进行汇总统计。"""
        tests = self.get_tests_by_sample(sample_id)
        issued = [
            t for t in tests
            if t.get("status") in ("已报告", "已复核")
            and t.get("报告发放状态") == ISSUE_OPEN
        ]
        projects = {str(t.get("试验项目", "")) for t in tests}
        return {
            "sample_id": sample_id,
            "total_tests": len(tests),
            "completed": len(issued),
            "pending_tests": len(projects) - len({t.get("试验项目") for t in issued}),
            "all_done": len(issued) >= len(projects) and bool(projects),
        }
