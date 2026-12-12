"""The welcome catalog and permission updates use the same builder categories."""

from app.builder_catalog import builder_menu


def test_builder_menu_selects_categories_in_canonical_order():
    assert builder_menu(set()) == []
    assert [r["id"] for r in builder_menu({"world.platform.edit"})] == [
        "platform",
        "worldIssues",
    ]
    for permission in ("world.checkpoint.capture", "world.checkpoint.view"):
        assert [r["id"] for r in builder_menu({permission})] == ["checkpoints"]
        for edit in ("world.platform.edit", "world.structure.edit"):
            assert builder_menu({permission, edit})[-1]["id"] == "checkpoints"
    assert [r["id"] for r in builder_menu({"world.structure.edit"})] == [
        "wall",
        "ambiance",
        "region",
        "channel",
        "travelator",
        "incline",
        "elevator",
        "worldIssues",
    ]
