"""土样采集领域服务：跨模块约束 — 取样前需钻孔已开孔，送检前需确认样品完整性。

v3：确认结果必须以「确认回执」为依据。样品员在 sample_confirmation 模块
逐份接件、落正式回执后，本模块的「确认结果」才能把土样推进为检测完成；
暂挂回执（等待直剪补验）不视为确认完成。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SoilSampleService(BaseModuleService):
    MODULE = "soil_sample"
    ENTITY = "土样档案"
    OPERATION_TERM = "登记样品"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "样品编号", "取样钻孔", "取样深度", "样品类型", "取样方法", "取样人",
        "取样日期", "确认回执编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["样品编号", "取样钻孔", "取样深度"]
    STATUS_ORDER = ["待取样", "已取样", "已送检", "检测完成"]
    ACTION_RULES = {"登记样品": "已取样", "送检登记": "已送检", "确认结果": "检测完成"}
    NEGATIVE_ACTIONS = []

    def _post_create(
        self, entry: dict[str, Any], values: dict[str, Any]
    ) -> None:
        entry.setdefault("确认回执编号", "")

    def _check_cross_constraint(
        self, entry: dict[str, Any], action: str, target: str
    ) -> str | None:
        """送检前必须确保对应钻孔已钻进（不再是待开孔状态）；
           确认结果前必须存在该土样的正式确认回执。"""
        if action == "送检登记":
            bh_id = entry.get("取样钻孔", "")
            bh_rows = store.rows("borehole_record")
            bh = next((r for r in bh_rows if r.get("钻孔编号") == bh_id), None)
            if not bh:
                return f"cross_constraint_soil_sample_{bh_id}_borehole_not_found"
            if bh.get("status") == "待开孔":
                return f"cross_constraint_soil_sample_{bh_id}_borehole_not_started"
        if action == "确认结果":
            sample_id = entry.get("样品编号", "")
            lab_rows = store.rows("lab_test")
            if not any(r.get("样品编号") == sample_id for r in lab_rows):
                return f"cross_constraint_soil_sample_{sample_id}_no_lab_test"
            receipt = next(
                (
                    r for r in store.rows("sample_confirmation")
                    if r.get("样品编号") == sample_id and r.get("status") == "已确认"
                ),
                None,
            )
            if receipt is None:
                return (
                    f"cross_constraint_soil_sample_{sample_id}_no_confirmed_receipt"
                )
        return None

    def _propagate_status_change(
        self, entry: dict[str, Any], action: str, target: str
    ) -> None:
        """送检登记时，将关联的全部实验室试验推进为"待试验"。"""
        if action == "送检登记":
            sample_id = entry.get("样品编号", "")
            with store.edit("lab_test"):
                lab_rows = store.rows("lab_test")
                for lab in lab_rows:
                    if (
                        lab.get("样品编号") == sample_id
                        and lab.get("status") not in ("已报告", "试验中", "已复核")
                    ):
                        lab["status"] = "待试验"
                        lab["pending"] = True
                        lab["abnormal"] = False

    def get_samples_by_borehole(self, borehole_id: str) -> list[dict[str, Any]]:
        """按钻孔获取土样清单（供试验选择引用）。"""
        rows = store.rows(self.MODULE)
        return [
            r for r in rows
            if r.get("取样钻孔") == borehole_id and r.get("status") != "待取样"
        ]
