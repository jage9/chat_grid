"""Composition contracts shared by runtime-enabled item packages."""

from types import SimpleNamespace

import pytest

from app.items.capabilities import ItemCapability
from app.items.types.plugin_helpers import build_item_module


def build(*capabilities, **overrides):
    definition = SimpleNamespace(DEFAULT_PARAMS={}, **overrides)
    return build_item_module(
        definition,
        validate_update=lambda item, values: values,
        use_item=lambda *args: None,
        include_emit_controls=False,
        capabilities=capabilities,
    )


def test_multiple_capabilities_preserve_overrides_and_normalize_in_order():
    text = ItemCapability(
        "text",
        {"text": ""},
        {"text": {"label": "Text", "visibleWhen": {"enabled": True}}},
        ("text",),
        lambda item, values: {"text": values["text"].strip()},
    )
    enabled = ItemCapability("enabled", {"enabled": True}, editable=("enabled",))
    module = build(text, enabled, PROPERTY_METADATA={"text": {"label": "Message"}})
    assert module.DEFAULT_PARAMS == {"text": "", "enabled": True}
    assert module.EDITABLE_PROPERTIES == ("text", "enabled")
    assert module.PROPERTY_METADATA["text"] == {
        "label": "Message",
        "visibleWhen": {"enabled": True},
    }
    assert module.validate_update(None, {"text": " hello "}) == {"text": "hello"}


def test_capability_defaults_are_not_shared_between_modules():
    capability = ItemCapability("playlist", {"tracks": []})
    first, second = build(capability), build(capability)
    first.DEFAULT_PARAMS["tracks"].append("one")
    assert second.DEFAULT_PARAMS["tracks"] == []
    assert capability.defaults["tracks"] == []


def test_conflicting_capabilities_fail_at_registration():
    with pytest.raises(ValueError, match="owned by both"):
        build(ItemCapability("a", {"value": 1}), ItemCapability("b", {"value": 2}))
    with pytest.raises(ValueError, match="duplicate"):
        build(ItemCapability("a"), ItemCapability("a"))


def test_validator_cannot_write_another_capability_field():
    module = build(
        ItemCapability("a", {"a": 0}, validate=lambda item, values: {"b": 2})
    )
    with pytest.raises(ValueError, match="unowned"):
        module.validate_update(None, {})


def test_capabilities_supply_actions_with_explicit_type_override():
    """A new item combines text action and emission without a core dispatch case."""
    from app.items.types.plugin_helpers import build_item_module

    from app.item_types import ItemUseResult

    def use(item, nickname, format_time):
        return ItemUseResult(item.params["message"], "")

    message = ItemCapability(
        "message",
        {"message": "Welcome"},
        editable=("message",),
        metadata={"message": {"visibleWhen": {"enabled": True}}},
        actions={"use_item": use},
    )
    module = build_item_module(
        SimpleNamespace(),
        validate_update=lambda item, values: values,
        capabilities=(message,),
    )
    assert module.COMPOSED_CAPABILITIES == ("audio_emission", "message")
    assert (
        module.use_item(
            SimpleNamespace(params=module.DEFAULT_PARAMS), "user", None
        ).self_message
        == "Welcome"
    )
    assert "emitRange" in module.EDITABLE_PROPERTIES
    custom = build(message)
    assert custom.use_item is not use
    with pytest.raises(ValueError, match="conflicting capability action"):
        build(message, ItemCapability("other", actions={"use_item": use}))


def test_documented_sample_composes_real_message_and_emitter(monkeypatch):
    import importlib
    import sys
    from pathlib import Path
    from types import ModuleType

    name = "app.items.types.counter"
    package = ModuleType(name)
    package.__path__ = [
        str(Path(__file__).parents[2] / "docs/examples/item-type-sample")
    ]
    monkeypatch.setitem(sys.modules, name, package)
    try:
        module = importlib.import_module(name + ".plugin").ITEM_TYPE_PLUGIN["module"]
        item = SimpleNamespace(params=module.DEFAULT_PARAMS, title="Counter")
        assert module.COMPOSED_CAPABILITIES == ("audio_emission", "message")
        assert (
            module.secondary_use_item(item, "Reader", None).self_message
            == "Counter ready."
        )
        assert module.use_item(item, "Reader", None).updated_params["value"] == 1
        assert (
            module.validate_update(item, {**item.params, "message": " Hello "})[
                "message"
            ]
            == "Hello"
        )
    finally:
        for key in tuple(sys.modules):
            if key.startswith(name + "."):
                monkeypatch.delitem(sys.modules, key)
