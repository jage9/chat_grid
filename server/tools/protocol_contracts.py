"""Exhaustive packet-model samples for cross-language wire contract checks."""

from __future__ import annotations

from typing import Any, get_args
from collections import Counter
from copy import deepcopy
from pydantic import BaseModel
import argparse
import json
import secrets
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from app.protocol_models.catalog import wire_models
from app.items.runtime_packets import RuntimePacketRegistry
from tools.wire_json import rows_json, schemas_json

# These are internal inputs to the chat intent handler, never outbound packets.
INTERNAL_MODELS = {"ChatMessagePacket", "PrivateMessagePacket"}


def packet_models(
    request_models: dict[str, type[BaseModel]] | None = None,
) -> dict[str, dict[str, type[BaseModel]]]:
    """Discover every declared request and response, rejecting duplicate ownership."""
    requests = named_requests(request_models or RuntimePacketRegistry().models)
    responses: dict[str, type[BaseModel]] = {
        name: model
        for name, model in wire_models().items()
        if model not in requests.values()
        and name not in INTERNAL_MODELS
        and "type" in model.model_fields
        and get_args(model.model_fields["type"].annotation)
    }
    return {"request": requests, "response": responses}


def named_requests(
    request_models: dict[str, type[BaseModel]],
) -> dict[str, type[BaseModel]]:
    """Package-local class names may repeat; registered discriminators remain unique."""
    counts = Counter(model.__name__ for model in request_models.values())
    return {
        model.__name__
        + ("_" + kind.encode().hex() if counts[model.__name__] > 1 else ""): model
        for kind, model in sorted(request_models.items())
    }


def specimen(
    schema: dict,
    definitions: dict,
    populated: bool,
    path: tuple[str, ...] = (),
    boundary: str | None = None,
) -> Any:
    """Build deterministic JSON values, subsequently validated by the real model."""
    if "$ref" in schema:
        return specimen(
            definitions[schema["$ref"].rsplit("/", 1)[1]],
            definitions,
            populated,
            path,
            boundary,
        )
    if "const" in schema:
        return schema["const"]
    if "enum" in schema:
        return schema["enum"][0]
    if "oneOf" in schema:
        return specimen(schema["oneOf"][0], definitions, populated, path, boundary)
    if "anyOf" in schema:
        branch = next(
            (part for part in schema["anyOf"] if part.get("type") != "null"),
            schema["anyOf"][0],
        )
        return specimen(branch, definitions, populated, path, boundary)
    if not populated and "default" in schema:
        return schema["default"]
    if "examples" in schema:
        # A model's example supplies fields its cross-field rules constrain.
        generated = specimen(
            {key: value for key, value in schema.items() if key != "examples"},
            definitions,
            populated,
            path,
            boundary,
        )
        return {**generated, **schema["examples"][0]}
    kind = schema.get("type")
    if kind == "object":
        properties = schema.get("properties", {})
        result = {
            name: specimen(field, definitions, populated, (*path, name), boundary)
            for name, field in properties.items()
            if populated or name in schema.get("required", [])
        }
        if (
            not properties
            and isinstance(schema.get("additionalProperties"), dict)
            and populated
        ):
            result["example"] = specimen(
                schema["additionalProperties"],
                definitions,
                populated,
                (*path, "example"),
                boundary,
            )
        return result
    if kind == "array" and "prefixItems" in schema:
        return [
            specimen(part, definitions, populated, (*path, str(index)), boundary)
            for index, part in enumerate(schema["prefixItems"])
        ]
    if kind == "array":
        count = max(schema.get("minItems", 0), 1 if populated else 0)
        return [
            specimen(
                schema.get("items", {}),
                definitions,
                populated,
                (*path, str(index)),
                boundary,
            )
            for index in range(count)
        ]
    if kind in {"integer", "number"}:
        if boundary in schema:
            return schema[boundary]
        value = max(1, schema.get("minimum", 1), schema.get("exclusiveMinimum", 0) + 1)
        return min(
            value,
            schema.get("maximum", value),
            schema.get("exclusiveMaximum", value + 1) - 1,
        )
    if kind == "boolean":
        return True
    if kind == "null":
        return None
    if kind == "string":
        name = path[-1] if path else ""
        if "url" in name.lower():
            return "https://example.test/audio"
        return "x" * max(1, schema.get("minLength", 1))
    return "example"


def enum_variants(schema: dict, definitions: dict, full: Any) -> list[tuple[str, Any]]:
    """Exercise every declared enum alternative; additions must reach the browser decoder."""
    mutations: list[tuple[tuple[str | int, ...], Any]] = []

    def visit(part: dict, value: Any, path: tuple[str | int, ...]) -> None:
        if "$ref" in part:
            visit(definitions[part["$ref"].rsplit("/", 1)[1]], value, path)
        elif "anyOf" in part:
            for branch in part["anyOf"]:
                if branch.get("type") != "null":
                    visit(branch, value, path)
        elif "enum" in part:
            mutations.extend(
                (path, alternative)
                for alternative in part["enum"]
                if alternative != value
            )
        elif isinstance(value, dict):
            for key, entry in value.items():
                child = part.get("properties", {}).get(
                    key, part.get("additionalProperties", {})
                )
                if isinstance(child, dict):
                    visit(child, entry, (*path, key))
        elif isinstance(value, list):
            for index, entry in enumerate(value):
                visit(part.get("items", {}), entry, (*path, index))

    visit(schema, full, ())
    variants = []
    for path, value in mutations:
        packet = deepcopy(full)
        parent = packet
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = value
        variants.append(("enum:" + ".".join(map(str, path)) + "=" + str(value), packet))
    return variants


def stable_wire_defaults(packet: BaseModel, raw: dict) -> dict:
    """Canonicalize generated runtime IDs while retaining supplied identities.

    Real playback instances still receive unique IDs. Contract specimens with an
    omitted identity factory need a stable value so freshness checks measure schema
    changes rather than instance allocation; supplied request/correlation values stay exact.
    """
    from uuid import UUID
    from app.protocol_models.audio import WorldSoundEvent

    wire = packet.model_dump(mode="json", exclude_none=True)
    if isinstance(packet, WorldSoundEvent) and "playbackId" not in raw:
        wire["playbackId"] = "1"
    for name, field in type(packet).model_fields.items():
        if name in raw or field.default_factory is None:
            continue
        value = getattr(packet, name)
        if not isinstance(value, str):
            continue
        try:
            identity = UUID(value)
        except ValueError:
            continue
        if identity.version is not None:
            fixed = UUID(int=0, version=identity.version)
            key = field.serialization_alias or field.alias or name
            wire[key] = str(fixed) if "-" in value else fixed.hex
    return wire


def serialized_cases(
    request_models: dict[str, type[BaseModel]] | None = None,
) -> list[dict]:
    """Serialize both omitted-default and populated-field variants of every packet."""
    cases = []
    for direction, registered in packet_models(request_models).items():
        for name, model in sorted(registered.items()):
            schema = model.model_json_schema()
            seen: set[str] = set()
            full = specimen(schema, schema.get("$defs", {}), True)
            variants = [
                ("minimal", specimen(schema, schema.get("$defs", {}), False)),
                ("populated", full),
            ]
            variants.extend(
                (
                    boundary,
                    specimen(schema, schema.get("$defs", {}), True, boundary=boundary),
                )
                for boundary in ("minimum", "maximum")
            )
            variants.extend(enum_variants(schema, schema.get("$defs", {}), full))
            for variant, raw in variants:
                try:
                    packet = model.model_validate(raw)
                except Exception as error:
                    raise ValueError(f"{name} {variant}: {error}") from error
                wire = stable_wire_defaults(packet, raw)
                key = json.dumps(wire, sort_keys=True)
                if variant not in {"minimal", "populated"} and key in seen:
                    continue
                seen.add(key)
                cases.append(
                    {
                        "model": name,
                        "direction": direction,
                        "variant": variant,
                        "packet": wire,
                    }
                )
    return cases


def typescript(schema: dict, references: dict[str, str]) -> str:
    """Translate structural JSON Schema; numeric/text constraints remain server rules."""
    if "$ref" in schema:
        return references[schema["$ref"].rsplit("/", 1)[1]]
    if "const" in schema:
        return json.dumps(schema["const"])
    if "enum" in schema:
        return " | ".join(json.dumps(value) for value in schema["enum"])
    if "anyOf" in schema or "oneOf" in schema:
        return (
            "("
            + " | ".join(
                typescript(part, references)
                for part in schema.get("anyOf", schema.get("oneOf", []))
            )
            + ")"
        )
    if "allOf" in schema:
        return (
            "("
            + " & ".join(typescript(part, references) for part in schema["allOf"])
            + ")"
        )
    kind = schema.get("type")
    if kind == "object":
        properties = schema.get("properties", {})
        if properties:
            required = schema.get("required", [])
            return (
                "{ "
                + "; ".join(
                    json.dumps(key)
                    + ("" if key in required or key == "type" else "?")
                    + ": "
                    + typescript(value, references)
                    for key, value in properties.items()
                )
                + " }"
            )
        additional = schema.get("additionalProperties", {})
        value = (
            typescript(additional, references)
            if isinstance(additional, dict)
            else "unknown"
        )
        return "Record<string, " + value + ">"
    if kind == "array":
        if "prefixItems" in schema:
            return (
                "["
                + ", ".join(
                    typescript(part, references) for part in schema["prefixItems"]
                )
                + "]"
            )
        return "Array<" + typescript(schema.get("items", {}), references) + ">"
    return {
        "integer": "number",
        "number": "number",
        "string": "string",
        "boolean": "boolean",
        "null": "null",
    }.get(kind if isinstance(kind, str) else "", "unknown")


def request_types(request_models: dict[str, type[BaseModel]]) -> str:
    """Generate every installed request, including packages, from the live registry."""
    lines = [
        "// Generated by python -m tools.protocol_contracts --write. Do not edit.",
        "",
    ]
    names = []
    for name, model in sorted(named_requests(request_models).items()):
        names.append(name)
        schema = model.model_json_schema()
        definitions = schema.get("$defs", {})
        references = {key: f"{name}_{key}" for key in definitions}
        for key, definition in definitions.items():
            lines.append(
                f"type {references[key]} = {typescript(definition, references)};"
            )
        lines.append(f"export type {name} = {typescript(schema, references)};")
    lines.extend(["", "export type OutgoingMessage = " + " | ".join(names) + ";", ""])
    return "\n".join(lines)


def artifacts(request_models: dict[str, type[BaseModel]]) -> dict[str, str]:
    """Return deterministic source and wire fixtures; CI checks these without rewriting."""
    cases = serialized_cases(request_models)
    responses = [case for case in cases if case["direction"] == "response"]
    return {
        "client/src/network/generated/requests.ts": request_types(request_models),
        "client/src/network/generated/requestSchemas.json": schemas_json(
            {
                kind: model.model_json_schema()
                for kind, model in sorted(request_models.items())
            }
        ),
        "client/src/network/fixtures/requestExamples.json": rows_json(
            [case for case in cases if case["direction"] == "request"]
        ),
        "client/src/network/fixtures/wireContracts.json": rows_json(responses),
    }


def main() -> None:
    """Generate installed contracts using idle production runtime discovery."""
    from app.delivery import RecordingTransport
    from app.server import SignalingServer
    from tools.session_contracts import serialized_session

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="Update committed artifacts instead of checking them",
    )
    options = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    with TemporaryDirectory() as temporary:
        transport = RecordingTransport()
        server = SignalingServer(
            "127.0.0.1",
            8765,
            None,
            None,
            transport=transport,
            auth_db_path=Path(temporary) / "contracts.db",
            auth_token_hash_secret=secrets.token_hex(32),
        )
        try:
            generated = artifacts(server.item_runtime.packet_schemas.models)
            generated["client/src/network/fixtures/sessionContracts.json"] = (
                asyncio.run(serialized_session(server, transport))
            )
        finally:
            server.auth_service.close()
    stale = []
    for name, content in generated.items():
        target = root / name
        if options.write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        elif not target.exists() or target.read_text(encoding="utf-8") != content:
            stale.append(name)
    if stale:
        parser.exit(
            1,
            "Stale protocol artifacts: "
            + ", ".join(stale)
            + ". Run python -m tools.protocol_contracts --write.\n",
        )


if __name__ == "__main__":
    main()
