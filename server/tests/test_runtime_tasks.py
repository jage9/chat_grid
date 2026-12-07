"""Deterministic clock, cadence and resource ownership contracts for world tasks."""

import asyncio

import pytest

from app.runtime_tasks import RuntimeTasks


class ManualClock:
    """Advance a single scheduler wait explicitly, without real-time delays."""

    def __init__(self) -> None:
        self.time = 0.0
        self.waits: asyncio.Queue[tuple[float, asyncio.Future[None]]] = asyncio.Queue()

    def now(self) -> float:
        return self.time

    async def sleep(self, seconds: float) -> None:
        waiter = asyncio.get_running_loop().create_future()
        self.waits.put_nowait((seconds, waiter))
        await waiter

    async def advance(self, seconds: float) -> None:
        delay, waiter = await self.waits.get()
        assert delay == seconds
        self.time += seconds
        waiter.set_result(None)


@pytest.mark.parametrize("first", ["immediate", "after_delay"])
@pytest.mark.parametrize(
    "cadence,expected_wait", [("fixed_delay", 10), ("fixed_rate", 7)]
)
async def test_periodic_first_tick_and_completion_policy(first, cadence, expected_wait):
    clock = ManualClock()
    work = RuntimeTasks(clock=clock)
    calls = []

    async def tick():
        calls.append(clock.now())
        clock.time += 3

    work.periodic("clock", 10, tick, first=first, cadence=cadence, on_error=None)
    if first == "after_delay":
        await clock.advance(10)
    delay, _ = await clock.waits.get()
    assert calls == [10 if first == "after_delay" else 0]
    assert delay == expected_wait
    await work.close()


async def test_fixed_rate_skips_missed_deadlines_without_overlapping_callbacks():
    clock = ManualClock()
    work = RuntimeTasks(clock=clock)
    calls = []

    async def slow_tick():
        calls.append(clock.now())
        clock.time += 26

    work.periodic(
        "clock", 10, slow_tick, first="immediate", cadence="fixed_rate", on_error=None
    )
    await clock.advance(4)
    delay, _ = await clock.waits.get()
    assert calls == [0, 30]
    assert delay == 4
    await work.close()


async def test_cancel_detaches_owner_before_cleanup_replaces_task():
    work = RuntimeTasks()
    started = asyncio.Event()
    replacement_started = asyncio.Event()
    replacement_stopped = asyncio.Event()

    async def replacement():
        replacement_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            replacement_stopped.set()

    async def original():
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            work.spawn("item", replacement())

    work.spawn("item", original())
    await started.wait()
    closing = work.cancel("item")
    await closing
    await replacement_started.wait()
    assert not replacement_stopped.is_set()
    await work.cancel("item")
    assert replacement_stopped.is_set()
    await work.close()


async def test_close_cancels_before_yield_and_allows_restart():
    work = RuntimeTasks()
    entered = asyncio.Event()

    async def waiting():
        entered.set()
        await asyncio.Event().wait()

    task = work.spawn("first", waiting())
    await entered.wait()
    closing = work.close()
    assert task.cancelling()
    new_task = work.spawn("first", waiting())
    await closing
    assert not new_task.cancelled()
    await work.close()
    assert new_task.cancelled()


async def test_periodic_error_policy_reports_and_continues_or_stops(caplog):
    clock = ManualClock()
    work = RuntimeTasks(clock=clock)
    errors = []

    async def failing():
        raise RuntimeError("tick failed")

    task = work.periodic(
        "recover",
        1,
        failing,
        first="immediate",
        cadence="fixed_delay",
        on_error=errors.append,
    )
    await clock.advance(1)
    await clock.waits.get()
    assert len(errors) == 2
    assert not task.done()
    await work.close()
    stopped = work.periodic(
        "stop", 1, failing, first="immediate", cadence="fixed_delay", on_error=None
    )
    with pytest.raises(RuntimeError, match="tick failed"):
        await stopped
    await work.close()
    assert "Owned runtime task failed" in caplog.text


@pytest.mark.parametrize("interval", [0, -1, float("nan"), float("inf")])
def test_periodic_rejects_invalid_interval_before_creating_work(interval):
    async def tick():
        pass

    with pytest.raises(ValueError, match="interval"):
        RuntimeTasks().periodic(
            "bad",
            interval,
            tick,
            first="immediate",
            cadence="fixed_delay",
            on_error=None,
        )


@pytest.mark.parametrize("operation", ["cancel", "close"])
async def test_callback_can_await_own_teardown_without_rescheduling(operation):
    clock = ManualClock()
    work = RuntimeTasks(clock=clock)
    sibling_entered = asyncio.Event()
    sibling_stopped = asyncio.Event()
    completed = []

    async def sibling():
        sibling_entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            sibling_stopped.set()

    async def tick():
        if operation == "cancel":
            await work.cancel("item")
        else:
            await work.close()
        assert sibling_stopped.is_set()
        completed.append(True)

    work.spawn("item", sibling())
    await sibling_entered.wait()
    task = work.periodic(
        "item", 1, tick, first="immediate", cadence="fixed_delay", on_error=None
    )
    await task
    assert completed == [True]
    assert clock.waits.empty()
    assert not task.cancelled()
    await work.close()


def test_spawn_failure_closes_unstarted_coroutine(monkeypatch):
    async def unstarted():
        pass

    def fail_spawn(_work):
        raise RuntimeError("cannot spawn")

    coroutine = unstarted()
    monkeypatch.setattr(asyncio, "create_task", fail_spawn)
    with pytest.raises(RuntimeError, match="cannot spawn"):
        RuntimeTasks().spawn("item", coroutine)
    assert coroutine.cr_frame is None
