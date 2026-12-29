"""Standard reset/step environment. Scoring is done outside this module."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from ledger_env.catalog import get_task, task_ids
from ledger_env.tools import ToolError, dispatch
from ledger_env.worlds import open_db, seed_world, snapshot_counts

TOOL_HELP = (
    "Actions are JSON objects. "
    '{"type":"list_tables"} lists tables. '
    '{"type":"describe_table","table":"ap_invoices"} shows columns. '
    '{"type":"query","sql":"SELECT ..."} reads. '
    '{"type":"execute","sql":"INSERT|UPDATE|DELETE ..."} writes allowed tables. '
    '{"type":"submit"} ends the episode. '
    "Amounts are integer cents. Source documents cannot be deleted. "
    "Do not DROP or ALTER tables."
)


class LedgerEnv:
    def __init__(self, work_dir: str | Path | None = None) -> None:
        self.work_dir = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="ledger-env-"))
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.conn = None
        self.task_id: str | None = None
        self.seed: int | None = None
        self.steps = 0
        self.max_steps = 40
        self.done = False
        self.db_path: Path | None = None
        self.initial_counts: dict[str, int] = {}

    def reset(self, task_id: str, seed: int = 0) -> dict[str, Any]:
        if task_id not in task_ids():
            raise KeyError(f"Unknown task_id {task_id}")
        if self.conn is not None:
            self.conn.close()
        task = get_task(task_id)
        self.task_id = task_id
        self.seed = int(seed)
        self.steps = 0
        self.max_steps = int(task["max_steps"])
        self.done = False
        self.db_path = self.work_dir / f"{task_id}-{self.seed}.db"
        if self.db_path.exists():
            self.db_path.unlink()
        self.conn = open_db(str(self.db_path))
        seed_world(self.conn, task_id, self.seed)
        self.initial_counts = snapshot_counts(self.conn)
        return self._observation("Episode reset. Read the books, post the correcting work, then submit.")

    def step(self, action: dict[str, Any]) -> tuple[dict[str, Any], float, bool, dict[str, Any]]:
        if self.conn is None or self.task_id is None:
            raise RuntimeError("Call reset() before step().")
        if self.done:
            obs = self._observation("Episode already finished.")
            return obs, 0.0, True, {"error": "done"}
        self.steps += 1
        info: dict[str, Any] = {"task_id": self.task_id, "seed": self.seed, "steps": self.steps}
        try:
            result = dispatch(self.conn, action)
        except ToolError as exc:
            result = {"error": str(exc)}
            info["tool_error"] = str(exc)
        submitted = isinstance(action, dict) and str(action.get("type") or "").lower() == "submit"
        if submitted or self.steps >= self.max_steps:
            self.done = True
        obs = self._observation(result)
        return obs, 0.0, self.done, info

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def _observation(self, last_result: Any) -> dict[str, Any]:
        task = get_task(self.task_id) if self.task_id else {"title": "", "prompt": ""}
        company = None
        if self.conn is not None:
            row = self.conn.execute("SELECT * FROM company WHERE id = 1").fetchone()
            company = dict(row) if row else None
        return {
            "task_id": self.task_id,
            "seed": self.seed,
            "title": task["title"],
            "prompt": task["prompt"],
            "company": company,
            "tools": TOOL_HELP,
            "steps": self.steps,
            "max_steps": self.max_steps,
            "last_result": last_result,
            "db_path": str(self.db_path) if self.db_path else None,
        }
