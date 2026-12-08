# 署范 · 行政公告实体联章防漏

南埠街道档案实训室由 1 名复核员、3 名收发员和 2 名观察员组成。实训人员以前在 `道路通行演练稿.docx` 内填责任科室，在纸面盖章登记簿上写模具号，再由复核员抄成收讫单。相似议题经常缺少联合章，改稿后旧章可能错贴新版，实物模具移交后缺少核对。署范接收演练文稿摘要、业务标签、历次核准流程和实物章印回执，输出可以逐章追溯的演练封套。不存在向真实公众发布的渠道。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18606/health
```

网关 18606、FastAPI 19606、PostgreSQL 18106。API 描述见 `/openapi.json`。五服务围绕 Nginx、FastAPI、后台推断、PostgreSQL 和 Redis 心跳。通过 `/auth/login` 获取 JWT，在后续请求使用 Bearer。域模块在 `backend/domain/`，约束在 `backend/migrations/`。本地运行可安装 `backend/requirements.txt`，设置 `PROJECT_ID`、`DATABASE_URL`、`REDIS_URL` 和 `JWT_SECRET`，分别运行 `uvicorn main:app` 及 `python -m core.queue_worker`。播种以自然键记录 8 份历史章链和 5 枚章模。MIT License。

| 角色 | 演示用户名与密码 | 工作入口 |
|---|---|---|
| 收发员 | `operator / operator-wangxu-demo` | 建卷、编排稿次、触发联章建议，核收本人保管的登记章、运行章 |
| 复核员 | `admin / admin-wangxu-demo` | 维护历史、登记章模，核收本人保管的无障碍章、档案章、经费章，核发演练封套 |
| 观察员 | `viewer / viewer-wangxu-demo` | 查阅稿次、回执、模型近邻及已封封套 |

## 示例流程

1. 09:00 为南埠集市临时通道公告创建 `SW-NOTICE-07`。
2. 09:10 提交第一稿，标记场地和行人，显式指定档案章。
3. 09:15 请求链路推断，查看历史样本和来自书面规则的章。对第一稿实收 `DIE-SW-R`。
4. 10:00 按修正路线追加第二稿，使用第一稿作预期版本。并发编辑持有旧版本号时退回载入当前稿。
5. 10:15 生成第二稿章链，尝试用第一稿回执封套遭拒。
6. 10:30 两个保管人分别录当前版的实物章模和回执。非指定保管人的回执退回。
7. 11:00 主管对最新版所有必收章确认后登记封套 `SW-ENVELOPE-07`。
8. 11:30 观察员查阅胶封清单，并按稿次逐章比对。

稀疏标签用 MultiLabelBinarizer 编码，按 Jaccard 相似度排序，取最多五份正相似历史链路，并以相似度作为各责任章共现权重。登记章和每稿的显式章永远必收，模型补充支持度不低于 0.55 的责任章。少于两个正相似样本不生成建议。快照摘要和近邻留存。标签枚举和章枚举定义在 `terms.py` 及迁移中的数组载体。业务状态以当前稿次、章印和封套是否存在推导。

## 印章交接与保管履历

无障碍章保管人临时离岗时，公告已盖的章照算、不得重盖，剩余必收章只能由接手人凭本人保管身份从盖章登记入口 `POST /notices/{code}/editions/{edition}/impressions` 补盖；服务端逐枚核对 `stamp_dies.custodian` 与盖章人，非现任保管人一律 403。交接由复核员通过交接台账入口登记（`admin`），支持两种情形，均写入可查保管履历：

- **转交（同一在册章模换保管人）**：`POST /dies/{serial}/handover`，体如 `{"handover_ref":"HO-...","custodian":"li-a","mode":"transfer"}`。原在任履历闭合，`stamp_dies.custodian` 切换为接手人，并新增一条 `handover` 任期。
- **换号（启用柜内备用同科章模）**：同一入口传 `"mode":"replace"` 与 `"new_serial":"DIE-SW-A2"`。事务内先将原同科章模置 `retired_at`（部分唯一索引保证每科至多一枚在册有效章模），再把备用章模登记到接手人名下，并新增 `replacement` 任期；交接台账同时记录 `from_serial → to_serial` 与双方保管人。

`handover_ref` 是交接的自然幂等键（迁移 `050_stamp_custody_handover.sql` 的 `stamp_custody_handovers` 唯一约束）。同一份交接（相同引用与参数）重试返回首次结果且 `replayed=true`（HTTP 200），**不会新增第二枚在册章模、台账行或任期行**；同一引用携带不同参数返回 409。每枚章模的回读 `GET /dies/{serial}` 在原章模字段外返回 `custodians`（历任保管人用户名序列）与 `custody_history`（每任保管人、任期类型、交接引用、经办人、起止时间）；`GET /dies` 列出柜内全部章模及其履历。交接后离岗账号可由管理员停用（`users.active=false`），其既有 JWT 与重新登录立即失效（401）；仅保管权变更时，旧保管人再盖仍由章印校验拒绝（403）。

封套 `POST /notices/{code}/rehearsal` 的 `stamp_manifest` 逐章保存 `chapter、serial（章模号）、slip_ref、impressed_by（盖章人）`，`GET /notices/{code}/rehearsal` 与观察员只读清单均可据此逐章比对；任一必收章缺凭条或计划非最新时核发返回 409。

交接能力的领域规则与 HTTP 前置约束由 `backend/tests/test_custody_handover.py` 覆盖（基于真实 PostgreSQL，连接取 `DATABASE_URL`，默认 `postgresql://wangxu@/wangxu_test?host=/tmp&port=18106`）：

```bash
cd backend
DATABASE_URL='postgresql://wangxu@/wangxu_test?host=/tmp&port=18106' \
  PROJECT_ID=wangxu-test JWT_SECRET=local-demo-change-this-jwt-key-at-deployment \
  REDIS_URL=redis://127.0.0.1:6379/0 python -m pytest tests/ -q
```

## 目录结构

```text
├── backend/                 FastAPI 应用、业务处理和后台任务
│   ├── main.py              应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile           构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt     Python 依赖清单
│   ├── core/                运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py        读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py   登录和身份查询接口
│   │   ├── jobs.py          后台任务入队与状态查询
│   │   └── queue_worker.py  从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/              演练公告版本、联章建议、实物交接和回执
│   │   ├── routes.py        业务 API 的路由入口
│   │   ├── editions.py      管理演练文稿及修订版
│   │   ├── chain_model.py   根据历史公告标签建议需要联签的科室印章
│   │   ├── impressions.py   登记实物章印及保管证据
│   │   ├── custody.py       保管交接台账、转交/换号幂等与历任保管人履历
│   │   ├── dispatch.py      生成可逐章追溯的演练封套及回执
│   │   ├── tasks.py         为 worker 注册本项目的异步任务
│   │   └── seed.py          准备业务演示数据
│   ├── migrations/          按编号执行的 PostgreSQL 迁移，覆盖公告版本、用章历史、印章交接、交接履历和模拟发件
│   │   ├── 001_core.sql     创建账号、审计事件和任务队列表
│   │   └── 050_stamp_custody_handover.sql  交接台账与章模历任保管人任期
│   ├── tests/              交接、幂等、越权与封套清单的 PostgreSQL 集成测试
│   └── scripts/             演示环境初始化命令
│       └── seed_demo.py     初始化演示账号并导入业务样例
├── gateway/                 Nginx 网关配置
│   └── default.conf         转发 HTTP 请求到 API，并限制登录频率
├── .env.example             本地启动所需的环境变量示例
└── docker-compose.yml       编排网关、API、worker、PostgreSQL 与 Redis
```
