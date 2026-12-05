"""Every `agentic-datacenter` command a guide shows exists, with every option it uses.

A participant copies commands from the guides. A command or option renamed in the code
and not in the page fails for them, not for us; this test fails first. It reads each
shell block of the participant-facing pages (not the design notes or the generated
reference), finds the subcommand and its action, and checks each ``--option`` against
that command's own ``--help``. It runs nothing else.
"""

from __future__ import annotations

import functools
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PAGES = sorted(
    p for p in [*REPO.glob("docs/**/*.md"), REPO / "README.md", *REPO.glob("examples/**/README.md")]
    if "docs/design/" not in str(p.relative_to(REPO))
    and "docs/reference/" not in str(p.relative_to(REPO))
)  # fmt: skip
#: A command in command position: at the start of a line, or after `&&`, `;` or `|`, after
#: any `NAME=value` settings and `uv run` with its options. Not a path or a file name
#: such as `cd agentic-datacenter` or `agentic-datacenter.yml`.
COMMAND = re.compile(
    r"(?:^|&&\s*|;\s*|\|\s*)(?:[A-Z_][A-Z0-9_]*=\S+\s+)*(?:uv run (?:--\S+\s+)*)?"
    r"agentic-datacenter\s+(\S.*)$"
)
BLOCK = re.compile(r"```(?:sh|bash|shell|console)?\n(.*?)```", re.S)
CLI = [sys.executable, "-c", "from agentic_datacenter.core.cli import main; main()"]


@functools.cache
def _help(*words: str) -> str:
    done = subprocess.run([*CLI, *words, "--help"], capture_output=True, text=True,
                          timeout=120, cwd=REPO)  # fmt: skip
    return done.stdout if done.returncode == 0 else ""


def _takes_action(*words: str) -> bool:
    """Whether the command's usage line asks for an action next, ``{a,b} ...``."""
    usage = _help(*words).split("\n\n", 1)[0]
    return bool(re.search(r"\{[\w,-]+\}\s*\.\.\.", usage))


def _choices(help_text: str) -> set[str]:
    """The subcommands or actions a usage line offers, ``{a,b,c}``."""
    found = re.search(r"\{([\w,-]+)\}", help_text)
    return set(found[1].split(",")) if found else set()


def commands() -> list[tuple[str, list[str]]]:
    """(page, arguments after ``agentic-datacenter``) for each command the pages show."""
    out = []
    for page in PAGES:
        for block in BLOCK.findall(page.read_text(encoding="utf-8")):
            for line in re.sub(r"\\\n\s*", " ", block).splitlines():
                line = line.strip().removeprefix("$ ")
                if line.startswith("#"):
                    continue
                found = COMMAND.search(line)
                if not found:
                    continue
                text = found[1].split(" #")[0].split("|")[0].split(">")[0].split("&&")[0]
                try:
                    words = shlex.split(text)
                except ValueError:
                    continue
                if words:
                    out.append((str(page.relative_to(REPO)), words))
    return out


SHOWN = commands()


def test_the_guides_show_commands_at_all() -> None:
    assert len(SHOWN) >= 40, "the reading of the pages broke, not the pages"


@pytest.mark.req("ADC-DOC-001")
@pytest.mark.parametrize(("page", "words"), SHOWN, ids=[f"{p}:{' '.join(w[:2])}" for p, w in SHOWN])
def test_every_command_a_guide_shows_exists_with_its_options(page: str, words: list[str]) -> None:
    top = _choices(_help())
    if words[0] not in top:
        pytest.fail(
            f"{page}: `agentic-datacenter {words[0]}`: {words[0]} is not one of {sorted(top)}"
        )
    path = [words[0]]
    # Down through the actions, as deep as the command goes (`daily remediation open`).
    while actions := _choices(_help(*path)) if len(path) > 0 and _takes_action(*path) else set():
        given = words[len(path)] if len(words) > len(path) else "(none)"
        if given not in actions:
            pytest.fail(f"{page}: `agentic-datacenter {' '.join(path)}`: {given} "
                        f"is not one of {sorted(actions)}")  # fmt: skip
        path.append(given)
    usage = _help(*path)
    assert usage, f"{page}: `agentic-datacenter {' '.join(path)} --help` failed"
    for word in words[len(path) :]:
        option = word.split("=", 1)[0]
        if option.startswith("--") and not re.search(
            rf"(?<![\w-]){re.escape(option)}(?![\w-])", usage
        ):
            pytest.fail(f"{page}: `agentic-datacenter {' '.join(path)}` has no option {option}")
