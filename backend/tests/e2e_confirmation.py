"""HTTP 端到端剧本：确认回执 × 报告重做/复核（仅用标准库 urllib）。

用法：python -I e2e_confirmation.py <base_url> <branch>
  branch=formal  原确认沿 0.38 落正式回执
  branch=suspend 原确认退回直剪、暂挂，复核 0.46 后沿原记录完成
"""
import json
import sys
import urllib.request

BASE = sys.argv[1].rstrip("/")
BRANCH = sys.argv[2]
PASS = 0
FAIL = 0


def call(method, path, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode())


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def find(module, field, value):
    page = call("GET", f"/api/{module}?size=200")
    return next(r for r in page["items"] if r.get(field) == value)


def act(module, row_id, action, **extra):
    return call("POST", f"/api/{module}/{row_id}/actions",
                {"action": action, **extra})


def create(module, values):
    return call("POST", f"/api/{module}", {"values": values})


print(f"=== 分支 {BRANCH} ===")

# 0. 列表溯源字段
lab_page = call("GET", "/api/lab_test?size=200")
dj01 = next(r for r in lab_page["items"] if r["试验编号"] == "S17-DJ-01")
for f in ("报告版本", "原报告编号", "重做批次", "报告发放状态", "复核结论"):
    check(f"室内试验列表含溯源字段 {f}", f in dj01)

# 1. 实验室受理直剪重做：原报告暂缓发放
r = act("lab_test", dj01["id"], "申请重做")
check("受理重做成功", r["ok"], r["message"])
check("原报告暂缓发放", r["entry"]["报告发放状态"] == "暂缓发放", r["message"])

# 2. 新确认尝试借报告：直剪暂缓、压缩凭据已归原确认
n1 = create("sample_confirmation", {"回执编号": "CFM-S17-N1", "样品编号": "S17"})
r = act("sample_confirmation", n1["entry"]["id"], "接件登记", reports=["S17-DJ-01"])
check("新确认不能借暂缓发放的直剪报告", (not r["ok"]) and "issue_held" in r["message"], r["message"])
r = act("sample_confirmation", n1["entry"]["id"], "接件登记", reports=["S17-YS-01"])
check("新确认不能借原确认持有的压缩凭据", (not r["ok"]) and "held_by_CFM-S17-01" in r["message"], r["message"])

# 3. 重做登记 → 录入 0.46 → 提交（待复核，不能参与确认）
r = act("lab_test", dj01["id"], "重做登记")
check("重做登记成功", r["ok"], r["message"])
redo_code = r["entry"]["试验编号"]
check("重做记录关联原报告", r["entry"]["原报告编号"] == "S17-DJ-01", redo_code)
redo = find("lab_test", "试验编号", redo_code)
r = act("lab_test", redo["id"], "录入结果",
        values={"试验结果": "0.46", "试验日期": "2026-11-25", "试验人": "试验员甲"})
check("录入重做结果 0.46", r["ok"] and r["entry"]["试验结果"] == "0.46", r["message"])
r = act("lab_test", redo["id"], "提交报告")
check("重做提交后进入待复核", r["ok"] and r["entry"]["status"] == "待复核", r["message"])
r = act("sample_confirmation", n1["entry"]["id"], "接件登记", reports=[redo_code])
check("待复核结果不能参与确认", (not r["ok"]) and "review_pending" in r["message"], r["message"])

# 4. 原确认 CFM-S17-01
original = find("sample_confirmation", "回执编号", "CFM-S17-01")
check("原确认仍持有 0.38 凭据", original["直剪依据"] == "S17-DJ-01")
check("原确认仍持有压缩凭据", original["压缩依据"] == "S17-YS-01")

if BRANCH == "formal":
    r = act("sample_confirmation", original["id"], "提交确认")
    check("原确认沿 0.38 落正式回执", r["ok"] and r["entry"]["status"] == "已确认", r["message"])
    snap = {x["试验项目"]: x for x in r["entry"]["确认快照"]}
    check("回执快照直剪=0.38", snap["直剪"]["试验结果"] == "0.38")
    check("回执快照压缩保持原样", snap["压缩"]["报告编号"] == "S17-YS-01")
    soil = find("soil_sample", "样品编号", "S17")
    check("土样联动为检测完成", soil["status"] == "检测完成", soil["status"])
else:
    r = act("sample_confirmation", original["id"], "退回报告", reports=["S17-DJ-01"])
    check("退回直剪、保留压缩", r["ok"] and r["entry"]["压缩依据"] == "S17-YS-01"
          and r["entry"]["直剪依据"] == "", r["message"])
    r = act("sample_confirmation", original["id"], "提交确认")
    check("缺直剪只能暂挂", r["ok"] and r["entry"]["status"] == "项目暂挂", r["message"])
    check("回执指向待补直剪", "直剪" in r["entry"]["待补项目"], r["message"])
    check("暂挂后压缩无须重交", r["entry"]["压缩依据"] == "S17-YS-01")

# 5. 室内复核 0.46
redo = find("lab_test", "试验编号", redo_code)
r = act("lab_test", redo["id"], "复核通过")
check("复核通过并发放新报告", r["ok"] and r["entry"]["status"] == "已复核", r["message"])
check("复核结论已记录", "复核通过" in r["entry"]["复核结论"])
dj01_now = find("lab_test", "试验编号", "S17-DJ-01")
check("原 0.38 报告停止发放", dj01_now["报告发放状态"] == "暂缓发放")

# 6. 复核后的走向
if BRANCH == "suspend":
    r = act("sample_confirmation", original["id"], "接件登记", reports=[redo_code])
    check("暂挂原确认可接已复核 0.46", r["ok"], r["message"])
    r = act("sample_confirmation", original["id"], "提交确认")
    check("沿原记录完成确认", r["ok"] and r["entry"]["status"] == "已确认", r["message"])
    snap = {x["试验项目"]: x for x in r["entry"]["确认快照"]}
    check("回执记录直剪=0.46", snap["直剪"]["试验结果"] == "0.46"
          and snap["直剪"]["报告编号"] == redo_code)
    check("压缩报告保持原样", snap["压缩"]["报告编号"] == "S17-YS-01"
          and snap["压缩"]["试验结果"] == "压缩系数0.28")
    confirm_id = original["id"]
else:
    # 新确认可使用已复核 0.46，但不能借 0.38 与原压缩凭据
    n3 = create("sample_confirmation", {"回执编号": "CFM-S17-N3", "样品编号": "S17"})
    r = act("sample_confirmation", n3["entry"]["id"], "接件登记", reports=[redo_code])
    check("新确认可使用已复核 0.46", r["ok"], r["message"])
    r = act("sample_confirmation", n3["entry"]["id"], "接件登记", reports=["S17-DJ-01"])
    check("新确认不能借原 0.38 凭据", not r["ok"] and
          ("issue_held" in r["message"] or "held_by_" in r["message"]), r["message"])
    r = act("sample_confirmation", n3["entry"]["id"], "接件登记", reports=["S17-YS-01"])
    check("新确认不能借原压缩凭据", not r["ok"] and "held_by_CFM-S17-01" in r["message"], r["message"])
    confirm_id = original["id"]

# 7. 已发出回执仍能打开当次两份报告（含现行重做链）
detail = call("GET", f"/api/confirmation/{confirm_id}/reports")
check("回执溯源返回两份快照", len(detail["consumed_snapshot"]) == 2)
check("溯源含现行报告链", "S17-DJ-01" in detail["current_report_chains"])
chain_codes = [x["试验编号"] for x in detail["current_report_chains"]["S17-DJ-01"]]
check("报告链含原报告与重做记录", set(chain_codes) == {"S17-DJ-01", redo_code}, str(chain_codes))

# 8. 确认工作台
board = call("GET", "/api/confirmation/overview/S17")
check("工作台列出重做链", "S17-DJ-01" in board["report_chains"])
check("工作台列出现有回执", any(x["回执编号"] == "CFM-S17-01" for x in board["receipts"]))

# 9. S19 无重做标准流程（先用没有重做的试验完成正常确认）
s19 = create("sample_confirmation", {"回执编号": "CFM-S19-01", "样品编号": "S19"})
r = act("sample_confirmation", s19["entry"]["id"], "接件登记",
        reports=["S19-DJ-01", "S19-YS-01"])
check("S19 两份报告一次接件", r["ok"] and len(r["entry"]["已消费报告"]) == 2, r["message"])
r = act("sample_confirmation", s19["entry"]["id"], "提交确认")
check("S19 正常确认完成", r["ok"] and r["entry"]["status"] == "已确认", r["message"])
soil19 = find("soil_sample", "样品编号", "S19")
check("S19 土样检测完成", soil19["status"] == "检测完成")
r = act("soil_sample", soil19["id"], "确认结果")
check("土样采集确认结果动作放行", r["ok"], r["message"])

# 10. 缺项不能凑成已完成（另一笔只接压缩）
s19b = create("sample_confirmation", {"回执编号": "CFM-S19-02", "样品编号": "S19"})
r = act("sample_confirmation", s19b["entry"]["id"], "接件登记", reports=["S19-YS-01"])
# 压缩已被 CFM-S19-01 独占 → 应拒绝；改用 S17 新样品验证缺项暂挂语义
check("报告凭据独占生效", not r["ok"] and "held_by_CFM-S19-01" in r["message"], r["message"])

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
