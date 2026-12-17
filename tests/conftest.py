"""Shared test fixtures and deterministic fake process helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import psutil
import pytest

from processlens.db import Database


class FakeClock:
    """Deterministic monotonic clock for tests."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


@dataclass
class FakeMemInfo:
    rss: int
    vms: int


class FakeProcess:
    """Deterministic stand-in for psutil.Process."""

    def __init__(
        self,
        pid: int,
        create_time: float,
        name: str = "fake-proc",
        ppid: int | None = 1,
        cpu_seq: list[float] | None = None,
        rss_seq: list[int] | None = None,
        vms_multiplier: int = 2,
        children: list["FakeProcess"] | None = None,
        status: str = "running",
        raise_on_mem: Exception | None = None,
        raise_on_cpu: Exception | None = None,
        raise_on_children: Exception | None = None,
    ) -> None:
        self.pid = pid
        self._create_time = create_time
        self._name = name
        self._ppid = ppid
        self._cpu_seq = list(cpu_seq) if cpu_seq is not None else [12.5, 15.0, 17.5]
        self._rss_seq = list(rss_seq) if rss_seq is not None else [50 * 1024 * 1024]
        self._vms_multiplier = vms_multiplier
        self._children = list(children) if children is not None else []
        self._status = status
        self._raise_on_mem = raise_on_mem
        self._raise_on_cpu = raise_on_cpu
        self._raise_on_children = raise_on_children

        self.primed = False
        self._cpu_idx = 0
        self._rss_idx = 0

    def create_time(self) -> float:
        return self._create_time

    def name(self) -> str:
        return self._name

    def ppid(self) -> int | None:
        return self._ppid

    def status(self) -> str:
        return self._status

    def memory_info(self) -> FakeMemInfo:
        if self._raise_on_mem is not None:
            raise self._raise_on_mem
        val = self._rss_seq[min(self._rss_idx, len(self._rss_seq) - 1)]
        self._rss_idx += 1
        return FakeMemInfo(rss=val, vms=val * self._vms_multiplier)

    def cpu_percent(self, interval: float | None = None) -> float:
        if self._raise_on_cpu is not None:
            raise self._raise_on_cpu
        if not self.primed:
            self.primed = True
            return 0.0
        val = self._cpu_seq[min(self._cpu_idx, len(self._cpu_seq) - 1)]
        self._cpu_idx += 1
        return val

    def children(self, recursive: bool = True) -> list["FakeProcess"]:
        if self._raise_on_children is not None:
            raise self._raise_on_children
        if not recursive:
            return list(self._children)
        out: list[FakeProcess] = []
        for ch in self._children:
            out.append(ch)
            out.extend(ch.children(recursive=True))
        return out


def make_process_factory(registry: dict[int, FakeProcess]) -> Callable[[int], FakeProcess]:
    def _factory(pid: int) -> FakeProcess:
        if pid not in registry:
            raise psutil.NoSuchProcess(pid=pid)
        return registry[pid]

    return _factory


@pytest.fixture
def tmp_db(tmp_path) -> Database:
    db = Database(tmp_path / "test_processlens.db")
    yield db
    db.close()
