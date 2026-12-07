"""Create a consistent, timestamped backup of the local classroom database."""
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from service import DATABASE

if __name__ == "__main__":
    directory = DATABASE.parent / "backups"
    directory.mkdir(exist_ok=True)
    target = directory / f"course-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite3"
    with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(target)) as destination:
            source.backup(destination)
    print(target)
