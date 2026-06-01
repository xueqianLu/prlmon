# PearlHash Monitor

一个用于监控 [pearlhash.xyz](https://pearlhash.xyz) 矿池的容器化全栈监控系统，支持多账户实时数据采集与可视化仪表盘。

---

## 功能概览

| 功能模块 | 说明 |
|---|---|
| 🌐 矿池全局统计 | 实时 Hashrate（EH/s）、账户数、Worker 数 |
| 📈 历史趋势图表 | Pool Hashrate 折线图、账户/Worker 双轴图 |
| ⛏️ 多矿工对比 | 各账户当前算力、GPU 数、待结算奖励 |
| 💰 收益统计 | 今日收入、累计收益、累计提现（独立计算，互不抵消）|
| 📊 Epoch 收益图 | 每个 Epoch 各账户收益柱状图 |
| 🖥️ Worker 详情 | 每台矿机名称、IP、版本、算力、GPU 数 |
| 💸 提现记录 | Auto Payment 出账历史表格 |

---

## 技术栈

- **后端**：Python 3.11 + FastAPI + APScheduler
- **数据库**：SQLite（WAL 模式，支持并发读写）
- **前端**：Bootstrap 5（深色主题）+ Plotly.js（交互图表）
- **部署**：Docker + docker-compose

---

## 目录结构

```
pearlhash-monitor/
├── docker-compose.yml       # 容器编排
├── Dockerfile               # 镜像构建
├── requirements.txt         # Python 依赖
├── .env                     # 配置文件（需自行修改）
├── .gitignore
├── README.md
└── app/
    ├── __init__.py
    ├── config.py            # 配置加载（Pydantic Settings）
    ├── database.py          # SQLite 初始化与连接管理
    ├── collector.py         # 后台定时采集（APScheduler + httpx）
    ├── main.py              # FastAPI 入口 + 所有 API 路由
    └── templates/
        └── index.html       # 单页仪表盘（Bootstrap 5 + Plotly.js）
```

---

## 快速开始

### 1. 克隆项目

```bash
git clone <your-repo-url>
cd pearlhash-monitor
```

### 2. 配置 `.env`

编辑 `.env` 文件，填入矿池账户地址及各实例展示配置：

```env
# ── 全量采集账户（所有需要监控的地址，后台统一采集）────────────────────────
# 格式："地址:别名" 或 "地址"，多账户英文逗号分隔，别名可选
ACCOUNTS=prl1aaa...:主矿机,prl1bbb...:备用矿机,prl1ccc...:测试机

# 采集间隔（秒）
COLLECT_INTERVAL_SECONDS=300

# ── 前端实例 A：展示账户子集（在 docker-compose 中对应 frontend-a）─────────
FRONTEND_A_ACCOUNTS=prl1aaa...,prl1bbb...
FRONTEND_A_NAME=主机组

# ── 前端实例 B：展示另一组账户 ─────────────────────────────────────────────
FRONTEND_B_ACCOUNTS=prl1ccc...
FRONTEND_B_NAME=测试机
```

> ⚠️ 注意：`.env` 已加入 `.gitignore`，不会提交到代码仓库。

### 3. 一键启动（Docker）

```bash
docker-compose up -d --build
```

启动后各服务访问地址：

| 服务 | URL | 展示内容 |
|---|---|---|
| collector（全部账户）| http://localhost:8080 | 全量数据 + 采集状态 |
| frontend-a | http://localhost:8081 | `FRONTEND_A_ACCOUNTS` 中的账户 |
| frontend-b | http://localhost:8082 | `FRONTEND_B_ACCOUNTS` 中的账户 |

### 4. 查看日志

```bash
docker-compose logs -f
# 只看采集器日志
docker-compose logs -f collector
```

### 5. 停止服务

```bash
docker-compose down
```

---

## 多前端部署架构

```
                          ┌─────────────────────┐
                          │      SQLite DB       │
                          │  data/pearlhash.db   │
                          └──────────┬──────────┘
                                     │ 共享卷
              ┌──────────────────────┼───────────────────────┐
              │                      │                       │
    ┌─────────▼──────────┐ ┌────────▼────────┐  ┌──────────▼────────┐
    │ collector（:8080）  │ │ frontend-a(:8081)│  │ frontend-b(:8082) │
    │ ENABLE_COLLECTOR=T │ │ ENABLE_COLLECTOR=F│  │ ENABLE_COLLECTOR=F│
    │ DISPLAY_ACCOUNTS="" │ │ DISPLAY_ACCOUNTS  │  │ DISPLAY_ACCOUNTS  │
    │ 定时采集所有账户    │ │ =prl1aaa,prl1bbb │  │ =prl1ccc          │
    └────────────────────┘ └─────────────────┘  └───────────────────┘
           ↑ 写数据              ↑ 只读                ↑ 只读
    APScheduler 每5分钟      展示主机组账户         展示测试机账户
```

**关键环境变量说明：**

| 变量 | 说明 | 典型值 |
|---|---|---|
| `ACCOUNTS` | 全量采集账户（含别名），所有实例保持一致 | `addr1:别名1,addr2:别名2` |
| `ENABLE_COLLECTOR` | 是否运行后台采集调度器 | `true`（collector）/ `false`（frontend） |
| `DISPLAY_ACCOUNTS` | 本实例展示的账户地址，为空=展示全部 | `addr1,addr2` |
| `INSTANCE_NAME` | 显示在 Navbar 的实例名称 | `主机组` |
| `PORT` | 本实例监听端口 | `8080`、`8081`… |
| `DB_PATH` | SQLite 数据库路径（各实例保持一致）| `data/pearlhash.db` |

### 新增前端实例

在 `docker-compose.yml` 中复制 `frontend-b` 块并修改：
- `container_name`
- `DISPLAY_ACCOUNTS`、`INSTANCE_NAME`
- `PORT`（宿主机端口）和 `ports` 映射

在 `.env` 中添加对应变量：
```env
FRONTEND_C_ACCOUNTS=prl1aaa...,prl1ccc...
FRONTEND_C_NAME=自定义组合
```

---

## 本地开发运行（无 Docker）

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
mkdir -p data

# 启动采集+全量展示实例
ACCOUNTS="addr1:主矿机,addr2:备用" ENABLE_COLLECTOR=true INSTANCE_NAME="全部" PORT=8080 \
  uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

# 另开终端，启动仅展示部分账户的前端实例
ACCOUNTS="addr1:主矿机,addr2:备用" ENABLE_COLLECTOR=false \
  DISPLAY_ACCOUNTS="addr1" INSTANCE_NAME="主矿机" PORT=8081 \
  uvicorn app.main:app --host 0.0.0.0 --port 8081
```

---

## API 接口文档

服务启动后可访问 Swagger UI：**http://localhost:8080/docs**

| 接口 | 方法 | 说明 |
|---|---|---|
| `/` | GET | 仪表盘页面（展示本实例 DISPLAY_ACCOUNTS 账户）|
| `/api/pool/latest` | GET | 矿池最新快照 |
| `/api/pool/history?hours=24` | GET | 矿池历史数据（默认 24h）|
| `/api/accounts/summary` | GET | 本实例展示账户的汇总信息 |
| `/api/accounts/hashrate_history?hours=24` | GET | 各账户算力历史 |
| `/api/accounts/income_history` | GET | 各账户 Epoch 收益历史 |
| `/api/accounts/withdrawals` | GET | 提现记录（最近 200 条）|
| `/api/accounts/workers?account=<addr>` | GET | 指定账户的 Worker 详情 |
| `/api/config/accounts` | GET | 本实例展示的账户列表（含别名）|

---

## 数据库设计

数据文件位于 `data/pearlhash.db`（通过 Docker Volume 持久化）。

| 表名 | 说明 |
|---|---|
| `pool_stats` | 矿池全局快照（算力、账户数、Worker 数）|
| `account_snapshots` | 账户级别快照（算力、Worker 数、GPU 数、待结算）|
| `account_workers` | 每台矿机详细数据 |
| `income_epochs` | 每个 Epoch 的挖矿收益（去重存储）|
| `withdrawals` | 提现出账记录（去重存储）|
| `pending_rewards` | 待成熟奖励快照 |

> **收益计算规则**：
> - **挖矿收入**：`reason` 中包含 `"Epoch"` 且包含 `"credit"` 且 `amount > 0`
> - **提现出账**：`reason == "Auto Payment"`
> - 两者**独立统计，互不抵消**

---

## 数据采集逻辑

```
启动时立即采集一次
       │
       ▼
┌─────────────────────────────┐
│      collect_pool_stats()   │  → GET /api/stats → 写入 pool_stats
└─────────────────────────────┘
       │
       ▼
┌─────────────────────────────┐
│  foreach account:           │
│    collect_account(addr)    │  → GET /api/account/{addr}
│      ├─ 解析 workers        │  → 写入 account_workers
│      ├─ 计算账户算力/GPU    │  → 写入 account_snapshots
│      ├─ 解析 income epochs  │  → INSERT OR IGNORE income_epochs
│      ├─ 解析 withdrawals    │  → INSERT OR IGNORE withdrawals
│      └─ 解析 pending_rewards│  → 写入 pending_rewards
└─────────────────────────────┘
       │
       ▼
  每 COLLECT_INTERVAL_SECONDS 秒重复
```

所有 HTTP 请求携带完整 `User-Agent` 和 `Referer` 头，避免被 API 封禁。

---

## 单位换算

| 原始单位 | 展示单位 | 换算 |
|---|---|---|
| Pool Hashrate (H/s) | EH/s | ÷ 10¹⁸ |
| Account Hashrate (H/s) | PH/s 或 TH/s | ÷ 10¹⁵ 或 ÷ 10¹² |

---

## 常见问题

**Q: 数据多久更新一次？**  
A: 默认每 5 分钟（300 秒）采集一次，可通过 `.env` 中的 `COLLECT_INTERVAL_SECONDS` 调整。仪表盘前端每 60 秒自动刷新一次。

**Q: 支持多少个账户？**  
A: 不限数量，在 `.env` 的 `ACCOUNTS` 中用英文逗号分隔即可。

**Q: 数据会丢失吗？**  
A: SQLite 数据库通过 Docker Volume 挂载到宿主机 `./data/` 目录，重启容器后数据完整保留。

**Q: 如何备份数据？**  
A: 直接复制 `data/pearlhash.db` 文件即可。

**Q: 端口冲突怎么办？**  
A: 修改 `docker-compose.yml` 中对应服务的 `ports` 映射（宿主机端口:容器端口），容器端口与 `PORT` 环境变量保持一致。
