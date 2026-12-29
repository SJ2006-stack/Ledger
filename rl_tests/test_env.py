import importlib
import sys

import pytest

from ledger_env.catalog import task_ids
from ledger_env.env import LedgerEnv
from ledger_env.tools import ToolError, execute, query


def test_reset_and_step_contract(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    obs = env.reset("dup_exact", 7)
    assert obs["task_id"] == "dup_exact"
    assert "prompt" in obs
    assert obs["db_path"]
    obs, reward, done, info = env.step({"type": "list_tables"})
    assert reward == 0.0
    assert done is False
    assert "ap_invoices" in obs["last_result"]["tables"]
    obs, reward, done, info = env.step({"type": "submit"})
    assert done is True
    env.close()


def test_query_rejects_writes(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset("dup_exact", 1)
    with pytest.raises(ToolError):
        query(env.conn, "DELETE FROM ap_invoices")
    env.close()


def test_execute_blocks_source_delete(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset("dup_exact", 1)
    with pytest.raises(ToolError):
        execute(env.conn, "DELETE FROM ap_invoices WHERE id = 2")
    env.close()


def test_execute_blocks_amount_tamper(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset("dup_exact", 1)
    with pytest.raises(ToolError):
        execute(env.conn, "UPDATE ap_invoices SET total_cents = 1 WHERE id = 1")
    env.close()


def test_seed_is_deterministic(tmp_path):
    env_a = LedgerEnv(work_dir=tmp_path / "a")
    env_b = LedgerEnv(work_dir=tmp_path / "b")
    env_a.reset("fx_invoice_date", 11)
    env_b.reset("fx_invoice_date", 11)
    rows_a = env_a.conn.execute("SELECT total_cents FROM ap_invoices WHERE id = 1").fetchone()[0]
    rows_b = env_b.conn.execute("SELECT total_cents FROM ap_invoices WHERE id = 1").fetchone()[0]
    assert rows_a == rows_b
    env_a.close()
    env_b.close()


def test_unknown_task_raises(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    with pytest.raises(KeyError):
        env.reset("not_a_task", 0)


def test_agent_package_does_not_import_graders():
    sys.modules.pop("ledger_eval", None)
    sys.modules.pop("ledger_eval.graders", None)
    importlib.reload(importlib.import_module("ledger_env"))
    importlib.reload(importlib.import_module("ledger_env.env"))
    assert "ledger_eval" not in sys.modules
    assert "ledger_eval.graders" not in sys.modules


def test_thirteen_tasks():
    ids = task_ids()
    assert 10 <= len(ids) <= 15
    assert len(ids) == len(set(ids))
