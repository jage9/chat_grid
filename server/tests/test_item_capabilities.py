"""Concrete capability reuse, deterministic ownership and authored overrides."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.item_types import ItemUseResult
from app.items.capabilities import ItemCapability, CapabilityActions
from app.items.emitter_capability import emitter_capability
from app.items.registry import ITEM_MODULES
from app.items.switch_capability import quiet_use, switch_capability, toggle_enabled
from app.items.text_capability import TextPolicy, text_capability
from app.items.interaction_capability import interaction_capability
from app.items.types.plugin_helpers import build_item_module
from app.item_types import ItemInteractionResult
from app.item_type_handlers import ITEM_TYPE_HANDLERS
from app.item_editor import inspect_fields
from app.item_geometry import item_on_elevation, list_item_point
from app.models import ItemInteractionView


def definition(**values):
    return SimpleNamespace(
        **{
            "DEFAULT_PARAMS": {},
            "PARAM_KEYS": (),
            "EDITABLE_PROPERTIES": ("title",),
            "PROPERTY_METADATA": {},
            "CAPABILITIES": ("usable",),
            **values,
        }
    )


def unique_use(item, nickname):
    return ItemUseResult("Unique action.", "")


def own_params(item, values):
    return {"unique": values.get("unique", "value")}


def test_hydration_is_ordered_and_failure_preserves_live_item_and_input(
    world, monkeypatch
):
    service = world.server.item_service
    item = service.default_item(world.join("Builder"), "whiteboard")
    service.add_item(item)
    raw = service.dump_state()
    raw[0]["params"]["nested"] = {"seen": []}
    before = deepcopy(raw)
    calls = []

    def restore(capability):
        def apply(candidate, saved, geometry):
            assert geometry is service.geometry
            calls.append(capability)
            candidate.params["nested"]["seen"].append(capability)
            assert saved["nested"] == {"seen": []}
            with pytest.raises(TypeError):
                saved["new"] = 0
            if capability == "authored":
                raise ValueError("invalid staged item")

        return apply

    module = build_item_module(
        definition(),
        validate_update=own_params,
        use_item=unique_use,
        capabilities=tuple(
            ItemCapability(name, hydrate=restore(name)) for name in ("first", "second")
        ),
        hydrate=restore("authored"),
    )
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "whiteboard",
        replace(ITEM_TYPE_HANDLERS["whiteboard"], hydrate=module.hydrate),
    )
    with pytest.raises(ValueError, match="invalid staged item"):
        service.restore_state(raw)
    assert calls == ["first", "second", "authored"] and raw == before
    assert service.items[item.id] is item and "nested" not in item.params


def test_declared_shape_and_inspection_work_for_another_package(world, monkeypatch):
    item = world.server.item_service.default_item(world.join("Builder"), "whiteboard")
    item.endX = item.x + 2
    item.params.update(firstReadout="first", lastReadout="last", floorZs=[999])
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "whiteboard",
        replace(
            ITEM_TYPE_HANDLERS["whiteboard"],
            variable_bounds=True,
            occupied_elevations=lambda item: (0, 40),
            inspect_properties=("lastReadout", "firstReadout"),
        ),
    )
    assert item_on_elevation(item, 40) and not item_on_elevation(item, 999)
    assert list_item_point(item, item.x + 4, item.y, 38) == (item.x + 2, item.y, 40)
    rows = [row["id"] for row in inspect_fields(item, {})]
    assert rows.index("lastReadout") < rows.index("firstReadout")


def test_restored_shaft_placement_precedes_generic_carrier_recovery(world):
    service = world.server.item_service
    item = service.default_item(world.join("Builder"), "elevator")
    service.add_item(item)
    raw = service.dump_state()
    raw[0]["carrierId"] = "legacy-carrier"
    raw[0]["params"].update(floorZs=[-5, 0], state="moving", currentZ=4)
    service.restore_state(raw)
    restored = service.items[item.id]
    assert restored.z == -5 and restored.params["currentZ"] == 0
    assert restored.carrierId == "legacy-carrier" and restored.params["state"] == "idle"


def test_existing_items_share_actual_switch_action_and_emitter_validation(world):
    widget, radio = ITEM_MODULES["widget"], ITEM_MODULES["radio_station"]
    # A widget switches through its starting rule; a radio switches itself.
    assert widget.use_item is quiet_use and radio.use_item is toggle_enabled
    assert widget.COMPOSED_CAPABILITIES == ("switch", "rules", "use_text", "emitter")
    assert radio.COMPOSED_CAPABILITIES == (
        "switch",
        "playback",
        "timed",
        "rules",
        "use_text",
    )
    actor = world.join("Builder")
    radio_use = radio.use_item(
        world.server.item_service.default_item(actor, "radio_station"), actor.nickname
    )
    assert radio_use.result_text == "off"
    assert radio_use.updated_params["enabled"] is False
    widget_item = world.server.item_service.default_item(actor, "widget")
    radio_item = world.server.item_service.default_item(actor, "radio_station")
    assert (
        widget.validate_update(
            widget_item, {**widget_item.params, "enabled": "invalid"}
        )["enabled"]
        is True
    )
    with pytest.raises(ValueError, match="enabled"):
        radio.validate_update(radio_item, {**radio_item.params, "enabled": "invalid"})


def test_multiple_capabilities_keep_unique_behavior_fields_and_permissions(world):
    authored = definition()
    authored.DEFAULT_PARAMS = {"unique": "original", "enabled": False}
    authored.PARAM_KEYS = ("unique",)
    authored.EDITABLE_PROPERTIES = ("unique", "enabled")
    authored.PROPERTY_METADATA = {
        "enabled": {"valueType": "boolean", "tooltip": "Authored switch help."}
    }
    module = build_item_module(
        authored,
        capabilities=(emitter_capability(authored), switch_capability()),
        validate_update=own_params,
        use_item=unique_use,
        override_actions=("use_item",),
    )
    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    item.params = deepcopy(module.DEFAULT_PARAMS)
    normalized = module.validate_update(
        item, {**item.params, "unique": "accepted", "enabled": "off", "emitRange": 12}
    )
    assert normalized["unique"] == "accepted" and normalized["enabled"] is False
    assert normalized["emitRange"] == 12
    assert module.use_item(item, "Builder").self_message == "Unique action."
    assert module.EDITABLE_PROPERTIES[:2] == ("unique", "enabled")
    assert module.CAPABILITIES == ("usable",)
    assert module.PROPERTY_METADATA["enabled"]["tooltip"] == "Authored switch help."


def test_capability_defaults_and_metadata_are_not_shared_between_types():
    capability = ItemCapability(
        "effects",
        params=("effects",),
        defaults={"effects": []},
        metadata={
            "effects": {"valueType": "effects", "visibleWhen": {"enabled": True}}
        },
    )
    one = build_item_module(
        definition(),
        capabilities=(capability,),
        validate_update=own_params,
        use_item=unique_use,
    )
    two = build_item_module(
        definition(),
        capabilities=(capability,),
        validate_update=own_params,
        use_item=unique_use,
    )
    one.DEFAULT_PARAMS["effects"].append({"effect": "reverb", "value": 40})
    one.PROPERTY_METADATA["effects"]["visibleWhen"]["enabled"] = False
    assert two.DEFAULT_PARAMS["effects"] == [] and capability.defaults["effects"] == []
    assert two.PROPERTY_METADATA["effects"]["visibleWhen"] == {"enabled": True}


@pytest.mark.parametrize(
    "capabilities,match",
    [
        ((ItemCapability("same"), ItemCapability("same")), "Duplicate"),
        (
            (
                ItemCapability("first", params=("value",)),
                ItemCapability("second", defaults={"value": 1}),
            ),
            "owned by both",
        ),
        (
            (
                ItemCapability("first", actions=CapabilityActions(use_item=unique_use)),
                ItemCapability(
                    "second", actions=CapabilityActions(use_item=unique_use)
                ),
            ),
            "Conflicting capability action",
        ),
        ((ItemCapability("duplicate", params=("value", "value")),), "Duplicate fields"),
    ],
)
def test_ambiguous_capability_ownership_is_rejected(capabilities, match):
    with pytest.raises(ValueError, match=match):
        build_item_module(
            definition(),
            capabilities=capabilities,
            validate_update=own_params,
            use_item=unique_use,
        )


def test_authored_action_override_must_be_explicit_and_valid():
    capability = switch_capability()
    with pytest.raises(ValueError, match="explicit authored override"):
        build_item_module(
            definition(),
            capabilities=(capability,),
            validate_update=own_params,
            use_item=unique_use,
        )
    with pytest.raises(ValueError, match="unique, provided"):
        build_item_module(
            definition(),
            capabilities=(capability,),
            validate_update=own_params,
            use_item=unique_use,
            override_actions=("interact",),
        )
    with pytest.raises(TypeError, match="signature"):
        build_item_module(
            definition(),
            capabilities=(capability,),
            validate_update=own_params,
            use_item=lambda: None,
            override_actions=("use_item",),
        )


def test_validators_and_metadata_adapters_cannot_claim_other_fields(world):
    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    capability = ItemCapability(
        "bad", params=("owned",), validate=lambda item, values: {"other": 1}
    )
    module = build_item_module(
        definition(),
        capabilities=(capability,),
        validate_update=own_params,
        use_item=unique_use,
    )
    with pytest.raises(ValueError, match="unowned state"):
        module.validate_update(item, {})
    with pytest.raises(ValueError, match="unowned metadata"):
        build_item_module(
            definition(),
            capabilities=(
                ItemCapability(
                    "bad", configure_metadata=lambda metadata: {"other": {}}
                ),
            ),
            validate_update=own_params,
            use_item=unique_use,
        )


def test_emitter_profiles_preserve_conditional_controls_and_type_ranges(world):
    actor = world.join("Builder")
    piano = world.server.item_service.default_item(actor, "piano")
    with pytest.raises(ValueError, match="5 and 20"):
        ITEM_MODULES["piano"].validate_update(piano, {**piano.params, "emitRange": 4})
    for kind in ("piano", "widget"):
        metadata = ITEM_MODULES[kind].PROPERTY_METADATA
        assert "emitSound" not in metadata["emitRange"].get("visibleWhen", {})
        assert metadata["emitVolume"]["visibleWhen"]["emitSound"] == "!"
        assert metadata["facing"]["visibleWhen"] == {
            "directional": True,
            "emitSound": "!",
        }
    radio = ITEM_MODULES["radio_station"]
    assert radio.DEFAULT_PARAMS["emitVolume"] == 50
    assert radio.PROPERTY_METADATA["emitRange"]["range"] == {
        "min": 5,
        "max": 20,
        "step": 1,
    }
    assert "emitSoundSpeed" not in radio.EDITABLE_PROPERTIES


def test_text_capability_supplies_a_complete_validated_private_reader(world):
    module = build_item_module(
        definition(),
        capabilities=(
            text_capability(
                "note",
                TextPolicy(4, "Must be text.", "Too long."),
                blank_readout="Nothing written.",
            ),
        ),
    )
    item = world.server.item_service.default_item(world.join("Reader"), "whiteboard")
    item.params = module.DEFAULT_PARAMS.copy()
    assert module.use_item(item, "Reader").self_message == "Nothing written."
    item.params = module.validate_update(item, {"note": "  x ", "unknown": True})
    read = module.use_item(item, "Reader")
    assert item.params == {"note": "  x "}
    assert read.self_message == "  x " and not read.others_message
    with pytest.raises(ValueError, match="Too long"):
        module.validate_update(item, {"note": "12345"})
    with pytest.raises(ValueError, match="Must be text"):
        module.validate_update(item, {"note": 5})


def test_shared_interaction_entries_select_explicit_actions_and_keep_context(world):
    seen = []

    def interact(item, action, value):
        seen.append((item.id, action.id, action.data, value))
        return ItemInteractionResult(
            ItemInteractionView(
                id=action.id,
                kind="list",
                title=item.title,
                message="Private view.",
            )
        )

    module = build_item_module(
        definition(),
        capabilities=(
            interaction_capability(interact, primary="read", secondary="write"),
        ),
        validate_update=own_params,
    )
    item = world.server.item_service.default_item(world.join("Reader"), "whiteboard")
    for callback, expected in (
        (module.use_item, "read"),
        (module.secondary_use_item, "write"),
    ):
        result = callback(item, "Reader")
        assert seen[-1] == (item.id, expected, {}, None)
        assert result.interaction.id == expected
        assert (
            not result.self_message
            and not result.others_message
            and not result.play_use_sound
        )


def test_missing_all_validation_is_rejected_even_when_a_capability_has_an_action():
    with pytest.raises(ValueError, match="validation"):
        build_item_module(
            definition(),
            capabilities=(
                ItemCapability(
                    "action", actions=CapabilityActions(use_item=unique_use)
                ),
            ),
        )
