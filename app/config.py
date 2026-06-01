from pydantic_settings import BaseSettings
from typing import List, Dict


class Settings(BaseSettings):
    # ── 全量采集账户（后台调度器使用）──────────────────────────────
    # 格式："addr:别名,addr2:别名2,addr3"，别名可选
    accounts: str = ""

    # ── 本实例前端展示账户（仅控制页面展示，不影响采集）────────────
    # 格式：逗号分隔的地址列表，为空则展示全部 ACCOUNTS
    display_accounts: str = ""

    # ── 本实例名称（显示在 Navbar）────────────────────────────────
    instance_name: str = ""

    # ── 是否运行后台数据采集调度器 ────────────────────────────────
    # 只有一个实例需要设置为 true，其余前端实例设置为 false
    enable_collector: bool = True

    collect_interval_seconds: int = 300
    port: int = 8080
    db_path: str = "data/pearlhash.db"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"  # 忽略 .env 中供 docker-compose 使用的额外变量

    # ── 账户相关 ─────────────────────────────────────────────────

    @property
    def account_entries(self) -> List[Dict[str, str]]:
        """返回所有采集账户，每项含 address 和 alias。
        支持 "addr:别名" 或 "addr" 两种格式，多账户逗号分隔。
        """
        result = []
        for item in self.accounts.split(","):
            item = item.strip()
            if not item:
                continue
            if ":" in item:
                addr, alias = item.split(":", 1)
                result.append({"address": addr.strip(), "alias": alias.strip()})
            else:
                result.append({"address": item, "alias": ""})
        return result

    @property
    def account_list(self) -> List[str]:
        """全量采集账户地址列表（用于后台采集）。"""
        return [e["address"] for e in self.account_entries]

    def get_alias(self, address: str) -> str:
        for e in self.account_entries:
            if e["address"] == address:
                return e["alias"] or ""
        return ""

    @property
    def display_account_list(self) -> List[str]:
        """本实例前端展示的账户地址列表。
        DISPLAY_ACCOUNTS 为空时返回全部 ACCOUNTS；
        否则只返回 DISPLAY_ACCOUNTS 中且存在于 ACCOUNTS 的地址。
        """
        if not self.display_accounts.strip():
            return self.account_list
        all_set = set(self.account_list)
        result = [
            addr.strip()
            for addr in self.display_accounts.split(",")
            if addr.strip() and addr.strip() in all_set
        ]
        return result if result else self.account_list


settings = Settings()

