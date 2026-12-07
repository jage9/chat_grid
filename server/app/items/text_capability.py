"""Bounded authored text and private read actions with explicit content policies."""

from dataclasses import dataclass

from .capabilities import CapabilityActions, ItemCapability, Metadata
from ..item_types import ItemUseResult
from ..protocol_models.items import WorldItem


@dataclass(frozen=True)
class TextPolicy:
    """Validate stored or submitted content without changing a domain's wording."""

    maximum: int
    type_error: str
    length_error: str
    empty_error: str | None = None
    strip: bool = False

    def validate(self, value: object) -> str:
        """Check the original length before optional whitespace normalization."""
        if not isinstance(value, str):
            raise ValueError(self.type_error)
        if self.empty_error is not None and not value.strip():
            raise ValueError(self.empty_error)
        if len(value) > self.maximum:
            raise ValueError(self.length_error)
        return value.strip() if self.strip else value


def text_capability(
    key: str,
    policy: TextPolicy,
    *,
    metadata: Metadata | None = None,
    blank_readout: str | None = None,
) -> ItemCapability:
    """Own one editable text field, optionally supplying its private read action."""
    if policy.maximum < 0:
        raise ValueError("Text limits must be nonnegative.")

    def validate(item: WorldItem, params: dict) -> dict:
        return {key: policy.validate(params.get(key, item.params.get(key, "")))}

    def read(item: WorldItem, nickname: str) -> ItemUseResult:
        return ItemUseResult(str(item.params.get(key, "")) or blank_readout or "", "")

    return ItemCapability(
        name=f"text:{key}",
        params=(key,),
        defaults={key: ""},
        metadata=metadata or {key: {"valueType": "text", "maxLength": policy.maximum}},
        editable=(key,),
        validate=validate,
        actions=CapabilityActions(use_item=read if blank_readout is not None else None),
    )
