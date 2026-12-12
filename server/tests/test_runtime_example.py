"""An installed example package participates in real discovery and validated dispatch."""

import os
import json
from pathlib import Path
import shutil
import subprocess
import sys


def run_installed_example(tmp_path, sample_name, type_name, script):
    server = Path(__file__).parents[1]
    shutil.copytree(
        server / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__")
    )
    sample = server.parent / "docs/examples" / sample_name
    shutil.copytree(
        sample,
        tmp_path / "app/items/types" / type_name,
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    environment = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join((str(tmp_path), str(server))),
    }
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_uninstalled_packages_preserve_their_items_and_allow_other_worlds_to_start(
    tmp_path, make_world
):
    path = tmp_path / "items.json"
    original = make_world(state_file=path)
    items = original.server.item_service
    builder = original.connect("Builder")
    for item_type in ("widget", "piano"):
        items.add_item(items.default_item(builder, item_type))
    original.server.world_store.save()
    before = {f.name: f.read_bytes() for f in tmp_path.glob("*.json")}
    app = Path(__file__).parents[1] / "app"
    shutil.copytree(
        app,
        tmp_path / "app",
        ignore=shutil.ignore_patterns("__pycache__", "clock", "piano", "radio_station"),
    )
    script = """
from pathlib import Path
from app.item_catalog import ITEM_DEFINITIONS
from app.item_service import MissingItemTypeError
from app.server import SignalingServer
assert {'clock', 'piano', 'radio_station'}.isdisjoint(ITEM_DEFINITIONS)
def start(state_file, auth):
    return SignalingServer('127.0.0.1', 8765, None, None, state_file=state_file, auth_db_path=Path(auth))
try:
    start(Path('items.json'), 'unopened.db')
except MissingItemTypeError as exc:
    assert "'piano'" in str(exc)
else:
    raise AssertionError("Startup accepted a world with a missing package")
assert not Path('unopened.db').exists()
empty = start(None, 'other.db')
assert 'piano_songs' not in empty.world_store.datasets
empty.auth_service.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert {f.name: f.read_bytes() for f in tmp_path.glob("*.json")} == before


def test_installed_panel_opens_and_closes_through_real_authorized_controls(tmp_path):
    script = """
import asyncio, json
from pathlib import Path
from tests.conftest import World
from app.acoustic_zones import client_position_packet
from app.server import SignalingServer
from app.delivery import RecordingTransport
from app.protocol_models.items import ItemInteractionResultPacket, ItemSessionClosedPacket
from app.protocol_models.session import AuthPermissionsPacket

async def run():
    transport = RecordingTransport()
    server = SignalingServer('127.0.0.1', 8765, None, None, transport=transport, auth_db_path=Path('panel.db'))
    world = World(server, transport)
    actor = world.join('Builder', x=3, y=4)
    panel = server.item_service.default_item(actor, 'display_panel')
    panel.id = 'panel'
    server.item_service.add_item(panel)
    async def use():
        await server._handle_message(actor, json.dumps(dict(type='item_use', itemId=panel.id)))
    await use()
    opened = transport.last_packet_of_type(actor, ItemInteractionResultPacket)
    assert opened.ok and opened.view.message == 'Panel location: 3, 4, 0.'
    assert opened.sessionId == actor.item_session.id
    actor.x += 3
    await server.delivery.broadcast(client_position_packet(actor))
    closed = transport.last_packet_of_type(actor, ItemSessionClosedPacket)
    assert closed.sessionId == opened.sessionId and closed.itemId == panel.id
    assert closed.kind == opened.sessionKind == 'item:display_panel/readout'
    assert actor.item_session is None
    rows = [dict(packet.model_dump(mode='json', exclude_none=True), sessionId='panel-session') for packet in (opened, closed)]
    Path('panel-flow.json').write_text(json.dumps(rows), encoding='utf-8')
    actor.x -= 3
    server.item_runtime.item_last_use_ms.clear()
    await use()
    renewed = actor.item_session.id
    assert renewed != opened.sessionId
    await server._handle_message(actor, json.dumps(dict(type='item_session_exit', itemId=panel.id, sessionId=opened.sessionId)))
    assert actor.item_session.id == renewed
    actor.permissions = set()
    await server.delivery.send(actor, AuthPermissionsPacket(type='auth_permissions', role='user', voiceSendAllowed=False))
    revoked = transport.last_packet_of_type(actor, ItemSessionClosedPacket)
    assert revoked.sessionId == renewed and revoked.kind == opened.sessionKind and 'allowed' in revoked.reason
    await use()
    assert actor.item_session is None
    await server.item_runtime.dispose()
    server.auth_service.close()
asyncio.run(run())
"""
    run_installed_example(tmp_path, "item-session-panel", "display_panel", script)
    fixture = (
        Path(__file__).parents[2] / "client/src/network/fixtures/itemSessionPanel.json"
    )
    assert json.loads((tmp_path / "panel-flow.json").read_text()) == json.loads(
        fixture.read_text()
    )


def test_discovered_runtime_example_uses_real_dispatch_and_cleanup(tmp_path):
    script = r"""
import asyncio, json
from pathlib import Path
from tests.conftest import World
from app.server import SignalingServer
from app.delivery import RecordingTransport
from app.models import AuthResultPacket, ItemActionResultPacket, ItemInteractionResultPacket
from app.world_restore import reconcile_world_restore
from app.acoustic_zones import client_position_packet

async def run():
    transport = RecordingTransport()
    server = SignalingServer('127.0.0.1', 8765, None, None, transport=transport, auth_db_path=Path('sample.db'))
    world = World(server, transport)
    actor = world.join('Builder')
    item = server.item_service.default_item(actor, 'counter')
    server.item_service.add_item(item)
    await server.item_runtime.start()
    assert server.item_runtime.running
    runtime = server.item_runtime.runtimes['counter']
    assert not hasattr(runtime.services, 'host')
    assert runtime.services is not server.item_runtime.runtime_services
    assert 'counter_pulse' in server.item_runtime.packet_schemas.models
    async def send(client, **changes):
        payload = dict(type='counter_pulse', itemId=item.id, expectedVersion=item.version, requestId='pulse')
        payload.update(changes)
        await server._handle_message(client, json.dumps(payload))
    anonymous = world.connect('Anonymous')
    await send(anonymous)
    assert not transport.last_packet_of_type(anonymous, AuthResultPacket).ok
    assert not runtime.tasks
    actor.world_ready = False
    await send(actor)
    assert not runtime.tasks
    actor.world_ready = True
    await send(actor, expectedVersion='1')
    assert not runtime.tasks
    actor.permissions = set()
    await send(actor)
    assert not transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    assert transport.last_packet_of_type(actor, ItemActionResultPacket).requestId == 'pulse'
    actor.permissions = set(server.auth_service.list_all_permissions())
    consume = server._consume_rate_limit
    server._consume_rate_limit = lambda *_args: False
    await send(actor)
    assert not runtime.tasks and 'quickly' in transport.last_packet_of_type(actor, ItemActionResultPacket).message
    server._consume_rate_limit = consume
    actor.revoked = True
    await send(actor)
    assert not runtime.tasks
    actor.revoked = False
    before = item.version
    await server._handle_message(actor, json.dumps(dict(type='item_use', itemId=item.id)))
    assert item.params['value'] == 1 and item.version == before+1
    await server._handle_message(actor, json.dumps(dict(type='item_secondary_use', itemId=item.id)))
    read = transport.last_packet_of_type(actor, ItemInteractionResultPacket)
    assert read.ok and read.view.message == 'Counter value 1.'
    await server._handle_message(actor, json.dumps(dict(type='item_update', itemId=item.id, fieldEdit=dict(field='value', operation='set', value=2, expectedVersion=before))))
    assert item.params['value'] == 1 and not transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    await server._handle_message(actor, json.dumps(dict(type='item_update', itemId=item.id, fieldEdit=dict(field='value', operation='set', value=2, expectedVersion=item.version))))
    assert item.version != before
    await send(actor, expectedVersion=before)
    assert not transport.last_packet_of_type(actor, ItemInteractionResultPacket).ok
    await send(actor)
    await asyncio.gather(*tuple(runtime.tasks))
    assert transport.last_packet_of_type(actor, ItemInteractionResultPacket).message == 'Counter value 2.'
    # Explicitly arm from a current action offer, then enter through normal
    # movement broadcasts. The callback schedules the existing authorized use.
    await server.delivery.broadcast(client_position_packet(actor))
    async def cross():
        actor.x += 1
        await server.delivery.broadcast(client_position_packet(actor))
        actor.x -= 1
        await server.delivery.broadcast(client_position_packet(actor))
        await asyncio.gather(*tuple(runtime._work._tasks.get((item.id, actor.id), ())))
    await send(actor, type='counter_arm')
    server.item_runtime.item_last_use_ms.clear()
    await cross()
    assert item.params['value'] == 3
    assert runtime.use_events >= 2
    actor.permissions = set()
    await cross()
    assert item.params['value'] == 3
    actor.permissions = set(server.auth_service.list_all_permissions())
    # A trigger armed before an authoring edit must not apply its stale action.
    await send(actor, type='counter_arm')
    await server._handle_message(actor, json.dumps(dict(type='item_update', itemId=item.id, fieldEdit=dict(field='value', operation='set', value=4, expectedVersion=item.version))))
    server.item_runtime.item_last_use_ms.clear()
    await cross()
    assert item.params['value'] == 4
    assert not transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    release = asyncio.Event()
    async def sleep(_delay):
        await release.wait()
    runtime.sleep = sleep
    await send(actor)
    assert runtime.tasks
    await server.item_runtime.prepare_client_disconnect(actor)
    assert not runtime.tasks
    await send(actor)
    await reconcile_world_restore(server, {})
    assert server.item_runtime.running
    assert not runtime.tasks and not runtime.triggers and not server.proximity._watches
    assert 'counter' in server.item_runtime.runtimes
    await send(actor)
    assert runtime.tasks
    await server._handle_message(actor, json.dumps(dict(type='item_delete', itemId=item.id)))
    assert item.id not in server.items and not runtime.tasks
    release.set()
    await server.item_runtime.dispose()
    assert server.item_service.carrier_account is None
    assert not server.world_events._listeners
    server.auth_service.close()

asyncio.run(run())
"""
    run_installed_example(tmp_path, "item-type-sample", "counter", script)


def test_installed_waypoints_follow_one_authorized_source(tmp_path):
    run_installed_example(
        tmp_path,
        "listening-waypoint",
        "listening_waypoint",
        "import asyncio; from tests.test_runtime_example import exercise_waypoints; asyncio.run(exercise_waypoints())",
    )


async def exercise_waypoints():
    """Run against the temporary installed package in its own Python process."""
    import asyncio
    import json
    from app.delivery import RecordingTransport
    from app.models import ItemActionResultPacket
    from app.server import SignalingServer
    from tests.conftest import World
    from tests.test_item_playback import playlist

    transport = RecordingTransport()
    server = SignalingServer(
        "127.0.0.1",
        8765,
        None,
        None,
        transport=transport,
        auth_db_path=Path("waypoints.db"),
    )
    world = World(server, transport)
    actor = world.join("Listener")
    source = server.item_service.default_item(actor, "radio_station")
    source.params["emitSound"] = playlist(world)
    server.item_service.add_item(source)
    now = 1_000
    server.item_service.now_ms = lambda: now

    async def send(item, packet_type, **fields):
        await server._handle_message(
            actor, json.dumps(dict(type=packet_type, itemId=item.id, **fields))
        )
        return transport.last_packet_of_type(actor, ItemActionResultPacket)

    waypoints = []
    for _ in range(2):
        receiver = server.item_service.default_item(actor, "listening_waypoint")
        server.item_service.add_item(receiver)
        edited = await send(
            receiver,
            "item_update",
            fieldEdit=dict(
                field="sourceItemId",
                operation="set",
                value=source.id,
                expectedVersion=receiver.version,
            ),
        )
        assert edited.ok
        waypoints.append(receiver)

    initial = server.item_runtime.sound_playback(source)
    now += 3_000
    for receiver in waypoints:
        assert (
            await send(receiver, "item_secondary_use")
        ).message == "Entry 1, 3 seconds elapsed."
    assert (
        await send(
            source,
            "item_playback_action",
            action="next",
            expectedRevision=initial.actionRevision,
        )
    ).ok
    for receiver in waypoints:
        assert (
            await send(receiver, "item_secondary_use")
        ).message == "Entry 2, 0 seconds elapsed."
    # Reception is local to this actor and public source even after a prior successful read.
    receiver = waypoints[0]
    source.x += 40
    assert "No linked playlist" in (await send(receiver, "item_secondary_use")).message
    source.x -= 40
    source.carrierId = actor.id
    assert "No linked playlist" in (await send(receiver, "item_secondary_use")).message
    source.carrierId = None
    actor.permissions = set()
    assert not (await send(receiver, "item_secondary_use")).ok
    actor.permissions = set(server.auth_service.list_all_permissions())
    await send(source, "item_delete")
    assert "No linked playlist" in (await send(receiver, "item_secondary_use")).message

    # Its primary use travels by the ordinary Teleport rule, with its checks.
    changed = await send(
        receiver,
        "item_update",
        fieldEdit=dict(
            field="var:destination",
            operation="set",
            value="23, 24, 0",
            expectedVersion=receiver.version,
        ),
    )
    assert changed.ok
    server.platform_service.platforms["ground"].teleportable = False
    await send(receiver, "item_use")
    await server.item_runtime.rules.settle()
    assert not server.item_runtime.is_teleporting(actor)
    server.platform_service.platforms["ground"].teleportable = True
    server.item_runtime.teleport._sleep = lambda delay: asyncio.sleep(0)
    server.item_runtime.item_last_use_ms.clear()
    await send(receiver, "item_use")
    await server.item_runtime.rules.settle()
    await asyncio.gather(*tuple(server.item_runtime.teleport._tasks.values()))
    assert (actor.x, actor.y, actor.z) == (23, 24, 0)

    await server.item_runtime.dispose()
    server.auth_service.close()
