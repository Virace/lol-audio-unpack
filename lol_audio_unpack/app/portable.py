"""便携包的数据库临时存储。"""

import sys


def connect(*args, **kwargs):
    """便携包的 SQLite 排序和临时表不落到系统临时目录。"""
    import sqlite3

    db = sqlite3.connect(*args, **kwargs)
    if getattr(sys, "frozen", False):
        db.execute("PRAGMA temp_store=MEMORY")
    return db
