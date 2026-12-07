"""An installed example package participates in real discovery and validated dispatch."""

import os
from pathlib import Path
import shutil
import subprocess
import sys


def test_discovered_runtime_example_uses_real_dispatch_and_cleanup(tmp_path):
    server = Path(__file__).parents[1]
    shutil.copytree(
        server / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__")
    )
    sample = server.parent / "docs/examples/item-type-sample"
    shutil.copytree(
        sample,
        tmp_path / "app/items/types/counter",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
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
    assert server.item_service.drop_placement is None
    assert not server.world_events._listeners
    server.auth_service.close()

asyncio.run(run())
"""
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
