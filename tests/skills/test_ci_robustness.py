"""Behaviour on a shared, partly unreadable filesystem (the Ubuntu CI runner).

`validate_evalset.py` walks up to four parents of an evalset looking for the
agent project. From a file at the root of a pytest temp directory that walk
reaches `/tmp`, where Ubuntu keeps root-only folders such as
`/tmp/snap-private-tmp`; probing them for `agent.py` raised PermissionError on
Python 3.13 and older and the validator died before reporting anything.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))

from adk_skills.layout import detect_layout, is_agent_dir

needs_perms = pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs a non-root POSIX user so chmod 000 denies access",
)


@pytest.fixture
def locked_neighbour(tmp_path):
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "agent.py").write_text("root_agent = None\n")
    locked.chmod(0)
    try:
        yield locked
    finally:
        locked.chmod(stat.S_IRWXU)


@needs_perms
def test_an_unreadable_sibling_is_not_an_agent_dir(locked_neighbour):
    assert is_agent_dir(locked_neighbour) is False
    info = detect_layout(locked_neighbour.parent)
    assert str(locked_neighbour) not in (info.agent_dir or "")


@needs_perms
def test_validate_evalset_survives_an_unreadable_neighbour(run_script, tmp_path, locked_neighbour):
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    path = deep / "x.evalset.json"
    path.write_text(json.dumps({"eval_set_id": "r", "eval_cases": []}))
    result = run_script("skills/eval-review/scripts/validate_evalset.py", path, "--json")
    assert "PermissionError" not in result.stderr
    assert result.returncode in (0, 1), result.combined
    json.loads(result.stdout)
