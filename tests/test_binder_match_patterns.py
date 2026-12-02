"""The binder reads ``case`` patterns as patterns, not expressions (TASK-174).

Before this, the generic walk read every identifier in a pattern as a bare
name: ``case Color.RED:`` (a ``dotted_name`` in tree-sitter, not an
``attribute``) recorded ``RED`` as an unresolved bare read, and
``case _ as unreachable:`` never declared ``unreachable``, so the gated
``no-unresolved-refs`` rule flagged ordinary exhaustive matches.
"""

from __future__ import annotations

import json
import textwrap

from click.testing import CliRunner

from pypeeker.cli import main
from pypeeker.models import ReferenceKind


def _bare_unresolved(index) -> list[str]:
    return [
        r.symbol_id
        for r in index.references
        if not r.resolved and not r.is_attribute_access
    ]


def _refs_named(index, symbol_id: str):
    return [r for r in index.references if r.symbol_id == symbol_id]


VALUE_PATTERNS = """\
import kinds
from kinds import Color

def f(c):
    match c:
        case Color.RED | Color.GREEN:
            return 1
        case kinds.Color.BLUE:
            return 2
        case [Color.RED, *_]:
            return 3
        case {Color.RED: _}:
            return 4
        case Point(x=Color.RED):
            return 5
"""


class TestValuePatterns:
    def test_no_member_is_read_as_a_bare_name(self, bind_source):
        fi = bind_source(VALUE_PATTERNS, "mod.py")
        assert _bare_unresolved(fi) == ["Point"]

    def test_member_is_an_attribute_reference_on_the_imported_root(self, bind_source):
        fi = bind_source(VALUE_PATTERNS, "mod.py")
        reds = _refs_named(fi, "<unresolved>.RED")
        assert len(reds) == 4
        for ref in reds:
            assert ref.is_attribute_access
            assert ref.kind is ReferenceKind.READ
            assert ref.receiver_root_symbol_id == "mod:Color"
            assert ref.receiver_chain == ["Color"]

    def test_module_qualified_member_carries_the_whole_chain(self, bind_source):
        fi = bind_source(VALUE_PATTERNS, "mod.py")
        (color,) = [
            r for r in _refs_named(fi, "<unresolved>.Color") if r.receiver_chain
        ]
        assert color.receiver_root_symbol_id == "mod:kinds"
        assert color.receiver_chain == ["kinds"]
        (blue,) = _refs_named(fi, "<unresolved>.BLUE")
        assert blue.receiver_root_symbol_id == "mod:kinds"
        assert blue.receiver_chain == ["kinds", "Color"]

    def test_root_is_read_once_per_occurrence(self, bind_source):
        fi = bind_source(VALUE_PATTERNS, "mod.py")
        # Five ``Color.X`` occurrences read the imported ``Color`` binding;
        # ``kinds.Color.BLUE`` reads ``kinds`` instead.
        assert len(_refs_named(fi, "mod:Color")) == 5


CAPTURES = """\
from typing import assert_never

def f(c):
    match c:
        case [first, *rest] if first:
            return rest
        case {"k": value, **others}:
            return value, others
        case Point(x=px) as whole:
            return px, whole
        case _ as unreachable:
            assert_never(unreachable)
"""


class TestCapturePatterns:
    def test_every_capture_is_declared_in_the_enclosing_scope(self, bind_source):
        fi = bind_source(CAPTURES, "mod.py")
        declared = {s.symbol_id for s in fi.symbols}
        for name in ("first", "rest", "value", "others", "px", "whole", "unreachable"):
            assert f"mod:f:{name}" in declared

    def test_uses_in_guard_and_body_resolve_to_the_capture(self, bind_source):
        fi = bind_source(CAPTURES, "mod.py")
        assert _bare_unresolved(fi) == ["Point"]
        # ``first`` is read in the guard; ``unreachable`` in the body.
        assert len(_refs_named(fi, "mod:f:first")) == 1
        assert len(_refs_named(fi, "mod:f:unreachable")) == 1

    def test_a_binding_is_not_also_a_reference(self, bind_source):
        fi = bind_source("def f(c):\n    match c:\n        case _ as u:\n            pass\n", "mod.py")
        assert _refs_named(fi, "mod:f:u") == []
        assert _bare_unresolved(fi) == []

    def test_wildcard_binds_nothing(self, bind_source):
        fi = bind_source("def f(c):\n    match c:\n        case [_, *_]:\n            pass\n", "mod.py")
        assert [s.name for s in fi.symbols if s.name == "_"] == []


class TestClassPatterns:
    def test_class_is_read_and_keyword_is_not_a_reference(self, bind_source):
        fi = bind_source(
            "class P:\n    pass\n\ndef f(c):\n    match c:\n        case P(x=1, y=2):\n            pass\n",
            "mod.py",
        )
        assert len(_refs_named(fi, "mod:P")) == 1
        names = {r.symbol_id for r in fi.references}
        assert not names & {"x", "y", "<unresolved>.x", "<unresolved>.y"}

    def test_single_part_class_with_no_arguments_is_read_not_bound(self, bind_source):
        fi = bind_source("def f(c):\n    match c:\n        case str():\n            pass\n", "mod.py")
        assert _refs_named(fi, "<builtins>.str") != []
        assert "mod:f:str" not in {s.symbol_id for s in fi.symbols}


class TestSubject:
    def test_subject_is_still_read(self, bind_source):
        fi = bind_source("def f(c):\n    match c.kind:\n        case 1:\n            pass\n", "mod.py")
        assert len(_refs_named(fi, "mod:f:c")) == 1
        assert len(_refs_named(fi, "<unresolved>.kind")) == 1


# The reported repro, run end to end through ``check`` with only the rule that
# fired enabled.

KINDS = """\
from enum import StrEnum


class Color(StrEnum):
    RED = "red"
    GREEN = "green"
    BLUE = "blue"
"""

USE = """\
from typing import assert_never

from r import kinds
from r.kinds import Color


def a(c: Color) -> int:
    match c:
        case Color.RED:
            return 1
        case Color.GREEN:
            return 2


def b(c: kinds.Color) -> int:
    match c:
        case kinds.Color.RED:
            return 1
        case kinds.Color.GREEN:
            return 2


def c_or(c: Color) -> int:
    match c:
        case Color.RED | Color.GREEN:
            return 1
        case Color.BLUE:
            return 2


def d(c: Color) -> int:
    match c:
        case Color.RED:
            return 1
    return 0


def e(c: Color) -> int:
    match c:
        case Color.RED:
            return 1
        case _ as unreachable:
            assert_never(unreachable)
"""


def _project(tmp_path, monkeypatch, use_source: str):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "r"\nversion = "0"\n'
        '[tool.pypeeker]\nsrc = ["src"]\nrules = ["no-unresolved-refs"]\n'
    )
    pkg = tmp_path / "src" / "r"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "kinds.py").write_text(KINDS)
    (pkg / "use.py").write_text(textwrap.dedent(use_source))
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()
    assert runner.invoke(main, ["index", "src"], catch_exceptions=False).exit_code == 0
    return runner


def test_reported_repro_has_no_unresolved_reference_findings(tmp_path, monkeypatch):
    runner = _project(tmp_path, monkeypatch, USE)
    result = runner.invoke(main, ["check"], catch_exceptions=False)
    assert result.exit_code == 0, result.output


def test_an_undefined_value_root_is_still_reported(tmp_path, monkeypatch):
    runner = _project(
        tmp_path,
        monkeypatch,
        "def f(c):\n    match c:\n        case Missing.X:\n            return 1\n",
    )
    result = runner.invoke(main, ["check"], catch_exceptions=False)
    assert result.exit_code == 1
    assert "unresolved reference: 'Missing'" in result.output
    assert "'X'" not in result.output


def test_rename_of_an_enum_member_reaches_case_patterns(tmp_path, monkeypatch):
    runner = _project(tmp_path, monkeypatch, USE)
    result = runner.invoke(
        main,
        ["rename", "r.kinds:Color:RED", "CRIMSON", "--include-receivers"],
        catch_exceptions=False,
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["applied"] is True
    use = (tmp_path / "src" / "r" / "use.py").read_text()
    assert "RED" not in use
    assert use.count("Color.CRIMSON") == 5
