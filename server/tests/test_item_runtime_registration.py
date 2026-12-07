"""Registered package runtimes participate without type-specific core branches."""

import asyncio
from types import SimpleNamespace

import pytest

from app.items import registry
from app.item_runtime import ItemRuntime
from app.items.runtime_contract import RuntimeHooks
from app.items.types.clock.runtime import ClockRuntime
from app.items.types.radio_station.runtime import RadioRuntime


@pytest.mark.parametrize(
    "module", [SimpleNamespace(), SimpleNamespace(create_runtime=lambda host: object())]
)
def test_registration_rejects_missing_factory_or_lifecycle(world, monkeypatch, module):
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        (
            SimpleNamespace(
                type="example",
                runtime_factory="create_runtime",
                module=SimpleNamespace(),
            ),
        ),
    )
    monkeypatch.setattr(registry, "import_module", lambda name: module)
    with pytest.raises(RuntimeError, match="runtime factory|requires shutdown"):
        registry.create_item_runtimes(world.server.item_runtime.runtime_services)


async def test_registered_runtime_lifecycle_and_projection(world):
    events = []

    class Runtime:
        def start(self):
            events.append("start")

        async def shutdown(self):
            events.append("shutdown")

        async def client_disconnected(self, client):
            events.append(("disconnect", client.id))

        def project_item(self, item):
            return {"pianoPitchMap": [60, 64, 67]}

    actor = world.join("player")
    runtime = world.server.item_runtime
    runtime.runtimes["widget"] = Runtime()
    item = world.server.item_service.default_item(actor, "widget")
    await runtime.start()
    assert runtime.outbound_item(item).pianoPitchMap == [60, 64, 67]
    await runtime.prepare_client_disconnect(actor)
    await runtime.shutdown()
    assert events == ["start", ("disconnect", actor.id), "shutdown"]


@pytest.mark.parametrize(
    "failure,expected",
    [
        ("exclusive", "Conflicting"),
        ("unused_override", "replace a capability"),
        ("invalid_record", "RuntimeHooks"),
        ("bad_signature", "signature"),
    ],
)
def test_invalid_capability_composition_rolls_back_construction(
    world, monkeypatch, failure, expected
):
    released = []

    async def shutdown():
        pytest.fail("idle registration started work")

    async def result(services, client, item):
        return True

    def first(services, kind, authored):
        services.registration.own(lambda: released.append("first"))
        return RuntimeHooks(shutdown=shutdown, after_use=result)

    def second(services, kind, authored):
        services.registration.own(lambda: released.append("second"))
        if failure == "invalid_record":
            return object()
        if failure == "bad_signature":
            return RuntimeHooks(shutdown=lambda required: None)
        return RuntimeHooks(
            shutdown=shutdown, after_use=result if failure == "exclusive" else None
        )

    package = SimpleNamespace(
        type="custom",
        runtime_factory=None,
        module=SimpleNamespace(
            RUNTIME_CAPABILITIES=(("first", first), ("second", second)),
            OVERRIDE_RUNTIME_HOOKS=("after_use",)
            if failure == "unused_override"
            else (),
        ),
    )
    monkeypatch.setattr(registry, "ITEM_PLUGINS", (package,))
    with pytest.raises((ValueError, TypeError), match=expected):
        ItemRuntime(world.server)
    assert released == ["second", "first"]


async def test_declared_runtime_order_explicit_result_override_and_cleanup(
    world, monkeypatch, caplog
):
    events = []
    state = {"first", "second", "authored"}

    def hooks(owner):
        async def removed(item):
            events.append(("removed", owner))
            if owner == "first":
                raise RuntimeError("first removal failed")
            state.remove(owner)

        async def result(services, client, item):
            events.append(("result", owner))
            return owner == "authored"

        def shutdown():
            events.append(("cancel", owner))
            if owner == "authored":
                raise asyncio.CancelledError

            async def join():
                events.append(("join", owner))
                if owner == "second":
                    raise RuntimeError("example failure")

            return join()

        return RuntimeHooks(
            start=lambda: events.append(("start", owner)),
            shutdown=shutdown,
            item_removed=removed,
            after_use=None if owner == "second" else result,
        )

    package = SimpleNamespace(
        type="custom",
        runtime_factory="create_runtime",
        module=SimpleNamespace(
            RUNTIME_CAPABILITIES=(
                ("first", lambda services, kind, authored: hooks("first")),
                ("second", lambda services, kind, authored: hooks("second")),
            ),
            OVERRIDE_RUNTIME_HOOKS=("after_use",),
        ),
    )
    monkeypatch.setattr(registry, "ITEM_PLUGINS", (package,))
    monkeypatch.setattr(
        registry,
        "import_module",
        lambda name: SimpleNamespace(create_runtime=lambda services: hooks("authored")),
    )
    runtime = ItemRuntime(world.server)
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "widget")
    await runtime.start()
    bound = runtime._hooks("custom")
    assert await bound.after_use(runtime.runtime_services, actor, item)
    await bound.item_removed(item)
    assert state == {"first"}
    with pytest.raises(asyncio.CancelledError):
        await runtime.dispose()
    assert events == [
        ("start", "first"),
        ("start", "second"),
        ("start", "authored"),
        ("result", "authored"),
        ("removed", "first"),
        ("removed", "second"),
        ("removed", "authored"),
        ("cancel", "authored"),
        ("cancel", "second"),
        ("cancel", "first"),
        ("join", "second"),
        ("join", "first"),
    ]
    assert "example failure" in caplog.text
    assert "first removal failed" in caplog.text


async def test_timed_clock_and_radio_own_one_periodic_action_each(
    make_world, monkeypatch
):
    ticks, waits = [], []
    observed = asyncio.Event()

    async def tick(runtime):
        ticks.append(runtime)

    async def sleep(work, delay):
        waits.append(delay)
        if len(waits) % 3 == 0:
            observed.set()
        await asyncio.Future()

    monkeypatch.setattr(ClockRuntime, "_tick", tick)
    monkeypatch.setattr(RadioRuntime, "refresh_once", tick)
    monkeypatch.setattr("app.runtime_tasks.RuntimeTasks.sleep", sleep)
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(
            plugin
            for plugin in registry.ITEM_PLUGINS
            if plugin.type in {"clock", "radio_station"}
        ),
    )
    runtime = make_world().server.item_runtime
    assert not ticks
    try:
        for cycle in range(2):
            observed.clear()
            await runtime.start()
            await runtime.start()
            await asyncio.wait_for(observed.wait(), 2)
            assert ticks == [
                runtime.runtimes["clock"],
                runtime.runtimes["radio_station"],
            ] * (cycle + 1)
            assert sorted(waits[-3:]) == [0.25, 1, 10]
            await runtime.shutdown()
    finally:
        await runtime.dispose()
