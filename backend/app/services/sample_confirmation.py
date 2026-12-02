"""土样确认回执领域服务（v3 新增）。

一份确认回执记录样品员一次确认尝试中「实际消费」的试验报告：
  - 接件登记时逐份领取报告签署凭据，每个试验项目只能持有一份合格报告；
  - 凭据具有独占性：已交给某一回执的报告，其他回执不能再领取；
  - 重做受理不撤销已交付凭据：原回执仍可沿原报告完成确认；
  - 暂缓发放/待复核的报告不能被任何回执新领取；
  - 提交确认时两项齐全 → 正式回执（已确认）；缺项 → 项目暂挂，
    待补项目指向正在重做的试验，已领取的另一项报告保留、无须重新提交；
  - 正式回执冻结报告快照，事后原报告进入重做流程仍可打开当次两份报告。
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 回执状态
ST_RECEIVED_PARTIAL = "接件中"      # 已领取部分报告，尚未提交
ST_SUSPENDED = "项目暂挂"          # 已提交但有项目等待补验
ST_CONFIRMED = "已确认"            # 正式回执
ST_WAITING = "待接件"              # 新建确认尝试，尚未领取任何报告


class SampleConfirmationService(BaseModuleService):
    MODULE = "sample_confirmation"
    ENTITY = "确认回执"
    OPERATION_TERM = "登记回执"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "回执编号", "样品编号", "土样核对状态", "直剪依据", "压缩依据",
        "待补项目", "接件日期", "确认日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["回执编号", "样品编号"]
    STATUS_ORDER = [ST_WAITING, ST_RECEIVED_PARTIAL, ST_SUSPENDED, ST_CONFIRMED]
    ACTION_RULES = {
        "接件登记": ST_RECEIVED_PARTIAL,
        "提交确认": ST_CONFIRMED,
    }
    NEGATIVE_ACTIONS: list[str] = []
    # 不改变状态、只调整凭据的动作
    CREDENTIAL_ACTIONS = {"退回报告"}

    # ------------------------------------------------------------------
    # 登记：新开一笔确认尝试，必须重新核对自己的土样
    # ------------------------------------------------------------------
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            missing = [
                field for field in self.REQUIRED_FIELDS
                if not str(values.get(field) or "").strip()
            ]
            if missing:
                return None, ["register_missing_" + field for field in missing]

            sample_id = str(values.get("样品编号", "")).strip()
            soil = next(
                (r for r in store.rows("soil_sample")
                 if r.get("样品编号") == sample_id),
                None,
            )
            if soil is None:
                return None, [f"cross_constraint_confirmation_{sample_id}_sample_not_found"]
            if soil.get("abnormal"):
                return None, [f"cross_constraint_confirmation_{sample_id}_sample_abnormal"]

            rows = store.rows(self.MODULE)
            entry: dict[str, Any] = {
                "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
                "status": ST_WAITING,
                "pending": True,
                "abnormal": False,
                "回执编号": str(values.get("回执编号", "")).strip(),
                "样品编号": sample_id,
                "土样核对状态": "已核对",
                "直剪依据": "",
                "压缩依据": "",
                "待补项目": "",
                "接件日期": "",
                "确认日期": "",
                "备注说明": values.get("备注说明", ""),
                # 实际消费的报告凭据（含快照），不在列表字段中平铺
                "已消费报告": [],
                "确认快照": [],
            }
            rows.append(entry)
            return entry, []

    # ------------------------------------------------------------------
    # 动作：接件登记 / 提交确认，payload 携带报告编号列表
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        payload: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if action not in self.ACTION_RULES and action not in self.CREDENTIAL_ACTIONS:
                return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
            if entry["status"] == ST_CONFIRMED:
                return None, (
                    f"cross_constraint_confirmation_{entry['回执编号']}_already_confirmed"
                )

            if action == "接件登记":
                return self._receive_reports(entry, payload or {})
            if action == "退回报告":
                return self._return_reports(entry, payload or {})
            return self._submit_confirmation(entry)

    # ------------------------------------------------------------------
    # 接件登记：领取报告签署凭据
    # ------------------------------------------------------------------
    def _receive_reports(
        self, entry: dict[str, Any], payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        report_codes = [str(c).strip() for c in (payload.get("reports") or []) if str(c).strip()]
        if not report_codes:
            return None, "cross_constraint_confirmation_no_report_offered"

        sample_id = entry["样品编号"]
        lab_rows = store.rows("lab_test")
        held_codes = {item["报告编号"] for item in entry["已消费报告"]}

        for code in report_codes:
            report = next((r for r in lab_rows if r.get("试验编号") == code), None)
            if report is None:
                return None, f"cross_constraint_confirmation_report_{code}_not_found"
            if report.get("样品编号") != sample_id:
                return None, f"cross_constraint_confirmation_report_{code}_other_sample"
            if code in held_codes:
                continue  # 本回执已领取，幂等跳过

            # 重做结果已录入但尚未复核：不能代替已有报告参与确认（精确语义）
            if report.get("status") == "待复核":
                return None, (
                    f"cross_constraint_confirmation_report_{code}_review_pending"
                )
            # 暂缓发放：原报告进入重做流程（重做中）或复核通过后旧版停用。
            # 已交给原回执的凭据不受影响——在前面的持有判断中已直接跳过。
            if report.get("报告发放状态") != "正常发放":
                return None, f"cross_constraint_confirmation_report_{code}_issue_held"
            if report.get("status") not in ("已报告", "已复核"):
                return None, (
                    f"cross_constraint_confirmation_report_{code}_not_qualified"
                )

            # 独占性：不得借用已交给其他确认的签署凭据
            owner = self._find_credential_owner(sample_id, code, exclude_id=entry["id"])
            if owner is not None:
                return None, (
                    f"cross_constraint_confirmation_report_{code}_held_by_{owner}"
                )

            # 每个试验项目只能使用一份合格报告
            project = str(report.get("试验项目", ""))
            if any(item["试验项目"] == project for item in entry["已消费报告"]):
                return None, (
                    f"cross_constraint_confirmation_project_{project}_duplicate_report"
                )

            entry["已消费报告"].append(self._snapshot(report))
            held_codes.add(code)

        self._refresh_flat_fields(entry)
        entry["status"] = ST_RECEIVED_PARTIAL
        entry["pending"] = True
        entry["接件日期"] = entry["接件日期"] or date.today().isoformat()
        return entry, f"回执{entry['回执编号']}已接件{len(report_codes)}份报告"

    # ------------------------------------------------------------------
    # 退回报告：样品员可保留压缩、只暂挂直剪（退回后凭据释放，可重新接件）
    # ------------------------------------------------------------------
    def _return_reports(
        self, entry: dict[str, Any], payload: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        report_codes = [str(c).strip() for c in (payload.get("reports") or []) if str(c).strip()]
        if not report_codes:
            return None, "cross_constraint_confirmation_no_report_offered"
        held = {item["报告编号"] for item in entry["已消费报告"]}
        unknown = [c for c in report_codes if c not in held]
        if unknown:
            return None, (
                f"cross_constraint_confirmation_report_{unknown[0]}_not_held"
            )
        entry["已消费报告"] = [
            item for item in entry["已消费报告"]
            if item["报告编号"] not in report_codes
        ]
        self._refresh_flat_fields(entry)
        if not entry["已消费报告"]:
            entry["status"] = ST_WAITING
        return entry, f"回执{entry['回执编号']}已退回报告：{'、'.join(report_codes)}"

    # ------------------------------------------------------------------
    # 提交确认：齐全则落正式回执，缺项则暂挂并指向待补项目
    # ------------------------------------------------------------------
    def _submit_confirmation(
        self, entry: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        sample_id = entry["样品编号"]
        if not entry["已消费报告"]:
            return None, (
                f"cross_constraint_confirmation_{entry['回执编号']}_no_credential"
            )

        required_projects = self._required_projects(sample_id)
        held_projects = {item["试验项目"] for item in entry["已消费报告"]}
        missing = sorted(required_projects - held_projects)

        if missing:
            # 不能把旧直剪和新压缩凑成已完成：缺项只能暂挂
            entry["status"] = ST_SUSPENDED
            entry["pending"] = True
            entry["待补项目"] = "、".join(missing)
            self._refresh_flat_fields(entry)
            return entry, (
                f"回执{entry['回执编号']}已暂挂，待补项目：{entry['待补项目']}；"
                "已接件报告保留，无须重新提交"
            )

        entry["status"] = ST_CONFIRMED
        entry["pending"] = False
        entry["abnormal"] = False
        entry["待补项目"] = ""
        entry["确认日期"] = date.today().isoformat()
        # 冻结当次使用的两份报告，事后报告重做仍可打开
        entry["确认快照"] = [dict(item) for item in entry["已消费报告"]]
        self._refresh_flat_fields(entry)
        self._mark_sample_confirmed(entry)
        return entry, f"回执{entry['回执编号']}已落正式回执，依据可全程追溯"

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    @staticmethod
    def _snapshot(report: dict[str, Any]) -> dict[str, Any]:
        return {
            "报告编号": report.get("试验编号", ""),
            "原报告编号": report.get("原报告编号", report.get("试验编号", "")),
            "试验项目": report.get("试验项目", ""),
            "试验结果": report.get("试验结果", ""),
            "报告版本": report.get("报告版本", 1),
            "重做批次": report.get("重做批次", 0),
            "领取时状态": report.get("status", ""),
            "领取时发放状态": report.get("报告发放状态", "正常发放"),
            "复核结论": report.get("复核结论", ""),
        }

    @staticmethod
    def _find_credential_owner(
        sample_id: str, report_code: str, exclude_id: int
    ) -> str | None:
        """返回已持有该报告凭据的其他回执编号（含暂挂中的原确认）。"""
        for other in store.rows("sample_confirmation"):
            if other.get("id") == exclude_id or other.get("样品编号") != sample_id:
                continue
            codes = {item.get("报告编号") for item in other.get("已消费报告", [])}
            if report_code in codes:
                return str(other.get("回执编号", ""))
        return None

    @staticmethod
    def _required_projects(sample_id: str) -> set[str]:
        return {
            str(r.get("试验项目", ""))
            for r in store.rows("lab_test")
            if r.get("样品编号") == sample_id and str(r.get("试验项目", ""))
        }

    @staticmethod
    def _refresh_flat_fields(entry: dict[str, Any]) -> None:
        """把消费凭据同步到列表平铺字段，便于清单与筛选直接展示。

        已退回的项目要清空对应依据，不能残留旧报告编号。
        """
        held = {item.get("试验项目", ""): item.get("报告编号", "")
                for item in entry["已消费报告"]}
        entry["直剪依据"] = held.get("直剪", "")
        entry["压缩依据"] = held.get("压缩", "")

    def _mark_sample_confirmed(self, entry: dict[str, Any]) -> None:
        sample_id = entry["样品编号"]
        with store.edit("soil_sample"):
            for soil in store.rows("soil_sample"):
                if soil.get("样品编号") == sample_id:
                    soil["status"] = "检测完成"
                    soil["pending"] = False
                    soil["abnormal"] = False
                    soil["确认回执编号"] = entry["回执编号"]
                    break

    # ------------------------------------------------------------------
    # 查询：确认工作台数据
    # ------------------------------------------------------------------
    def confirmation_overview(self, sample_id: str) -> dict[str, Any]:
        """土样确认工作台：合格报告、报告重做链、本样品全部回执。"""
        lab_rows = [
            r for r in store.rows("lab_test") if r.get("样品编号") == sample_id
        ]
        # 原报告 → 重做记录/复核结果
        chains: dict[str, list[dict[str, Any]]] = {}
        for row in lab_rows:
            key = row.get("原报告编号") or row.get("试验编号")
            chains.setdefault(str(key), []).append(row)

        receipts = [
            r for r in store.rows(self.MODULE) if r.get("样品编号") == sample_id
        ]
        eligible = [
            {
                "报告编号": r.get("试验编号"),
                "试验项目": r.get("试验项目"),
                "试验结果": r.get("试验结果"),
                "状态": r.get("status"),
                "报告发放状态": r.get("报告发放状态"),
                "报告版本": r.get("报告版本", 1),
            }
            for r in lab_rows
            if r.get("status") in ("已报告", "已复核")
        ]
        return {
            "sample_id": sample_id,
            "eligible_reports": eligible,
            "report_chains": chains,
            "receipts": receipts,
        }
