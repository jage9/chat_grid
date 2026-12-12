"""Dynamic Choose uses live eligibility and firing-local typed identities."""

import asyncio

import pytest

from app.item_rules.choices import resolve_selection
from app.item_rules.prompts import MAX_CHOICES
from app.models import ItemInteractionResultPacket
from app.item_protection import set_lock
from app.protocol_models.audio import ItemUseSoundPacket
from app.sound_library import SoundResource
from app.sound_sources import PlaylistEntry
from .test_create_item_rule import create
from .test_item_rules import chat, place, rule, say, use
from .test_rule_prompts import ask, choose, reply, start, view


def dynamic(choice_source, **criteria):
    """An ordinary Choose action using live candidates instead of written text."""
    return {
        "kind": "choose",
        "args": {"prompt": "Pick one.", "choices_from": choice_source, **criteria},
    }


def context(world, actor):
    """Keep the firing context so its public typed-reference contract can be checked."""
    return world.server.item_runtime.rules.prompts._open[actor.id].ctx


async def test_choose_held_duplicate_names_and_stacks_retains_exact_identity(world):
    actor = world.join("Actor")
    item = place(
        world, actor, rules=[rule([dynamic("held"), say("Picked {result}", "actor")])]
    )
    first = place(world, actor)
    second = place(world, actor)
    for held in (first, second):
        held.title = "Ticket"
        held.quantity = 4
        held.carrierId = actor.id
    asked = await start(world, actor, item)
    rows = view(asked).rows
    assert {row.id for row in rows} == {f"item:{first.id}", f"item:{second.id}"}
    assert rows[0].label != rows[1].label
    assert all("Ticket, 4, held by you" in row.label for row in rows)
    ctx = context(world, actor)
    selected = next(row for row in rows if row.id == f"item:{second.id}")
    accepted = await reply(world, actor, item, asked, selected.action)
    assert accepted.ok and accepted.close
    assert ctx.selection.kind == "item" and ctx.selection.id == second.id
    assert resolve_selection(ctx, "item") is second
    assert resolve_selection(ctx, "user") is None
    assert ctx.values["result"] == selected.label
    assert chat(world, actor) == [f"Picked {selected.label}"]
    assert "selection" not in item.ruleState and "result" not in item.ruleState
    second.carrierId = None
    assert resolve_selection(ctx, "item") is None


async def test_choose_sound_library_and_play_result_uses_current_library(world):
    actor = world.join("Actor")
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "selectedSound", "valueType": "text", "initial": ""}],
        rules=[
            rule(
                [
                    dynamic("sound_library"),
                    {
                        "kind": "set_variable",
                        "args": {
                            "name": "selectedSound",
                            "operation": "set",
                            "value": "{result}",
                        },
                    },
                    {"kind": "play_sound", "args": {"sound": "{var:selectedSound}"}},
                ]
            )
        ],
    )

    asked = await start(world, actor, item)
    rows = view(asked).rows
    spin = next(row for row in rows if row.id == "sound:builtin-spin")
    assert spin.label == "Spin"

    accepted = await reply(world, actor, item, asked, spin.action)
    assert accepted.ok and accepted.close
    sounds = world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert [packet.sound for packet in sounds] == ["/sounds/spin.ogg"]
    assert item.ruleState["vars"]["selectedSound"] == "sound:builtin-spin"


async def test_choose_sound_playlist_and_play_its_eligible_member(world):
    actor = world.join("Actor")
    world.server.sound_library.resources["station-list"] = SoundResource(
        id="station-list",
        name="Station list",
        source="upload",
        kind="playlist",
        entries=[
            PlaylistEntry(
                title="First track",
                url="https://audio.example/track.ogg",
                kind="recording",
                duration=5,
            )
        ],
    )
    item = place(
        world,
        actor,
        rules=[
            rule(
                [
                    dynamic("sound_library"),
                    {"kind": "play_sound", "args": {"sound": "{result}"}},
                ]
            )
        ],
    )

    asked = await start(world, actor, item)
    station = next(row for row in view(asked).rows if row.id == "sound:station-list")
    assert station.label == "Station list"
    await reply(world, actor, item, asked, station.action)

    sounds = world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert [packet.sound for packet in sounds] == ["https://audio.example/track.ogg"]


async def test_sound_choice_is_rechecked_when_source_is_removed(world):
    actor = world.join("Actor")
    item = place(world, actor, rules=[rule([dynamic("sound_library")])])
    asked = await start(world, actor, item)
    spin = next(row for row in view(asked).rows if row.id == "sound:builtin-spin")
    ctx = context(world, actor)

    world.server.sound_library.builtins.pop("builtin-spin")
    rejected = await reply(world, actor, item, asked, spin.action)

    assert not rejected.ok and "no longer available" in rejected.message
    assert ctx.selection is None
    assert ctx.values.get("result") == ""


async def test_invalid_dynamic_sound_reports_reason_without_clearing_choice(world):
    actor = world.join("Actor")
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "selectedSound", "valueType": "text", "initial": ""}],
        rules=[
            rule(
                [
                    dynamic("sound_library"),
                    {
                        "kind": "set_variable",
                        "args": {
                            "name": "selectedSound",
                            "operation": "set",
                            "value": "https://example.com/arbitrary.ogg",
                        },
                    },
                    {"kind": "play_sound", "args": {"sound": "{var:selectedSound}"}},
                ]
            )
        ],
    )
    actor.rule_watch = item.id

    asked = await start(world, actor, item)
    spin = next(row for row in view(asked).rows if row.id == "sound:builtin-spin")
    ctx = context(world, actor)
    await reply(world, actor, item, asked, spin.action)

    assert not world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert ctx.selection is not None and ctx.selection.kind == "sound"


async def test_play_sound_resolves_unique_case_insensitive_name_and_rejects_ambiguity(
    world,
):
    actor = world.join("Actor")
    world.server.sound_library.save_playlist(
        None, "Chimes", ["builtin-roll", "builtin-clock"]
    )
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "soundName", "valueType": "text", "initial": "cHiMeS"}],
        rules=[
            rule(
                [
                    {
                        "kind": "play_sound",
                        "args": {"sound": "{var:soundName}", "mode": "sequential"},
                    }
                ]
            )
        ],
    )
    actor.rule_watch = item.id

    assert (await use(world, actor, item)).ok
    first_packet = world.transport.packets_of_type(actor, ItemUseSoundPacket)[0]
    assert first_packet.sound == "/sounds/roll.ogg"
    world.server.sound_library.resources["alternate-chimes"] = SoundResource(
        id="alternate-chimes",
        name="CHIMES",
        source="link",
        kind="playlist",
        entries=[
            PlaylistEntry(
                title="Alternate",
                url="https://audio.example/alternate-chimes.ogg",
                kind="recording",
                duration=4,
            )
        ],
    )
    item.ruleState.setdefault("vars", {})["soundName"] = "chimes"
    world.transport.clear()
    assert (await use(world, actor, item)).ok

    assert not world.transport.packets_of_type(actor, ItemUseSoundPacket)
    trace = await run_rule(world, actor, item)
    assert any("ambiguous" in line.casefold() for line in trace)
    world.server.sound_library.resources.pop("alternate-chimes")
    world.transport.clear()
    assert (await use(world, actor, item)).ok
    next_packet = world.transport.packets_of_type(actor, ItemUseSoundPacket)[0]
    assert next_packet.sound == "/sounds/clock.ogg"


@pytest.mark.parametrize(
    ("value", "diagnostic", "playlist"),
    [
        ("unknown bell", "no sound library entry", None),
        ("sound:missing-bell", "no longer available", None),
        ("https://example.com/bell.ogg", "urls", None),
        ("Station", "no available recordings", True),
    ],
)
async def test_play_sound_gives_diagnostics_for_unresolved_values(
    world, value, diagnostic, playlist
):
    actor = world.join("Actor")
    if playlist:
        world.server.sound_library.resources["station"] = SoundResource(
            id="station",
            name="Station",
            source="link",
            kind="playlist",
            entries=[
                PlaylistEntry(
                    title="Live",
                    url="https://audio.example/live.ogg",
                    kind="stream",
                )
            ],
        )
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "soundName", "valueType": "text", "initial": value}],
        rules=[
            rule(
                [
                    {
                        "kind": "play_sound",
                        "args": {"sound": "{var:soundName}", "mode": "sequential"},
                    }
                ]
            )
        ],
    )
    actor.rule_watch = item.id

    trace = await run_rule(world, actor, item)

    assert not world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert any(diagnostic in line.casefold() for line in trace)
    assert "picks" not in item.ruleState


async def run_rule(world, actor, item):
    """Return the same action trace that the rules editor exposes to its author."""
    return await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], actor
    )


@pytest.mark.parametrize("match", ["any", "tag", "item", "source"])
async def test_dynamic_item_sources_share_canonical_matching(world, match):
    actor = world.join("Actor")
    chosen = place(world, actor, tags="reward")
    chosen.sourceId = "original-source"
    other = place(world, actor, tags="other")
    item = place(
        world,
        actor,
        rules=[
            rule(
                [
                    dynamic(
                        "square",
                        match=match,
                        value="reward",
                        item=chosen.id,
                        source="original-source",
                    )
                ]
            )
        ],
    )
    asked = await start(world, actor, item)
    identities = {row.id for row in view(asked).rows}
    if match == "any":
        assert identities == {
            f"item:{chosen.id}",
            f"item:{other.id}",
            f"item:{item.id}",
        }
    else:
        assert identities == {f"item:{chosen.id}"}
    await reply(world, actor, item, asked, view(asked).back)


async def test_nearby_choices_use_nearest_occupied_point_and_three_dimensional_range(
    world,
):
    actor = world.join("Actor")
    item = place(
        world,
        actor,
        rules=[rule([dynamic("nearby_items", squares=3, match="tag", value="target")])],
    )
    footprint = place(world, actor, tags="target")
    footprint.x, footprint.endX = actor.x - 8, actor.x - 2
    upper = place(world, actor, tags="target")
    upper.z = actor.z + 4
    asked = await start(world, actor, item)
    assert [row.id for row in view(asked).rows] == [f"item:{footprint.id}"]
    await reply(world, actor, item, asked, view(asked).back)


@pytest.mark.parametrize("change", ["moved", "deleted", "filter"])
async def test_a_stale_offered_item_closes_the_question_and_stops_the_rule(
    world, change
):
    actor = world.join("Actor")
    item = place(
        world,
        actor,
        rules=[
            rule(
                [
                    dynamic("square", match="tag", value="target"),
                    say("must not run", "actor"),
                ]
            )
        ],
    )
    chosen = place(world, actor, tags="target")
    asked = await start(world, actor, item)
    if change == "moved":
        chosen.x += 1
    elif change == "deleted":
        world.server.item_service.remove_item(chosen.id)
    else:
        chosen.params["tags"] = "other"
    refused = await reply(world, actor, item, asked, view(asked).rows[0].action)
    assert not refused.ok and refused.close
    assert "no longer available" in refused.message
    assert actor.item_session is None and chat(world, actor) == []


async def test_contained_choices_use_author_authority_and_recheck_it_after_wait(world):
    author = world.join("Author")
    actor = world.join("Player", permissions={"item.use"})
    item = place(
        world, author, rules=[rule([dynamic("contained"), say("{result}", "actor")])]
    )
    child = place(world, author)
    child.parentItemId = item.id
    world.server.item_service.add_item(child)
    inaccessible = place(world, world.join("Other"))
    inaccessible.parentItemId = item.id
    world.server.item_service.add_item(inaccessible)
    # Remove administrative authority while retaining the author's own item rights.
    author.permissions.remove("item.edit.any")
    asked = await start(world, actor, item)
    assert [row.id for row in view(asked).rows] == [f"item:{child.id}"]
    assert f"inside {item.title}" in view(asked).rows[0].label
    ctx = context(world, actor)
    await reply(world, actor, item, asked, view(asked).rows[0].action)
    assert resolve_selection(ctx, "item") is child
    author.permissions.remove("item.edit.own")
    assert resolve_selection(ctx, "item") is None


async def test_online_and_nearby_users_are_visible_connections_with_distinct_labels(
    world,
):
    actor = world.join("Actor")
    first = world.join("Same name", username="first")
    second = world.join("Same name", username="second", x=actor.x + 5)
    world.join("Hidden", world_ready=False)
    item = place(
        world, actor, rules=[rule([dynamic("online_users"), say("{result}", "actor")])]
    )
    asked = await start(world, actor, item)
    rows = view(asked).rows
    assert {row.id for row in rows} == {f"user:{first.id}", f"user:{second.id}"}
    assert {row.label for row in rows} == {"Same name, first", "Same name, second"}
    ctx = context(world, actor)
    accepted = await reply(
        world,
        actor,
        item,
        asked,
        next(row.action for row in rows if row.id == f"user:{first.id}"),
    )
    assert accepted.ok and resolve_selection(ctx, "user") is first
    world.server.clients.pop(first.websocket)
    world.join("Replacement", user_id=first.user_id)
    assert resolve_selection(ctx, "user") is None

    item.params["rules"][0]["actions"][0]["args"]["choices_from"] = "nearby_users"
    item.params["rules"][0]["actions"][0]["args"]["squares"] = 3
    asked = await start(world, actor, item)
    assert f"user:{second.id}" not in {row.id for row in view(asked).rows}
    await reply(world, actor, item, asked, view(asked).back)


async def test_user_disconnect_before_answer_stops_without_substituting_replacement(
    world,
):
    actor = world.join("Actor")
    peer = world.join("Peer")
    item = place(
        world,
        actor,
        rules=[rule([dynamic("online_users"), say("must not run", "actor")])],
    )
    asked = await start(world, actor, item)
    world.server.clients.pop(peer.websocket)
    world.join("Peer", user_id=peer.user_id)
    refused = await reply(world, actor, item, asked, view(asked).rows[0].action)
    assert not refused.ok and refused.close and not chat(world, actor)


async def test_simultaneous_dynamic_questions_keep_each_persons_selection_local(world):
    owner = world.join("Owner")
    guest = world.join("Guest")
    item = place(
        world, owner, rules=[rule([dynamic("held"), say("{actor}: {result}", "actor")])]
    )
    first_item = place(world, owner)
    first_item.carrierId = owner.id
    second_item = place(world, guest)
    second_item.carrierId = guest.id
    first = await start(world, owner, item)
    first_ctx = context(world, owner)
    second = await start(world, guest, item)
    second_ctx = context(world, guest)
    await reply(world, guest, item, second, view(second).rows[0].action)
    await reply(world, owner, item, first, view(first).rows[0].action)
    assert first_ctx is not second_ctx
    assert resolve_selection(first_ctx, "item") is first_item
    assert resolve_selection(second_ctx, "item") is second_item
    assert first_ctx.answers == second_ctx.answers == 1
    assert "selection" not in item.ruleState


async def test_text_choose_and_ask_clear_typed_selection_for_each_firing(world):
    actor = world.join("Actor")
    world.join("Peer")
    item = place(
        world,
        actor,
        rules=[
            rule(
                [
                    dynamic("online_users"),
                    choose("Text", "yes, no"),
                    ask("Name"),
                    say("{result}", "actor"),
                ]
            )
        ],
    )
    first = await start(world, actor, item)
    ctx = context(world, actor)
    await reply(world, actor, item, first, view(first).rows[0].action)
    for _ in range(50):
        if (
            actor.id in world.server.item_runtime.rules.prompts._open
            and context(world, actor).selection is None
        ):
            break
        await asyncio.sleep(0)
    text = next(
        packet
        for packet in world.transport.packets_of_type(
            actor, ItemInteractionResultPacket
        )
        if packet.view and packet.view.title == "Text"
    )
    assert ctx.selection is None
    await reply(world, actor, item, text, view(text).rows[0].action)
    for _ in range(50):
        questions = [
            packet
            for packet in world.transport.packets_of_type(
                actor, ItemInteractionResultPacket
            )
            if packet.view and packet.view.title == "Name"
        ]
        if questions:
            break
        await asyncio.sleep(0)
    assert ctx.selection is None
    await reply(
        world, actor, item, questions[-1], view(questions[-1]).submit, "Accepted text"
    )
    assert chat(world, actor) == ["Accepted text"]


async def test_empty_choices_give_feedback_and_overflow_states_the_first_hundred_policy(
    world,
):
    actor = world.join("Actor")
    item = place(
        world, actor, rules=[rule([dynamic("held"), say("must not run", "actor")])]
    )
    await world.server.item_runtime.rules.run_rule(item, item.params["rules"][0], actor)
    assert chat(world, actor) == ["There are no eligible choices."]
    assert actor.item_session is None
    for _ in range(MAX_CHOICES + 1):
        held = place(world, actor)
        held.carrierId = actor.id
    asked = await start(world, actor, item)
    assert len(view(asked).rows) == MAX_CHOICES
    assert "Showing the first 100 choices." in view(asked).title
    await reply(world, actor, item, asked, view(asked).back)


@pytest.mark.parametrize("restriction", ["permission", "lock"])
async def test_an_issued_machine_preserves_scoped_choose_authority_but_rechecks_current_limits(
    world, restriction
):
    author = world.join("Author")
    actor = world.join("Player", permissions={"item.use"})
    author.permissions.remove("item.edit.any")
    source = place(
        world, author, rules=[rule([dynamic("contained"), say("{result}", "actor")])]
    )
    original_child = place(world, author)
    original_child.parentItemId = source.id
    world.server.item_service.add_item(original_child)
    dispenser = place(world, author, rules=[rule([create(source)])])
    await use(world, actor, dispenser)
    copied = next(
        item
        for item in world.server.item_service.find_carried_items(actor.id)
        if item.sourceId == source.id
    )
    [child] = world.server.item_service.children(copied.id)
    assert child.createdBy == actor.user_id
    asked = await start(world, actor, copied)
    assert [row.id for row in view(asked).rows] == [f"item:{child.id}"]
    ctx = context(world, actor)
    await reply(world, actor, copied, asked, view(asked).rows[0].action)
    assert resolve_selection(ctx, "item") is child
    if restriction == "permission":
        author.permissions.remove("item.edit.own")
    else:
        set_lock(child, "lockEdit", True, (actor.user_id, actor.nickname))
    assert resolve_selection(ctx, "item") is None


async def test_dynamic_playlist_order_survives_an_invalid_variable_and_is_independent(
    world,
):
    actor = world.join("Actor")
    library = world.server.sound_library
    playlist_id = library.save_playlist(
        None, "Chimes", ["builtin-roll", "builtin-clock"]
    )
    reference = f"sound:{playlist_id}"
    item = place(
        world,
        actor,
        emitSound=reference,
        ruleVariables=[{"name": "cue", "valueType": "text", "initial": reference}],
        rules=[
            rule(
                [
                    {
                        "kind": "play_sound",
                        "args": {
                            "sound": "{var:cue}",
                            "mode": "sequential",
                            "volume": 40,
                        },
                    },
                    {
                        "kind": "play_sound",
                        "args": {"sound": reference, "mode": "sequential"},
                    },
                ]
            )
        ],
    )
    runtime = world.server.item_runtime
    actor.rule_watch = item.id
    initial = runtime.sound_playback(item)
    await use(world, actor, item)
    item.ruleState.setdefault("vars", {})["cue"] = "https://example.org/other.mp3"
    await use(world, actor, item)
    assert any("not a sound library resource" in line for line in chat(world, actor))
    item.ruleState["vars"]["cue"] = reference
    await use(world, actor, item)
    sounds = world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert [packet.sound for packet in sounds] == [
        "/sounds/roll.ogg",
        "/sounds/roll.ogg",  # two independent first picks
        "/sounds/clock.ogg",  # only the static action can play
        "/sounds/clock.ogg",
        "/sounds/roll.ogg",  # dynamic resumes, static wraps
    ]
    assert sounds[0].gain == sounds[3].gain == 0.4
    assert runtime.sound_playback(item).sequence == initial.sequence


async def test_dynamic_playlist_switch_restarts_even_for_identical_members(world):
    actor = world.join("Actor")
    library = world.server.sound_library
    members = ["builtin-roll", "builtin-clock"]
    first = library.save_playlist(None, "First", members)
    second = library.save_playlist(None, "Second", members)
    action = {
        "kind": "play_sound",
        "args": {"sound": "{var:cue}", "mode": "sequential"},
    }
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "cue", "valueType": "text", "initial": "First"}],
        rules=[rule([action])],
    )
    for value in ("First", f"sound:{second}", "FIRST", f"sound:{first}"):
        item.ruleState.setdefault("vars", {})["cue"] = value
        await use(world, actor, item)
    sounds = world.transport.packets_of_type(actor, ItemUseSoundPacket)
    assert [packet.sound for packet in sounds] == [
        "/sounds/roll.ogg",
        "/sounds/roll.ogg",
        "/sounds/roll.ogg",
        "/sounds/clock.ogg",
    ]
