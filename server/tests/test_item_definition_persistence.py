"""Persistence and indexing for linked item definitions."""

from app.item_definitions import ItemDefinition
from app.item_service import ItemService


def test_linked_definitions_roundtrip_and_prune_after_detach(world):
    source = world.server.item_service.default_item(world.join("Builder"), "widget")
    source.copyMode = "linked"
    definition = ItemDefinition.from_item(source)
    service = ItemService()
    service.attach_definition(source, definition)
    service.add_item(source)

    [record] = service.dump_state()["items"]
    assert "type" not in record and "title" not in record
    assert record["definitionId"] == definition.id
    assert service.definition_members[definition.id][source.id] is source

    restored = ItemService()
    restored.restore_state(service.dump_state())
    [copy] = list(restored.items.values())
    assert copy.definitionId == definition.id
    assert copy.definitionRevision == definition.revision
    assert copy.title == definition.title
    assert restored.definition_members[definition.id][copy.id] is copy

    restored.detach_definition(copy)
    assert copy.definitionId is None
    assert copy.copyMode == "independent"
    assert not restored.definitions
    assert not restored.definition_members
