"""The Blind 75 / 150 problems, compiled by tools/blueprint_bank/build.py into blind.json.

Same shape as the other bank files. A large test is stored as the short Python source that makes its input,
so the file stays small; here it becomes the `gen` function the seeder already knows. `genSource` stays in the
test, so the seeder sees a changed generator as changed content.
"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any


def _generator(source: str, seed: int):
    def make() -> list[Any]:
        scope: dict[str, Any] = {"r": random.Random(seed), "random": random}
        if "\n" in source:
            exec(source, scope)  # noqa: S102 - trusted bank code, like the reference solutions
            return scope["args"]
        return eval(source, scope)  # noqa: S307 - as above
    return make


def _load() -> list[dict[str, Any]]:
    problems = json.loads(Path(__file__).with_name("blind.json").read_text("utf8"))
    for problem in problems:
        for test in problem["tests"]:
            if "genSource" in test:
                test["gen"] = _generator(test["genSource"], test["seed"])
    return problems


BLIND_PROBLEMS: list[dict[str, Any]] = _load()
