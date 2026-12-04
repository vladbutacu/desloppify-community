"""Tests for implicit mixin self-contract coupling detection."""

from pathlib import Path

import pytest

from desloppify.languages.python.detectors.coupling_contracts import (
    detect_implicit_mixin_contracts,
)


def _write(tmp_path: Path, rel: str, content: str) -> Path:
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_detects_implicit_mixin_contract_dependencies(tmp_path):
    _write(
        tmp_path,
        "control/phases/worker_capacity.py",
        (
            "class WorkerCapacityMixin:\n"
            "    def scale(self):\n"
            "        return self.db + self.runpod + self.config + self.last_scale_down_at\n"
        ),
    )
    entries, candidates = detect_implicit_mixin_contracts(tmp_path)
    assert candidates == 1
    assert len(entries) == 1
    assert entries[0]["class"] == "WorkerCapacityMixin"
    assert entries[0]["required_count"] == 4
    assert "db" in entries[0]["required_attrs"]


def test_ignores_mixin_with_declared_contract_or_writes(tmp_path):
    _write(
        tmp_path,
        "control/phases/state.py",
        (
            "class StateMixin:\n"
            "    db: object\n"
            "    config: dict\n"
            "    def __init__(self):\n"
            "        self.runpod = object()\n"
            "    def act(self):\n"
            "        return self.db, self.config, self.runpod\n"
        ),
    )
    entries, _ = detect_implicit_mixin_contracts(tmp_path)
    assert entries == []


def test_ignores_protocol_backed_contract(tmp_path):
    _write(
        tmp_path,
        "control/phases/lifecycle.py",
        (
            "class HostProtocol: ...\n"
            "class LifecycleMixin(HostProtocol):\n"
            "    def tick(self):\n"
            "        return self.db, self.config, self.runpod\n"
        ),
    )
    entries, _ = detect_implicit_mixin_contracts(tmp_path)
    assert entries == []


@pytest.mark.parametrize("guard", ["TYPE_CHECKING", "typing.TYPE_CHECKING"])
def test_type_checking_annotations_declare_contract_members(tmp_path, guard):
    _write(tmp_path, "mixins.py", (
        "import typing\n"
        "from typing import TYPE_CHECKING\n"
        "class DeclaredMixin:\n"
        f"    if {guard}:\n"
        "        cache: object\n"
        "        def lookup(self) -> object: ...\n"
        "        def pretend(self):\n"
        "            self.ghost = None\n"
        "    if runtime_flag:\n"
        "        runtime_option: object\n"
        "    class Nested:\n"
        "        unrelated: object\n"
        "    def run(self):\n"
        "        return self.cache, self.lookup(), self.runtime_option, self.unrelated, self.ghost\n"
    ))
    entries, _ = detect_implicit_mixin_contracts(tmp_path, min_required_attrs=1)
    assert entries[0]["required_attrs"] == ["ghost", "runtime_option", "unrelated"]


def test_known_inherited_methods_do_not_count_as_host_dependencies(tmp_path):
    _write(tmp_path, "project/base.py", (
        "class Parent:\n"
        "    def fetch(self): return 1\n"
        "    async def normalize(self): return 2\n"
    ))
    _write(tmp_path, "project/mixins.py", (
        "from .base import Parent as ImportedParent\n"
        "from unidentified import ExternalRoot\n"
        "class LocalBase(ImportedParent):\n"
        "    def make_client(self): return 3\n"
        "class ChildMixin(LocalBase, ExternalRoot):\n"
        "    def run(self):\n"
        "        return self.fetch(), self.normalize(), self.make_client(), self.undeclared\n"
    ))
    entries, _ = detect_implicit_mixin_contracts(tmp_path, min_required_attrs=1)
    assert [(entry["class"], entry["required_attrs"]) for entry in entries] == [
        ("ChildMixin", ["undeclared"]),
    ]

