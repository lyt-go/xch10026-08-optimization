"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        active = self.active.get()
        if active is not None:
            # 可重入：同请求内嵌套 edit 复用外层事务。
            # 外层事务为每个被触碰的模块缓存一份记录列表，
            # 跨模块写入（如确认回执级联更新土样状态）直接改同一份列表，
            # 最终由最外层事务统一持久化，避免 SQLite 写锁互斥。
            db, outer_module, cache = active
            if module not in cache:
                cache[module] = self.read(db, module)
            token = self.active.set((db, outer_module, cache))
            try:
                yield
            finally:
                self.active.reset(token)
            return
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            cache = {module: self.read(db, module)}
            token = self.active.set((db, module, cache))
            try:
                yield
                for name, records in cache.items():
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(records, ensure_ascii=False), name),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def reset_to_seed(self):
        """清空全部模块并重新写入示例数据（供测试与演示重置使用）。"""
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM modules")
            db.executemany(
                "INSERT INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def rows(self, module):
        active = self.active.get()
        if active:
            db, current, cache = active
            if module in cache:
                return cache[module]
            if module == current:
                return cache[current]
            records = self.read(db, module)
            cache[module] = records
            return records
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
