import logging
import os
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def is_clickhouse_enabled() -> bool:
    """ClickHouse persistence is strictly optional and active only when CH_HOST is set."""
    return bool(os.getenv("CH_HOST", "").strip())


class ClickHouseDb:
    """Optional ClickHouse writer preserving the (timestamp, host, data) schema with configurable TTL."""

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        database: Optional[str] = None,
        ttl_days: Optional[int] = None,
        auto_init: bool = True,
    ):
        self.host = (host if host is not None else os.getenv("CH_HOST", "")).strip()
        self.port = int(port if port is not None else os.getenv("CH_PORT", "8123"))
        self.username = username if username is not None else os.getenv("CH_USER", "admin")
        self.password = password if password is not None else os.getenv("CH_PASS", "")
        self.database = database if database is not None else os.getenv("CH_DB", "default")
        self.ttl_days = max(1, int(ttl_days if ttl_days is not None else os.getenv("CH_TTL_DAYS", "90")))
        self.enabled = bool(self.host)

        self.last_ok: Optional[bool] = None
        self.last_error: Optional[str] = None

        if self.enabled and auto_init:
            self.init_db()

    def get_ch_client(self):
        import clickhouse_connect

        return clickhouse_connect.get_client(
            host=self.host,
            port=self.port,
            username=self.username,
            password=self.password,
            database=self.database,
            connect_timeout=5,
            send_receive_timeout=15,
        )

    def init_db(self) -> bool:
        if not self.enabled:
            return False

        client = None
        try:
            client = self.get_ch_client()
            client.command(
                f"""
                CREATE TABLE IF NOT EXISTS network_metrics (
                    timestamp DateTime64(3, 'UTC') DEFAULT now64(3, 'UTC') CODEC(DoubleDelta, ZSTD(1)),
                    host String CODEC(ZSTD(3)),
                    data String CODEC(ZSTD(9))
                ) ENGINE = MergeTree()
                ORDER BY (host, timestamp)
                TTL toDateTime(timestamp) + INTERVAL {self.ttl_days} DAY
                """
            )
            client.command(
                f"ALTER TABLE network_metrics MODIFY TTL toDateTime(timestamp) + INTERVAL {self.ttl_days} DAY"
            )
            self.last_ok = True
            self.last_error = None
            logger.info("ClickHouse table network_metrics ready (TTL=%dd)", self.ttl_days)
            return True
        except Exception as exc:
            self.last_ok = False
            self.last_error = str(exc)
            logger.error("Failed to initialize ClickHouse database: %s", exc)
            return False
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

    def save_network_metrics(self, metrics_list: List[Dict[str, Any]]) -> bool:
        if not self.enabled or not metrics_list:
            return True

        client = None
        try:
            client = self.get_ch_client()
            rows = [
                [m["timestamp"], m["host"], m["data"]]
                for m in metrics_list
            ]
            client.insert(
                "network_metrics",
                rows,
                column_names=["timestamp", "host", "data"],
            )
            self.last_ok = True
            self.last_error = None
            return True
        except Exception as exc:
            self.last_ok = False
            self.last_error = str(exc)
            logger.error("Failed to save network metrics to ClickHouse: %s", exc)
            return False
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
