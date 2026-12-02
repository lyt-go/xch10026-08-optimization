"""确认回执 × 报告重做/复核 全场景集成测试（标准库 unittest，无需第三方依赖）。

覆盖用户叙述的完整业务剧本：
  A. 正常确认（无重做的 S19）；
  B. 仅收到压缩报告不能凑成已完成，缺项暂挂并指向待补直剪；
  C. 新确认不能借用从未领取的暂缓发放报告、不能借用待复核重做结果；
  D. 重做不撤销原确认凭据：原确认可沿 0.38 落正式回执，事后仍可打开两份报告；
  E. 只暂挂直剪、保留压缩：复核 0.46 通过后沿原记录完成，压缩保持原样；
  F. 新确认在复核完成后可使用 0.46，但仍不能借用原确认持有的压缩凭据；
  G. 室内试验列表关联原报告、重做记录与复核结果；
  H. 同一项目一份回执只能持有一份合格报告。
"""
from __future__ import annotations

import os
import tempfile
import unittest

_tmp = tempfile.mkdtemp(prefix="wb_test_")
os.environ.setdefault("WORKBENCH_DB", os.path.join(_tmp, "workbench.sqlite3"))

from app.store import store  # noqa: E402
from app.services import service_for  # noqa: E402
from app.services.lab_test import HOLD_ISSUE, ISSUE_OPEN  # noqa: E402


class ConfirmationTestBase(unittest.TestCase):
    def setUp(self) -> None:
        store.reset_to_seed()
        self.lab = service_for("lab_test")
        self.soil = service_for("soil_sample")
        self.confirm = service_for("sample_confirmation")

    # -- 快捷封装 -------------------------------------------------------
    def find(self, module: str, code_field: str, code: str) -> dict:
        row = next(
            r for r in store.rows(module) if r.get(code_field) == code
        )
        return row

    def act(self, module: str, entry_id: int, action: str, **payload):
        service = service_for(module)
        entry, message = service.run_action(entry_id, action, payload or None)
        return entry, message

    def open_receipt(self, code: str) -> dict:
        return self.find("sample_confirmation", "回执编号", code)

    def open_report(self, code: str) -> dict:
        return self.find("lab_test", "试验编号", code)

    def create_receipt(self, code: str, sample: str = "S17") -> dict:
        entry, errors = self.confirm.create_entry(
            {"回执编号": code, "样品编号": sample, "备注说明": "测试确认"}
        )
        self.assertIsNotNone(entry, errors)
        return entry

    def redo_shear_046(self) -> str:
        """受理 S17 直剪重做并录入 0.46（待复核），返回重做记录编号。"""
        origin = self.open_report("S17-DJ-01")
        entry, _ = self.act("lab_test", origin["id"], "申请重做")
        self.assertIsNotNone(entry)
        entry, msg = self.act("lab_test", origin["id"], "重做登记")
        self.assertIsNotNone(entry, msg)
        redo_code = entry["试验编号"]
        with store.edit("lab_test"):
            redo = self.open_report(redo_code)
            redo["试验结果"] = "0.46"
            redo["试验日期"] = "2026-11-25"
        entry, msg = self.act("lab_test", redo["id"], "提交报告")
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "待复核")
        return redo_code


class TestNormalConfirmation(ConfirmationTestBase):
    """A：没有重做的试验走正常确认，土样推进为检测完成。"""

    def test_full_normal_flow_s19(self):
        receipt = self.create_receipt("CFM-S19-01", sample="S19")
        entry, msg = self.act(
            "sample_confirmation", receipt["id"], "接件登记",
            reports=["S19-DJ-01", "S19-YS-01"],
        )
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["直剪依据"], "S19-DJ-01")
        self.assertEqual(entry["压缩依据"], "S19-YS-01")

        entry, msg = self.act("sample_confirmation", receipt["id"], "提交确认")
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "已确认")
        self.assertEqual(len(entry["确认快照"]), 2)

        soil = self.find("soil_sample", "样品编号", "S19")
        self.assertEqual(soil["status"], "检测完成")
        self.assertEqual(soil["确认回执编号"], "CFM-S19-01")

        # 土样采集的「确认结果」动作此时可通过跨模块约束
        entry, msg = self.act("soil_sample", soil["id"], "确认结果")
        self.assertIsNotNone(entry, msg)

    def test_shear_only_receipt_must_suspend(self):
        """B：只收到直剪报告时不能确认，待补项目指向压缩。"""
        receipt = self.create_receipt("CFM-S19-02", sample="S19")
        entry, _ = self.act(
            "sample_confirmation", receipt["id"], "接件登记",
            reports=["S19-DJ-01"],
        )
        entry, msg = self.act("sample_confirmation", receipt["id"], "提交确认")
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "项目暂挂")
        self.assertIn("压缩", entry["待补项目"])
        # 暂挂不算检测完成
        soil = self.find("soil_sample", "样品编号", "S19")
        self.assertNotEqual(soil["status"], "检测完成")

    def test_one_report_per_project(self):
        """H：同一项目重复接件第二份报告被拒。"""
        receipt = self.create_receipt("CFM-S19-03", sample="S19")
        self.act(
            "sample_confirmation", receipt["id"], "接件登记",
            reports=["S19-DJ-01"],
        )
        # 人为再放一份直剪报告，验证项目级唯一性
        with store.edit("lab_test"):
            rows = store.rows("lab_test")
            rows.append({
                "id": 99, "status": "已报告", "pending": False, "abnormal": False,
                "试验编号": "S19-DJ-02", "样品编号": "S19", "试验项目": "直剪",
                "试验方法": "快剪", "试验结果": "0.55", "试验人": "试验员甲",
                "试验日期": "2026-11-23", "备注说明": "第二份直剪",
                "报告版本": 1, "原报告编号": "S19-DJ-02", "重做批次": 0,
                "报告发放状态": ISSUE_OPEN, "复核结论": "", "复核人": "", "复核日期": "",
            })
        entry, msg = self.act(
            "sample_confirmation", receipt["id"], "接件登记",
            reports=["S19-DJ-02"],
        )
        self.assertIsNone(entry)
        self.assertIn("duplicate_report", msg)


class TestRedoConflict(ConfirmationTestBase):
    """重做与确认冲突时的凭据追踪。"""

    def test_redo_holds_issue_but_keeps_original_credential(self):
        """D：受理重做 → 原报告暂缓发放，原确认凭据不撤销，可沿 0.38 完成。"""
        origin = self.open_report("S17-DJ-01")
        entry, _ = self.act("lab_test", origin["id"], "申请重做")
        self.assertEqual(entry["报告发放状态"], HOLD_ISSUE)

        # C：从未领取 S17 材料的新确认无法借这份暂缓发放的报告
        new_receipt = self.create_receipt("CFM-S17-N1")
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=["S17-DJ-01"],
        )
        self.assertIsNone(entry)
        self.assertIn("issue_held", msg)

        # C：同批压缩报告也不能被新确认拿来凑（它已交给原确认 → 独占冲突）
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=["S17-YS-01"],
        )
        self.assertIsNone(entry)
        self.assertIn("held_by_CFM-S17-01", msg)

        # D：原确认凭据仍在，可沿原号继续并落正式回执（0.38）
        original = self.open_receipt("CFM-S17-01")
        self.assertEqual(original["直剪依据"], "S17-DJ-01")
        entry, msg = self.act(
            "sample_confirmation", original["id"], "提交确认"
        )
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "已确认")
        snap = {item["试验项目"]: item for item in entry["确认快照"]}
        self.assertEqual(snap["直剪"]["报告编号"], "S17-DJ-01")
        self.assertEqual(snap["直剪"]["试验结果"], "0.38")
        self.assertEqual(snap["压缩"]["报告编号"], "S17-YS-01")

        # 事后报告进入重做流程，回执仍能打开当次使用的两份报告
        detail = self.confirm.confirmation_overview("S17")
        receipt_rows = {r["回执编号"]: r for r in detail["receipts"]}
        self.assertIn("CFM-S17-01", receipt_rows)
        chain = self.lab.get_report_chain("S17-DJ-01")
        self.assertEqual(chain[0]["试验编号"], "S17-DJ-01")

    def test_pending_review_result_cannot_join_confirmation(self):
        """0.46 已录入但未复核：不能代替 0.38 参与任何确认。"""
        redo_code = self.redo_shear_046()

        # 待复核报告不进入合格报告池
        eligible = {r["试验编号"] for r in self.lab.eligible_reports("S17")}
        self.assertNotIn(redo_code, eligible)

        new_receipt = self.create_receipt("CFM-S17-N2")
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNone(entry)
        self.assertIn("review_pending", msg)

        # 原确认也不能用待复核结果替换已领取的 0.38
        original = self.open_receipt("CFM-S17-01")
        entry, msg = self.act(
            "sample_confirmation", original["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNone(entry)
        self.assertIn("review_pending", msg)

    def test_suspend_shear_keep_compression_then_complete_with_046(self):
        """E：保留压缩、只暂挂直剪；复核 0.46 后沿原记录完成，压缩不变。"""
        redo_code = self.redo_shear_046()
        original = self.open_receipt("CFM-S17-01")

        # 退回直剪凭据，压缩保留（压缩组无须重新提交）
        entry, msg = self.act(
            "sample_confirmation", original["id"], "退回报告",
            reports=["S17-DJ-01"],
        )
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["压缩依据"], "S17-YS-01")
        self.assertEqual(entry["直剪依据"], "")

        # 按原请求提交：缺直剪 → 暂挂，回执指向正在重做的项目
        entry, msg = self.act(
            "sample_confirmation", original["id"], "提交确认"
        )
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "项目暂挂")
        self.assertIn("直剪", entry["待补项目"])
        self.assertEqual(entry["压缩依据"], "S17-YS-01")

        # 复核通过前领取仍被拒
        entry, msg = self.act(
            "sample_confirmation", original["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNone(entry)

        # 室内试验详情复核 0.46
        redo = self.open_report(redo_code)
        entry, msg = self.act("lab_test", redo["id"], "复核通过")
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "已复核")
        self.assertEqual(entry["报告发放状态"], ISSUE_OPEN)
        # 原 0.38 报告同步停止发放
        self.assertEqual(self.open_report("S17-DJ-01")["报告发放状态"], HOLD_ISSUE)

        # 从土样详情重新打开原确认，沿原记录完成，记录 0.46
        entry, msg = self.act(
            "sample_confirmation", original["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNotNone(entry, msg)
        entry, msg = self.act(
            "sample_confirmation", original["id"], "提交确认"
        )
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "已确认")
        snap = {item["试验项目"]: item for item in entry["确认快照"]}
        self.assertEqual(snap["直剪"]["报告编号"], redo_code)
        self.assertEqual(snap["直剪"]["试验结果"], "0.46")
        # 压缩报告保持原样
        self.assertEqual(snap["压缩"]["报告编号"], "S17-YS-01")
        self.assertEqual(snap["压缩"]["试验结果"], "压缩系数0.28")

    def test_new_confirmation_uses_reviewed_report_after_review(self):
        """F：复核完成后新确认可使用 0.46；原确认凭据仍不可借用。"""
        redo_code = self.redo_shear_046()
        # 原确认先落正式回执，持有 0.38 + 压缩
        original = self.open_receipt("CFM-S17-01")
        entry, _ = self.act(
            "sample_confirmation", original["id"], "提交确认"
        )
        self.assertEqual(entry["status"], "已确认")

        redo = self.open_report(redo_code)
        self.act("lab_test", redo["id"], "复核通过")

        new_receipt = self.create_receipt("CFM-S17-N3")
        # 新确认可以接已复核的 0.46
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNotNone(entry, msg)
        # 但不能借原来交付的 0.38 检测凭据：复核通过后 0.38 已停止发放，
        # 且其签署凭据仍归原确认所有
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=["S17-DJ-01"],
        )
        self.assertIsNone(entry)
        self.assertTrue("issue_held" in msg or "held_by_" in msg, msg)
        # 压缩凭据属于原确认，同样不能借
        entry, msg = self.act(
            "sample_confirmation", new_receipt["id"], "接件登记",
            reports=["S17-YS-01"],
        )
        self.assertIsNone(entry)
        self.assertIn("held_by_CFM-S17-01", msg)

    def test_lab_list_links_origin_redo_and_review(self):
        """G：室内试验列表关联原报告、重做记录和复核结果。"""
        redo_code = self.redo_shear_046()
        redo = self.open_report(redo_code)
        self.act("lab_test", redo["id"], "复核通过")

        chain = self.lab.get_report_chain("S17-DJ-01")
        codes = {r["试验编号"]: r for r in chain}
        self.assertIn("S17-DJ-01", codes)
        self.assertIn(redo_code, codes)
        self.assertEqual(codes[redo_code]["原报告编号"], "S17-DJ-01")
        self.assertEqual(codes[redo_code]["重做批次"], 1)
        self.assertIn("复核通过", codes[redo_code]["复核结论"])
        # 列表字段包含溯源列
        for field in ("报告版本", "原报告编号", "重做批次", "报告发放状态", "复核结论"):
            self.assertIn(field, self.lab.LIST_FIELDS)

    def test_review_reject_returns_to_redo(self):
        """复核不通过：重做记录回到重做中，仍不能参与确认。"""
        redo_code = self.redo_shear_046()
        redo = self.open_report(redo_code)
        entry, msg = self.act("lab_test", redo["id"], "复核不通过")
        self.assertIsNotNone(entry, msg)
        self.assertEqual(entry["status"], "重做中")
        self.assertIn("复核不通过", entry["复核结论"])

        receipt = self.create_receipt("CFM-S17-N4")
        entry, msg = self.act(
            "sample_confirmation", receipt["id"], "接件登记",
            reports=[redo_code],
        )
        self.assertIsNone(entry)
        # 复核不通过后重做记录回到重做中并暂缓发放，不能参与确认
        self.assertIn("issue_held", msg)

    def test_confirmation_overview_and_receipt_reports_endpoint_data(self):
        """确认工作台与回执报告数据结构完整。"""
        overview = self.confirm.confirmation_overview("S17")
        self.assertEqual(overview["sample_id"], "S17")
        self.assertTrue(
            {r["报告编号"] for r in overview["eligible_reports"]}
            >= {"S17-DJ-01", "S17-YS-01"}
        )
        self.assertIn("S17-DJ-01", overview["report_chains"])
        receipt_codes = {r["回执编号"] for r in overview["receipts"]}
        self.assertIn("CFM-S17-01", receipt_codes)

        original = self.open_receipt("CFM-S17-01")
        self.act("sample_confirmation", original["id"], "提交确认")
        # 模拟 GET /confirmation/{id}/reports 的服务侧数据组装
        detail = self.confirm.confirmation_overview("S17")
        confirmed = next(
            r for r in detail["receipts"] if r["回执编号"] == "CFM-S17-01"
        )
        self.assertEqual(len(confirmed["确认快照"]), 2)
        chain = self.lab.get_report_chain("S17-YS-01")
        self.assertTrue(chain)


if __name__ == "__main__":
    unittest.main(verbosity=2)
