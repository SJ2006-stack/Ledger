"""Score an LLM agent through LiteLLM. Graders are loaded only after the episode."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ledger_env.catalog import TASKS, task_ids
from ledger_env.env import LedgerEnv

SYSTEM = """You are an accounts-payable accountant closing a messy month.
You work only through JSON tool actions against the SQLite books.
Read tables before you write. Amounts are integer cents.
Do not delete source documents. Do not invent FX rates or tax rates.
When the books match the task, call submit.
Reply with one JSON object per turn and nothing else.
"""


def _model_name() -> str:
    return os.environ.get("LEDGER_MODEL") or os.environ.get("LITELLM_MODEL") or "openrouter/openai/gpt-4o-mini"


def _ensure_keys() -> None:
    if os.environ.get("OPENROUTER_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
        # LiteLLM OpenRouter route reads OPENROUTER_API_KEY.
        pass
    if not (
        os.environ.get("OPENROUTER_API_KEY")
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("LITELLM_API_KEY")
        or os.environ.get("ANTHROPIC_API_KEY")
    ):
        raise SystemExit(
            "No model API key found. Set OPENROUTER_API_KEY or another LiteLLM provider key."
        )


def _parse_action(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1:
        return {"type": "query", "sql": "SELECT 1"}
    try:
        data = json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return {"type": "query", "sql": "SELECT 1"}
    if not isinstance(data, dict):
        return {"type": "query", "sql": "SELECT 1"}
    return data


def _complete(messages: list[dict[str, str]]) -> str:
    try:
        import litellm
    except ImportError as exc:
        raise SystemExit("Install litellm to run a model agent: pip install litellm") from exc
    response = litellm.completion(model=_model_name(), messages=messages, temperature=0)
    return response.choices[0].message.content or ""


def run_episode(task_id: str, seed: int, out_dir: Path, agent: str) -> dict[str, Any]:
    env = LedgerEnv(work_dir=out_dir / "dbs")
    obs = env.reset(task_id, seed)
    trajectory: list[dict[str, Any]] = [{"observation": _public_obs(obs)}]
    if agent == "noop":
        env.step({"type": "submit"})
    elif agent == "oracle":
        from ledger_eval.oracle import run_oracle

        run_oracle(env, task_id, seed)
    else:
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": json.dumps(_public_obs(obs), indent=2)},
        ]
        while not env.done:
            text = _complete(messages)
            action = _parse_action(text)
            obs, reward, done, info = env.step(action)
            trajectory.append({"action": action, "model_text": text, "observation": _public_obs(obs), "info": info})
            messages.append({"role": "assistant", "content": text})
            messages.append({"role": "user", "content": json.dumps(_public_obs(obs), indent=2)})
            if done:
                break
    from ledger_eval.graders import grade

    result = grade(task_id, seed, str(env.db_path), env.initial_counts)
    record = {
        "task_id": task_id,
        "seed": seed,
        "agent": agent,
        "score": result["score"],
        "passed": result["passed"],
        "reason": result["reason"],
        "steps": env.steps,
        "db_path": str(env.db_path),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{task_id}-{seed}.json").write_text(json.dumps({"result": record, "trajectory": trajectory}, indent=2))
    env.close()
    return record


def _public_obs(obs: dict[str, Any]) -> dict[str, Any]:
    public = dict(obs)
    public.pop("db_path", None)
    return public


def print_table(rows: list[dict[str, Any]]) -> None:
    print(f"{'task_id':<22} {'seed':>6} {'score':>6} {'steps':>6}  reason")
    print("-" * 72)
    for row in rows:
        print(f"{row['task_id']:<22} {row['seed']:>6} {row['score']:>6.1f} {row['steps']:>6}  {row['reason']}")
    if rows:
        mean = sum(r["score"] for r in rows) / len(rows)
        print("-" * 72)
        print(f"{'mean':<22} {'':>6} {mean:>6.3f}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the Ledger AP reconciliation environment.")
    parser.add_argument("--agent", choices=("llm", "oracle", "noop"), default="oracle")
    parser.add_argument("--task", default="all")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="runs/latest")
    args = parser.parse_args(argv)
    if args.agent == "llm":
        _ensure_keys()
    ids = task_ids() if args.task == "all" else [args.task]
    out_dir = Path(args.out)
    rows = []
    for task_id in ids:
        if task_id not in TASKS:
            raise SystemExit(f"Unknown task {task_id}")
        rows.append(run_episode(task_id, args.seed, out_dir, args.agent))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (out_dir / f"summary-{stamp}.json").write_text(json.dumps(rows, indent=2))
    print_table(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
