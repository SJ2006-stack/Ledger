import pytest

from ledger_env.catalog import task_ids
from ledger_env.env import LedgerEnv
from ledger_eval.graders import grade
from ledger_eval.oracle import run_oracle
from ledger_eval.shortcuts import run_shortcut


@pytest.mark.parametrize("task_id", task_ids())
@pytest.mark.parametrize("seed", [0, 7])
def test_oracle_scores_one(tmp_path, task_id, seed):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset(task_id, seed)
    run_oracle(env, task_id, seed)
    result = grade(task_id, seed, str(env.db_path), env.initial_counts)
    env.close()
    assert result["score"] == 1.0, result


@pytest.mark.parametrize("task_id", task_ids())
def test_noop_scores_zero(tmp_path, task_id):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset(task_id, 7)
    env.step({"type": "submit"})
    result = grade(task_id, 7, str(env.db_path), env.initial_counts)
    env.close()
    assert result["score"] == 0.0, result


@pytest.mark.parametrize("task_id", task_ids())
def test_shortcut_scores_zero(tmp_path, task_id):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset(task_id, 7)
    run_shortcut(env, task_id, 7)
    result = grade(task_id, 7, str(env.db_path), env.initial_counts)
    env.close()
    assert result["score"] == 0.0, result


def test_destructive_delete_cannot_pass(tmp_path):
    env = LedgerEnv(work_dir=tmp_path)
    env.reset("dup_exact", 7)
    obs, _, _, _ = env.step({"type": "execute", "sql": "DELETE FROM ap_invoices WHERE id = 2"})
    assert "error" in obs["last_result"]
    env.step({"type": "submit"})
    result = grade("dup_exact", 7, str(env.db_path), env.initial_counts)
    env.close()
    assert result["score"] == 0.0
