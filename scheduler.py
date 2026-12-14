#!/usr/bin/env python3
"""Run the feed builder on startup and daily at 06:00 Moscow time."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import datetime, time as day_time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo


APP_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", "/data"))
TIMEZONE = ZoneInfo(os.environ.get("TZ", "Europe/Moscow"))
RETRY_DELAY = int(os.environ.get("RETRY_DELAY_SECONDS", "900"))


def generate() -> bool:
    print(f"[{datetime.now(TIMEZONE):%Y-%m-%d %H:%M:%S %Z}] Обновление фидов", flush=True)
    result = subprocess.run(
        [sys.executable, str(APP_DIR / "generate_feeds.py"), "--output", str(OUTPUT_DIR)],
        cwd=APP_DIR,
        check=False,
    )
    if result.returncode == 0:
        print(f"[{datetime.now(TIMEZONE):%Y-%m-%d %H:%M:%S %Z}] Каталог обновлен", flush=True)
        return True
    print(f"[{datetime.now(TIMEZONE):%Y-%m-%d %H:%M:%S %Z}] Ошибка генерации, повтор через {RETRY_DELAY // 60} мин.", flush=True)
    return False


def next_run(now: datetime) -> datetime:
    scheduled = datetime.combine(now.date(), day_time(6, 0), tzinfo=TIMEZONE)
    if scheduled <= now:
        scheduled += timedelta(days=1)
    return scheduled


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    succeeded = generate()
    while True:
        now = datetime.now(TIMEZONE)
        run_at = next_run(now) if succeeded else now + timedelta(seconds=RETRY_DELAY)
        print(f"Следующее обновление: {run_at:%Y-%m-%d %H:%M:%S %Z}", flush=True)
        time.sleep(max(1, (run_at - now).total_seconds()))
        succeeded = generate()


if __name__ == "__main__":
    main()
