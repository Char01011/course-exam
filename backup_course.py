"""Create a timestamped backup of the PostgreSQL database using pg_dump.

Requires the `pg_dump` command-line tool (part of PostgreSQL client tools).
Alternatively, use the managed provider's own backup feature (e.g. Neon).
"""
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from service import DATABASE_URL

if __name__ == "__main__":
    directory = Path(__file__).with_name("backups")
    directory.mkdir(exist_ok=True)
    target = directory / f"course-{datetime.now():%Y%m%d-%H%M%S-%f}.sql"
    try:
        result = subprocess.run(["pg_dump", DATABASE_URL, "--file", str(target)])
    except FileNotFoundError:
        print("未找到 pg_dump。请安装 PostgreSQL 客户端工具，或使用托管服务（如 Neon）自带的备份功能。", file=sys.stderr)
        sys.exit(1)
    if result.returncode == 0:
        print(target)
    sys.exit(result.returncode)
