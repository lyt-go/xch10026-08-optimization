# 岩土工程勘察数据管理系统

岩土工程师、钻探技师和试验员共同管理勘察钻孔数据，记录岩土样品试验结果，核验地层分层后按勘察规范编制报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 项目登记 | `project_register` | 勘察项目 | 项目编号、项目名称、工程地点 |
| 钻孔记录 | `borehole_record` | 钻孔档案 | 钻孔编号、所属项目、钻孔深度 |
| 地层划分 | `stratum_layer` | 地层记录 | 所属钻孔、层序编号、层底深度 |
| 土样采集 | `soil_sample` | 土样档案 | 样品编号、取样钻孔、取样深度、确认回执编号 |
| 土样确认 | `sample_confirmation` | 确认回执 | 回执编号、样品编号、直剪依据、压缩依据、待补项目 |
| 室内试验 | `lab_test` | 试验记录 | 试验编号、样品编号、试验项目、报告版本、原报告编号、报告发放状态、复核结论 |
| 原位测试 | `in_situ_test` | 测试记录 | 测试编号、测试钻孔、测试类型 |
| 岩样鉴定 | `rock_sample` | 岩样档案 | 岩样编号、取样钻孔、岩石名称 |
| 水文观测 | `groundwater_obs` | 水文记录 | 钻孔编号、初见水位、稳定水位 |
| 钻探日志 | `drilling_log` | 钻探记录 | 钻孔编号、钻进回次、进尺深度 |
| 测绘布点 | `survey_point` | 测点档案 | 测点编号、所属项目、坐标X |
| 剖面图编绘 | `profile_section` | 剖面资料 | 剖面编号、所属项目、剖面起点 |
| 承载力分析 | `bearing_capacity` | 分析结果 | 分析对象、持力层深度、承载力特征值 |
| 物探测试 | `seismic_survey` | 物探数据 | 测线编号、测试方法、测线长度 |
| 参数统计 | `parameter_stat` | 统计成果 | 统计范围、参数名称、样本数量 |
| 勘察报告 | `survey_report` | 报告编制 | 报告编号、所属项目、报告章节 |
| 质量审查 | `quality_check` | 审查记录 | 审查对象、审查类型、审查标准 |
| 仪器标定 | `equipment_calib` | 标定记录 | 仪器名称、仪器编号、标定日期 |
| 数据归档 | `data_archive` | 归档档案 | 归档对象、归档类型、数据量 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 报告重做与确认回执溯源（土样 S17 场景）

- **室内试验**：报告链路为 `已报告 →（申请重做）重做中 →（重做登记/录入结果/提交报告）待复核 →（复核通过）已复核`。
  重做记录带 `报告版本/原报告编号/重做批次`，列表直接关联原报告、重做记录与复核结果；
  受理重做后原报告标记`暂缓发放`，复核通过的新报告才重新发放，未复核的重做结果不能参与确认。
- **土样确认**：样品员在确认回执上逐份`接件登记`领取报告签署凭据，每个试验项目只能持有一份合格报告，
  且凭据独占——其他回执不能借用；重做不撤销已交付凭据。
  两项齐全`提交确认`落正式回执并冻结报告快照；缺项则`项目暂挂`，`待补项目`指向正在重做的试验，
  已接件的另一项（如压缩）保留、无须重新提交。
- **溯源接口**：`GET /api/confirmation/overview/{样品编号}`（合格报告/重做链/全部回执）、
  `GET /api/confirmation/{回执id}/reports`（当次消费的两份报告快照 + 现行报告链）。
- 种子数据含 S17（直剪 0.38 + 压缩，原确认已接件未完成）与 S19（标准确认）两条业务链。
- 后端测试：`cd backend && .venv/bin/python -m unittest discover -s tests`；
  HTTP 剧本：启动服务后 `python -I tests/e2e_confirmation.py http://127.0.0.1:8000 formal|suspend`。
