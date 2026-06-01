import time
import logging
import re
import httpx
from apscheduler.schedulers.background import BackgroundScheduler
from app.config import settings
from app.database import get_conn

logger = logging.getLogger(__name__)

POOL_STATS_URL = "https://pearlhash.xyz/api/stats"
ACCOUNT_URL = "https://pearlhash.xyz/api/account/{}"
NETWORK_STATS_URL = "https://pearl.luckypool.io/api/stats?v=2"
BENCHMARK_PAGE_URL = "https://pearl.luckypool.io/benchmarks"
LUCKYPOOL_BASE = "https://pearl.luckypool.io"

# Filename pattern e.g. /bench/4090-230TH-450W.png  ->  GPU=4090, hashrate=230 TH/s, power=450 W.
_BENCHMARK_RE = re.compile(r"/bench/([A-Za-z0-9]+)-(\d+(?:\.\d+)?)TH-(\d+(?:\.\d+)?)[wW]\.png")
_JS_BUNDLE_RE = re.compile(r'src="(/assets/index-[A-Za-z0-9_-]+\.js)"')

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://pearlhash.xyz/",
    "Accept": "application/json",
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _fetch_network_hashrate() -> float:
    """Fetch the entire Pearl network hashrate from luckypool's stats API."""
    try:
        with httpx.Client(headers=HEADERS, timeout=30) as client:
            resp = client.get(NETWORK_STATS_URL)
            resp.raise_for_status()
            data = resp.json()
        return float(data.get("network", {}).get("hashrate", 0) or 0)
    except Exception as e:
        logger.warning(f"Failed to fetch network hashrate: {e}")
        return 0.0


def collect_pool_stats():
    try:
        with httpx.Client(headers=HEADERS, timeout=30) as client:
            resp = client.get(POOL_STATS_URL)
            resp.raise_for_status()
            data = resp.json()

        now = _now_ms()
        hashrate = data.get("hashrate", 0)
        total_accounts = data.get("total_accounts", 0)
        total_workers = data.get("total_workers", 0)
        network_hashrate = _fetch_network_hashrate()

        with get_conn() as conn:
            conn.execute(
                "INSERT INTO pool_stats (collected_at, hashrate, total_accounts, total_workers, network_hashrate) "
                "VALUES (?,?,?,?,?)",
                (now, hashrate, total_accounts, total_workers, network_hashrate),
            )
        logger.info(
            f"Pool stats collected: hashrate={hashrate} network={network_hashrate}"
        )
    except Exception as e:
        logger.error(f"Failed to collect pool stats: {e}")


def _parse_epoch_range(reason: str):
    """Extract epoch_start and epoch_end from reason string like 'Epoch 100-200 credit'."""
    match = re.search(r"Epoch\s+(\S+)\s*-\s*(\S+)", reason, re.IGNORECASE)
    if match:
        return match.group(1), match.group(2)
    match = re.search(r"Epoch\s+(\S+)", reason, re.IGNORECASE)
    if match:
        return match.group(1), match.group(1)
    return None, None


def collect_account(account: str):
    try:
        with httpx.Client(headers=HEADERS, timeout=30) as client:
            resp = client.get(ACCOUNT_URL.format(account))
            resp.raise_for_status()
            data = resp.json()

        now = _now_ms()

        # --- Parse workers ---
        workers = data.get("connected_workers", [])
        total_hashrate = 0.0
        total_gpu_count = 0

        worker_rows = []
        for w in workers:
            gpu_info = w.get("gpu_info", [])
            w_hashrate = sum(g.get("hashrate", 0) for g in gpu_info)
            w_gpu_count = len(gpu_info)
            total_hashrate += w_hashrate
            total_gpu_count += w_gpu_count
            worker_rows.append({
                "worker_id": str(w.get("id", "")),
                "worker_name": w.get("name", ""),
                "ip": w.get("ip", ""),
                "version": w.get("version", ""),
                "hashrate": w_hashrate,
                "gpu_count": w_gpu_count,
            })

        # --- Parse pending rewards ---
        pending_data = data.get("pending_rewards", {})
        pending_total = pending_data.get("total_pending", 0.0)
        pending_epochs = pending_data.get("epochs", [])

        # --- Parse transactions ---
        txns = data.get("balance_transactions", [])
        income_rows = []
        withdrawal_rows = []
        for tx in txns:
            reason = tx.get("reason", "")
            amount = tx.get("amount", 0)
            ts = tx.get("timestamp", 0)
            if "Epoch" in reason and "credit" in reason and amount > 0:
                epoch_start, epoch_end = _parse_epoch_range(reason)
                income_rows.append((account, ts, amount, epoch_start, epoch_end, reason))
            elif reason == "Auto Payment":
                withdrawal_rows.append((account, ts, abs(amount), reason))

        with get_conn() as conn:
            # snapshot
            conn.execute(
                """INSERT INTO account_snapshots
                   (collected_at, account, hashrate, connected_workers, gpu_count, pending_total)
                   VALUES (?,?,?,?,?,?)""",
                (now, account, total_hashrate, len(workers), total_gpu_count, pending_total),
            )

            # workers
            for w in worker_rows:
                conn.execute(
                    """INSERT INTO account_workers
                       (collected_at, account, worker_id, worker_name, ip, version, hashrate, gpu_count)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (now, account, w["worker_id"], w["worker_name"], w["ip"],
                     w["version"], w["hashrate"], w["gpu_count"]),
                )

            # income epochs (deduplicated)
            conn.executemany(
                """INSERT OR IGNORE INTO income_epochs
                   (account, tx_timestamp, amount, epoch_start, epoch_end, reason)
                   VALUES (?,?,?,?,?,?)""",
                income_rows,
            )

            # withdrawals (deduplicated)
            conn.executemany(
                """INSERT OR IGNORE INTO withdrawals
                   (account, tx_timestamp, amount, reason)
                   VALUES (?,?,?,?)""",
                withdrawal_rows,
            )

            # pending rewards snapshot
            conn.execute("DELETE FROM pending_rewards WHERE account=? AND collected_at=?", (account, now))
            for ep in pending_epochs:
                conn.execute(
                    """INSERT INTO pending_rewards
                       (collected_at, account, epoch_label, amount, share, immature_tx)
                       VALUES (?,?,?,?,?,?)""",
                    (now, account,
                     ep.get("epoch", ep.get("label", "")),
                     ep.get("amount", 0),
                     ep.get("share", 0),
                     ep.get("immature_tx", 0)),
                )

        logger.info(f"Account {account[:16]}... collected: hashrate={total_hashrate:.2f} gpus={total_gpu_count}")
    except Exception as e:
        logger.error(f"Failed to collect account {account}: {e}")


def collect_gpu_benchmarks():
    """Scrape per-GPU benchmark data encoded in luckypool's SPA JS bundle.

    The /benchmarks page is a React SPA; the per-card values are encoded in
    image filenames like /bench/4090-230TH-450W.png inside the JS bundle.
    We fetch index.html -> locate the bundle -> regex out (gpu, ths, watts).
    """
    try:
        with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
            html = client.get(BENCHMARK_PAGE_URL).text
            m = _JS_BUNDLE_RE.search(html)
            if not m:
                logger.warning("Benchmark JS bundle not found in index.html")
                return
            js = client.get(LUCKYPOOL_BASE + m.group(1)).text

        seen = {}
        for fm in _BENCHMARK_RE.finditer(js):
            gpu = fm.group(1).upper()
            ths = float(fm.group(2))
            watts = float(fm.group(3))
            # Keep the first occurrence per GPU; bundle has each filename once anyway.
            seen.setdefault(gpu, (ths, watts, fm.group(0)))

        if not seen:
            logger.warning("No GPU benchmark entries parsed")
            return

        now = _now_ms()
        with get_conn() as conn:
            # Replace full set so retired cards drop out automatically.
            conn.execute("DELETE FROM gpu_benchmarks")
            conn.executemany(
                "INSERT INTO gpu_benchmarks (gpu, hashrate_ths, power_w, image_url, updated_at) "
                "VALUES (?,?,?,?,?)",
                [(g, t, w, LUCKYPOOL_BASE + url, now) for g, (t, w, url) in seen.items()],
            )
        logger.info(f"GPU benchmarks collected: {len(seen)} cards")
    except Exception as e:
        logger.error(f"Failed to collect GPU benchmarks: {e}")


def collect_all():
    collect_pool_stats()
    for account in settings.account_list:
        collect_account(account)


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(daemon=True)
    interval = settings.collect_interval_seconds
    scheduler.add_job(collect_all, "interval", seconds=interval, id="collect_all",
                      max_instances=1, coalesce=True)
    # GPU benchmark list rarely changes -> refresh once a day.
    scheduler.add_job(collect_gpu_benchmarks, "interval", hours=24,
                      id="collect_gpu_benchmarks", max_instances=1, coalesce=True)
    scheduler.start()
    logger.info(f"Scheduler started with interval={interval}s")
    # Run immediately on startup
    import threading
    threading.Thread(target=collect_all, daemon=True).start()
    threading.Thread(target=collect_gpu_benchmarks, daemon=True).start()
    return scheduler
