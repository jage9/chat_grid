"""Builder identity and public grants for the optional listening waypoint."""

LABEL = "listening waypoint"
TOOLTIP = "Travel to a destination or check the current track of a nearby linked item."
DEFAULT_TITLE = "Listening waypoint"
CAPABILITIES = ("usable", "editable", "deletable")
EDITABLE_PROPERTIES = ("title",)
USE_SOUND = EMIT_SOUND = None
USE_COOLDOWN_MS = 1000
EMIT_RANGE = 5
DIRECTIONAL = False
