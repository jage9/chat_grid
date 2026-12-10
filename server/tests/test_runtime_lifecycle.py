"""Idle ownership rollback and serialized, failure-isolated runtime lifecycles."""

import asyncio
from types import SimpleNamespace

import pytest

from app.acoustics import AcousticPoint
from app.item_runtime import ItemRuntime
from app.items import registry
from app.items.runtime_contract import RuntimeHooks
from app.items.runtime_lifecycle import RuntimeLifecycle
from app.items.runtime_packets import RuntimePacket
from app.items.runtime_registration import RuntimeRegistration
from app.models import ItemUsePacket
from app.runtime_tasks import RuntimeTasks
from app.world_events import RuntimeSubscription


@pytest.mark.parametrize(
    "failure",
    ["factory", "signature", "packet", "event", "async_factory", "awaitable_factory"],
)
async def test_constructor_failure_rolls_back_all_idle_ownership(
    world, monkeypatch, failure
):
    server = world.server

    async def preexisting(event):
        pass

    server.world_events.subscribe("runtime:first", ["movement"], preexisting)
    before_events = dict(server.world_events._listeners)
    before_tasks = set(asyncio.all_tasks())
    before_account = server.item_service.carrier_account
    released, stopped, returned = [], [], []

    class Runtime:
        def __init__(self, services, name):
            self.services, self.name = services, name
            services.events.subscribe(name, ["movement"], self.observe)
            services.proximity.watch(
                name,
                name,
                source_id=name,
                point=lambda: AcousticPoint(0, 0, 0, "floor:0"),
                radius=0,
                callback=self.observe,
            )

            def release():
                released.append(name)
                if name == "first":
                    raise RuntimeError("idle cleanup failure")

            services.registration.own(release)

        async def observe(self, event):
            pass

        async def shutdown(self):
            stopped.append(self.name)

        async def handle(self, client, packet):
            pass

        def custom_packets(self, services):
            return (
                (RuntimePacket(ItemUsePacket, self.handle, "item.use", "item_updates"),)
                if failure == "packet" and self.name == "second"
                else ()
            )

        def event_subscriptions(self, services):
            callback = (
                (lambda event: None)
                if failure == "event" and self.name == "second"
                else self.observe
            )
            return (RuntimeSubscription(("movement",), callback),)

    def factory(name):
        def create(services):
            runtime = Runtime(services, name)
            if name == "second":
                if failure == "factory":
                    raise RuntimeError("factory failed")
                if failure == "signature":
                    runtime.start = lambda required: None
                if failure == "awaitable_factory":

                    async def deferred():
                        return runtime

                    result = deferred()
                    returned.append(result)
                    return result
            return runtime

        if failure == "async_factory" and name == "second":

            async def asynchronous(services):
                return create(services)

            return asynchronous
        return create

    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(
            SimpleNamespace(
                type=name, runtime_factory="create_runtime", module=SimpleNamespace()
            )
            for name in ("first", "second")
        ),
    )
    monkeypatch.setattr(
        registry,
        "import_module",
        lambda name: SimpleNamespace(create_runtime=factory(name.split(".")[-2])),
    )
    expected = {
        "factory": "factory failed",
        "signature": "signature",
        "packet": "Duplicate",
        "event": "asynchronous",
        "async_factory": "construct idle",
        "awaitable_factory": "not awaitables",
    }
    with pytest.raises((RuntimeError, TypeError, ValueError), match=expected[failure]):
        ItemRuntime(server)
    assert released == (
        ["first"] if failure == "async_factory" else ["second", "first"]
    )
    assert all(coroutine.cr_frame is None for coroutine in returned)
    assert not stopped  # Constructor rollback never schedules asynchronous shutdown.
    assert server.world_events._listeners == before_events
    assert not server.proximity._watches
    assert set(asyncio.all_tasks()) == before_tasks
    assert server.item_service.carrier_account is before_account


def test_idle_ownership_closes_in_reverse_order_and_isolates_failures(caplog):
    registration = RuntimeRegistration("example")
    released = []

    def broken():
        released.append("broken")
        raise RuntimeError("release failed")

    early = registration.own(lambda: released.append("first"))
    registration.own(broken)
    registration.own(lambda: released.append("last"))
    registration.seal()
    registration.close()
    early()
    registration.close()
    assert released == ["last", "broken", "first"]
    assert "release failed" in caplog.text


def test_server_constructor_preserves_factory_error_when_storage_close_also_fails(
    make_world, monkeypatch
):
    from app import server as server_module

    closed = []
    close = server_module.AuthService.close

    def close_then_fail(service):
        close(service)
        closed.append(True)
        raise RuntimeError("storage close failed")

    def failed_factory(services):
        raise ValueError("original factory failure")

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
    monkeypatch.setattr(
        registry,
        "import_module",
        lambda name: SimpleNamespace(create_runtime=failed_factory),
    )
    monkeypatch.setattr(server_module.AuthService, "close", close_then_fail)
    with pytest.raises(ValueError, match="original factory failure"):
        make_world()
    assert closed == [True]


async def test_optional_builtin_packages_do_not_require_central_aliases(
    world, monkeypatch
):
    monkeypatch.setattr(registry, "ITEM_PLUGINS", ())
    runtime = ItemRuntime(world.server)
    assert not runtime.runtimes
    actor = world.join("Actor")
    assert runtime.recovery_position(actor) is None
    item = world.server.item_service.default_item(actor, "widget")
    assert runtime.acoustic_phase(item) is None
    await runtime.start()
    await runtime.refresh_controls(actor)
    await runtime.prepare_client_disconnect(actor)
    await runtime.dispose()


async def test_temporary_shutdown_keeps_idle_resources_until_permanent_dispose(
    world, monkeypatch
):
    released = []

    class Runtime:
        def __init__(self, services):
            services.registration.own(lambda: released.append("permanent"))

        async def shutdown(self):
            pass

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
    monkeypatch.setattr(
        registry, "import_module", lambda name: SimpleNamespace(create_runtime=Runtime)
    )
    previous_account = world.server.item_service.carrier_account
    runtime = ItemRuntime(world.server)
    await runtime.start()
    await runtime.shutdown()
    await runtime.start()
    assert released == []
    await runtime.dispose()
    await runtime.dispose()
    assert released == ["permanent"]
    assert world.server.item_service.carrier_account is previous_account
    with pytest.raises(RuntimeError, match="disposed"):
        await runtime.start()


async def test_partial_start_cancels_queued_work_and_awaits_every_started_cleanup(
    caplog,
):
    events = []
    work = RuntimeTasks()
    queued = []
    cleanup_entered, release_cleanup = asyncio.Event(), asyncio.Event()

    async def never_run():
        events.append("stale work ran")

    def first_start():
        events.append("first start")

    async def first_stop():
        cleanup_entered.set()
        await release_cleanup.wait()
        events.append("first stopped")

    def failed_start():
        queued.append(work.spawn("failed", never_run()))
        raise ValueError("original start failure")

    def failed_stop():
        draining = work.close()

        async def finish():
            await draining
            events.append("failed stopped")
            raise RuntimeError("cleanup failure")

        return finish()

    async def shared_stop():
        events.append("shared stopped")

    hooks = (
        ("first", RuntimeHooks(start=first_start, shutdown=first_stop)),
        ("failed", RuntimeHooks(start=failed_start, shutdown=failed_stop)),
    )
    lifecycle = RuntimeLifecycle(
        packages=lambda: hooks,
        before_start=lambda: None,
        stop_shared=shared_stop,
        dispose=lambda: None,
    )
    starting = asyncio.create_task(lifecycle.start())
    await cleanup_entered.wait()
    assert not starting.done()
    release_cleanup.set()
    with pytest.raises(ValueError, match="original start failure"):
        await starting
    assert queued[0].cancelled()
    assert "stale work ran" not in events
    assert {"first stopped", "failed stopped", "shared stopped"} <= set(events)
    assert not lifecycle.running and "cleanup failure" in caplog.text


async def test_async_start_and_concurrent_stop_are_serialized():
    entered, continue_start = asyncio.Event(), asyncio.Event()
    events = []

    async def start():
        events.append("starting")
        entered.set()
        await continue_start.wait()
        events.append("started")

    async def stop():
        events.append("stopped")

    async def shared_stop():
        pass

    lifecycle = RuntimeLifecycle(
        packages=lambda: (("example", RuntimeHooks(start=start, shutdown=stop)),),
        before_start=lambda: None,
        stop_shared=shared_stop,
        dispose=lambda: events.append("disposed"),
    )
    first = asyncio.create_task(lifecycle.start())
    await entered.wait()
    duplicate = asyncio.create_task(lifecycle.start())
    stopping = asyncio.create_task(lifecycle.shutdown())
    await asyncio.sleep(0)
    assert events == ["starting"]
    continue_start.set()
    await asyncio.gather(first, duplicate, stopping)
    assert events == ["starting", "started", "stopped"]
    await lifecycle.start()
    assert lifecycle.running
    await lifecycle.dispose()
    assert events[-2:] == ["stopped", "disposed"]


async def test_cancelled_shutdown_drains_cleanup_before_releasing_lifecycle_lock():
    entered, release = asyncio.Event(), asyncio.Event()
    stopped = []

    async def stop():
        entered.set()
        await release.wait()
        stopped.append(True)

    async def shared_stop():
        pass

    lifecycle = RuntimeLifecycle(
        packages=lambda: (("example", RuntimeHooks(shutdown=stop)),),
        before_start=lambda: None,
        stop_shared=shared_stop,
        dispose=lambda: None,
    )
    stopping = asyncio.create_task(lifecycle.shutdown())
    await entered.wait()
    stopping.cancel()
    await asyncio.sleep(0)
    assert not stopping.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await stopping
    assert stopped == [True]
    await lifecycle.start()
    assert lifecycle.running


@pytest.mark.parametrize("failure", ["media", "doors", "flush", "dispose", "auth"])
async def test_server_start_preserves_original_error_and_finishes_ordered_cleanup(
    world, monkeypatch, failure
):
    from app import server as server_module

    server = world.server
    before = set(asyncio.all_tasks())
    steps = []
    server.item_runtime.runtime_services.registration.own(
        lambda: steps.append("resource")
    )

    class FailedServe:
        async def __aenter__(self):
            raise ValueError("serve startup failed")

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(server_module, "serve", lambda *args, **kwargs: FailedServe())
    stop_media = server.media_authorization.stop
    stop_doors = server.door_runtime.stop
    dispose = server.item_runtime.dispose
    flush = server._flush_state_save
    close = server.auth_service.close

    async def media():
        await stop_media()
        steps.append("media")
        if failure == "media":
            raise RuntimeError("media cleanup failed")

    def doors():
        pending = stop_doors()

        async def finish():
            await pending
            steps.append("doors")
            if failure == "doors":
                raise RuntimeError("door cleanup failed")

        return finish()

    def state_flush():
        assert server.item_service.carrier_account is not None
        assert not server.item_runtime.running
        assert not server.travelator_runtime.running and not server.door_runtime.running
        steps.append("flush")
        flush()
        if failure == "flush":
            raise RuntimeError("flush failed")

    async def final_dispose():
        await dispose()
        steps.append("dispose")
        if failure == "dispose":
            raise RuntimeError("disposal failed")

    def auth_close():
        assert server.item_runtime._lifecycle._disposed
        steps.append("auth")
        close()
        if failure == "auth":
            raise RuntimeError("authorization close failed")

    monkeypatch.setattr(server.media_authorization, "stop", media)
    monkeypatch.setattr(server.door_runtime, "stop", doors)
    monkeypatch.setattr(server, "_flush_state_save", state_flush)
    monkeypatch.setattr(server.item_runtime, "dispose", final_dispose)
    monkeypatch.setattr(server.auth_service, "close", auth_close)
    with pytest.raises(ValueError, match="serve startup failed"):
        await server.start()
    assert steps == ["doors", "media", "flush", "resource", "dispose", "auth"]
    assert set(asyncio.all_tasks()) == before
    assert server.item_service.carrier_account is None


async def test_server_cancellation_drains_connections_before_storage_despite_cleanup_error(
    world, monkeypatch
):
    from app import server as server_module

    server = world.server
    entered = asyncio.Event()
    steps = []

    class Serving:
        async def __aenter__(self):
            entered.set()

        async def __aexit__(self, *args):
            steps.append("connections drained")

    monkeypatch.setattr(server_module, "serve", lambda *args, **kwargs: Serving())
    stop_media = server.media_authorization.stop
    close = server.auth_service.close

    async def failing_media():
        await stop_media()
        steps.append("media stopped")
        raise RuntimeError("media cleanup failed")

    def auth_close():
        steps.append("auth closed")
        close()

    monkeypatch.setattr(server.media_authorization, "stop", failing_media)
    monkeypatch.setattr(server.auth_service, "close", auth_close)
    serving = asyncio.create_task(server.start())
    await entered.wait()
    serving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await serving
    assert steps == ["connections drained", "media stopped", "auth closed"]
    assert server.item_runtime._lifecycle._disposed
