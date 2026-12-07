"""Registered package runtimes participate without type-specific core branches."""

from types import SimpleNamespace

import pytest

from app.items import registry


@pytest.mark.parametrize(
    "module", [SimpleNamespace(), SimpleNamespace(create_runtime=lambda host: object())]
)
def test_registration_rejects_missing_factory_or_lifecycle(world, monkeypatch, module):
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        (SimpleNamespace(type="example", runtime_factory="create_runtime"),),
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
