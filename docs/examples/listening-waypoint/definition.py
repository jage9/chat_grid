"""Builder identity and public grants for the optional listening waypoint."""

from ....item_rules.model import validate_rules, validate_variables

LABEL = "listening waypoint"
TOOLTIP = "Travel to a destination or check the current track of a nearby linked item."
DEFAULT_TITLE = "Listening waypoint"
CAPABILITIES = ("usable", "editable", "deletable")
EDITABLE_PROPERTIES = ("title",)
# Its primary use travels through the ordinary Teleport rule action.
DEFAULT_PARAMS: dict = {
    "ruleVariables": validate_variables(
        [
            {
                "name": "destination",
                "valueType": "text",
                "initial": "0, 0, 0",
                "shown": True,
            }
        ]
    ),
    "rules": validate_rules(
        [
            {
                "id": "travel",
                "when": {"kind": "used"},
                "actions": [
                    {
                        "kind": "teleport",
                        "args": {"destination": "{var:destination}", "style": "travel"},
                    }
                ],
                "authorId": "preset",
            }
        ]
    ),
}
USE_SOUND = EMIT_SOUND = None
USE_COOLDOWN_MS = 1000
EMIT_RANGE = 5
DIRECTIONAL = False
