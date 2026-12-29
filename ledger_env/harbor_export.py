"""Export task prompts in a Harbor / Terminal-Bench style folder layout."""

from __future__ import annotations

import argparse
from pathlib import Path

from ledger_env.catalog import TASKS


INSTRUCTION = """# {title}

{prompt}

You have a SQLite database at `/workdir/books.db`.
Use SQL to inspect and update the books.
Amounts are integer cents.
When finished, leave the database in its final state.
"""


def export_tasks(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for task_id, task in TASKS.items():
        folder = dest / task_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "instruction.md").write_text(
            INSTRUCTION.format(title=task["title"], prompt=task["prompt"])
        )
        (folder / "task.toml").write_text(
            "\n".join(
                [
                    f'id = "{task_id}"',
                    f'title = "{task["title"]}"',
                    f"max_steps = {task['max_steps']}",
                    'grader = "hidden"',
                    "",
                ]
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="harbor_tasks")
    args = parser.parse_args()
    export_tasks(Path(args.out))
    print(f"Wrote {len(TASKS)} tasks to {args.out}")


if __name__ == "__main__":
    main()
