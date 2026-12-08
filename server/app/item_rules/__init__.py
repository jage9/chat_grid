"""Item rules: "when this happens, if these conditions hold, do these actions".

Rules are data stored in item params. Each trigger, condition and action kind
is a `RuleKind` record in `item_rules.kinds`, whose field metadata drives both
validation and the editor. `RuleEngine` runs rules on the server only.
"""
