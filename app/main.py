import time
import datetime
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pathlib import Path

from app.config import settings
from app.database import init_db, get_conn
from app.collector import start_scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

EH = 1e18
PH = 1e15
TH = 1e12

POOL_MINER_URL = "https://pearlhash.xyz/miner/{}"


def pool_url(address: str) -> str:
    return POOL_MINER_URL.format(address)


def display_name(address: str) -> str:
    alias = settings.get_alias(address)
    return alias if alias else address[:12] + "..." + address[-6:]


def fmt_hashrate(h) -> str:
    if not h:
        return "0 H/s"
    h = float(h)
    if h >= PH:
        return f"{h / PH:.3f} PH/s"
    elif h >= TH:
        return f"{h / TH:.3f} TH/s"
    else:
        return f"{h:.0f} H/s"


def _account_info(address: str) -> dict:
    return {
        "address": address,
        "alias": settings.get_alias(address),
        "display_name": display_name(address),
        "account_short": address[:12] + "..." + address[-6:],
        "pool_url": pool_url(address),
    }


def _today_start_ms() -> int:
    return int(
        datetime.datetime.utcnow()
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp() * 1000
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler = None
    if settings.enable_collector:
        scheduler = start_scheduler()
        logger.info("Collector scheduler started.")
    else:
        logger.info("Collector disabled for this instance (ENABLE_COLLECTOR=false).")
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="PearlHash Monitor", lifespan=lifespan)


# ─── HTML Page ────────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "instance_name": settings.instance_name,
    })


# ─── Pool Stats APIs ──────────────────────────────────────────────────────────

@app.get("/api/pool/latest")
def pool_latest():
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM pool_stats ORDER BY collected_at DESC LIMIT 1"
        ).fetchone()
    if not row:
        return {}
    network_hr = row["network_hashrate"] if "network_hashrate" in row.keys() else None
    return {
        "hashrate_raw": row["hashrate"],
        "hashrate_ehs": row["hashrate"] / EH if row["hashrate"] else 0,
        "network_hashrate_raw": network_hr,
        "network_hashrate_ehs": network_hr / EH if network_hr else 0,
        "pool_share_pct": (row["hashrate"] / network_hr * 100) if (row["hashrate"] and network_hr) else 0,
        "total_accounts": row["total_accounts"],
        "total_workers": row["total_workers"],
        "collected_at": row["collected_at"],
    }


@app.get("/api/pool/history")
def pool_history(hours: int = 24):
    since = int((time.time() - hours * 3600) * 1000)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT collected_at, hashrate, total_accounts, total_workers, network_hashrate "
            "FROM pool_stats WHERE collected_at >= ? ORDER BY collected_at ASC",
            (since,),
        ).fetchall()
    return [
        {
            "ts": r["collected_at"],
            "hashrate_ehs": r["hashrate"] / EH if r["hashrate"] else 0,
            "network_hashrate_ehs": r["network_hashrate"] / EH if r["network_hashrate"] else 0,
            "total_accounts": r["total_accounts"],
            "total_workers": r["total_workers"],
        }
        for r in rows
    ]


# ─── Accounts APIs（按本实例 DISPLAY_ACCOUNTS 过滤）─────────────────────────

@app.get("/api/accounts/summary")
def accounts_summary():
    today_start = _today_start_ms()
    result = []
    with get_conn() as conn:
        for account in settings.display_account_list:
            snap = conn.execute(
                "SELECT * FROM account_snapshots WHERE account=? ORDER BY collected_at DESC LIMIT 1",
                (account,),
            ).fetchone()
            today_income = conn.execute(
                "SELECT COALESCE(SUM(amount),0) as s FROM income_epochs WHERE account=? AND tx_timestamp>=?",
                (account, today_start),
            ).fetchone()["s"]
            lifetime_income = conn.execute(
                "SELECT COALESCE(SUM(amount),0) as s FROM income_epochs WHERE account=?",
                (account,),
            ).fetchone()["s"]
            lifetime_withdrawn = conn.execute(
                "SELECT COALESCE(SUM(amount),0) as s FROM withdrawals WHERE account=?",
                (account,),
            ).fetchone()["s"]

            result.append({
                **_account_info(account),
                "hashrate": snap["hashrate"] if snap else 0,
                "hashrate_fmt": fmt_hashrate(snap["hashrate"] if snap else 0),
                "connected_workers": snap["connected_workers"] if snap else 0,
                "gpu_count": snap["gpu_count"] if snap else 0,
                "pending_total": snap["pending_total"] if snap else 0,
                "today_income": today_income,
                "lifetime_income": lifetime_income,
                "lifetime_withdrawn": lifetime_withdrawn,
                "collected_at": snap["collected_at"] if snap else None,
            })
    return result


@app.get("/api/accounts/hashrate_history")
def accounts_hashrate_history(hours: int = 24):
    since = int((time.time() - hours * 3600) * 1000)
    result = {}
    with get_conn() as conn:
        for account in settings.display_account_list:
            rows = conn.execute(
                "SELECT collected_at, hashrate FROM account_snapshots "
                "WHERE account=? AND collected_at>=? ORDER BY collected_at ASC",
                (account, since),
            ).fetchall()
            result[account] = [{"ts": r["collected_at"], "hashrate": r["hashrate"]} for r in rows]
    return result


@app.get("/api/accounts/income_history")
def accounts_income_history():
    result = {}
    with get_conn() as conn:
        for account in settings.display_account_list:
            rows = conn.execute(
                "SELECT tx_timestamp, amount, epoch_start, epoch_end, reason "
                "FROM income_epochs WHERE account=? ORDER BY tx_timestamp ASC",
                (account,),
            ).fetchall()
            result[account] = [
                {
                    "ts": r["tx_timestamp"],
                    "amount": r["amount"],
                    "epoch_start": r["epoch_start"],
                    "epoch_end": r["epoch_end"],
                    "reason": r["reason"],
                }
                for r in rows
            ]
    return result


@app.get("/api/accounts/withdrawals")
def accounts_withdrawals():
    account_addrs = settings.display_account_list
    placeholders = ",".join("?" * len(account_addrs))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT account, tx_timestamp, amount, reason FROM withdrawals "
            f"WHERE account IN ({placeholders}) ORDER BY tx_timestamp DESC LIMIT 200",
            account_addrs,
        ).fetchall()
    return [
        {
            **_account_info(r["account"]),
            "ts": r["tx_timestamp"],
            "amount": r["amount"],
            "reason": r["reason"],
        }
        for r in rows
    ]


@app.get("/api/accounts/workers")
def account_workers(account: str):
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT * FROM account_workers WHERE account=?
               AND collected_at = (SELECT MAX(collected_at) FROM account_workers WHERE account=?)
               ORDER BY hashrate DESC""",
            (account, account),
        ).fetchall()
    return [
        {
            "worker_id": r["worker_id"],
            "worker_name": r["worker_name"],
            "ip": r["ip"],
            "version": r["version"],
            "hashrate": r["hashrate"],
            "hashrate_fmt": fmt_hashrate(r["hashrate"]),
            "gpu_count": r["gpu_count"],
        }
        for r in rows
    ]


@app.get("/api/config/accounts")
def config_accounts():
    """返回本实例展示的账户列表（含别名、矿池链接）。"""
    return {"accounts": [_account_info(a) for a in settings.display_account_list]}


@app.get("/api/benchmarks")
def gpu_benchmarks():
    """每个显卡型号的算力 / 功耗（来源：pearl.luckypool.io/benchmarks）。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT gpu, hashrate_ths, power_w, image_url, updated_at "
            "FROM gpu_benchmarks ORDER BY hashrate_ths DESC"
        ).fetchall()
    return [
        {
            "gpu": r["gpu"],
            "hashrate_ths": r["hashrate_ths"],
            "power_w": r["power_w"],
            "efficiency": (r["hashrate_ths"] / r["power_w"]) if r["power_w"] else 0,
            "image_url": r["image_url"],
            "updated_at": r["updated_at"],
        }
        for r in rows
    ]

