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
│   │   ├── dispatch.py      生成可逐章追溯的演练封套及回执
│   │   ├── tasks.py         为 worker 注册本项目的异步任务
│   │   └── seed.py          准备业务演示数据
│   ├── migrations/          按编号执行的 PostgreSQL 迁移，覆盖公告版本、用章历史、印章交接和模拟发件
│   │   └── 001_core.sql     创建账号、审计事件和任务队列表
│   └── scripts/             演示环境初始化命令
│       └── seed_demo.py     初始化演示账号并导入业务样例
├── gateway/                 Nginx 网关配置
│   └── default.conf         转发 HTTP 请求到 API，并限制登录频率
├── .env.example             本地启动所需的环境变量示例
└── docker-compose.yml       编排网关、API、worker、PostgreSQL 与 Redis
```
