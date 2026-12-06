# Audio, runtime and authoring refactor review

This change starts from main at `a20708fb`, after the merged voice work (#213) and
public HTTP sound links (#217). It does not duplicate those changes. Release:
`0.2.37`. Changelog content and deployment-local configuration are unchanged.

| Issue | Main implementation |
| --- | --- |
| #218 | Shared source renderer, context-scoped source/listener ownership, separate asset/timeline identities, decoded asset sharing, bounded diagnostics; migration of voice, samples, emitters, radio, ambiance, instruments, elevator and movement loops. |
| #219 | Server world/voice/transient transmission projections, cached/range-bounded paths and per-recipient sound plans; browser acoustic decisions retired. |
| #220 | Typed package runtime registration, lifecycle, packet ownership, use/projection/update hooks and add/duplicate preparation. |
| #221 | Persisted platform/region effect chains, current permission/revision checks, authoritative membership and the agreed processing/overlap policy. |
| #222 | Ordered committed events, membership transitions and owner-scoped scheduling/cancellation used by live world services. |
| #223 | Composable defaults, metadata, fields, validators and actions; executable sample combines capabilities. |
| #224 | Domain contracts and dispatch, schema-derived client entity types, state ownership modules and bidirectional serialized contract fixtures. |
| #225 | Shared menu lifecycle, field registry and server scalar validation; transactional signed X/Y/Z editor for destinations and start squares. |

## Behavioral regression links

- Environmental revision/permission checks: `server/tests/test_effect_editor.py`
  consumed through normal property navigation in
  `client/src/input/platformBuilderController.test.ts` and
  `client/src/input/regionBuilderController.test.ts`.
- Acoustic packets: `server/tests/test_world_acoustics.py` and
  `server/tests/test_voice_acoustics.py`, consumed by
  `client/src/audio/worldAcousticPlans.test.ts` and
  `client/src/network/serverContract.test.ts`.
- Coordinates opened before an update: `server/tests/test_item_field_edits.py`
  and `server/tests/test_grid_settings.py`, paired with
  `client/src/items/itemPropertyEditor.test.ts`,
  `client/src/input/gridSettingsController.test.ts` and
  `client/src/input/coordinateEditor.test.ts`.
- Plugin/lifecycle composition: `server/tests/test_item_capabilities.py`,
  `server/tests/test_item_runtime_registration.py`,
  `server/tests/test_runtime_services.py` and
  `client/src/items/types/behaviorRegistry.test.ts`.

Review also found and fixed asynchronous domain dispatch reordering, environment
entry crossfading, lost sample plan metadata, stale expired transient paths,
observer failures blocking committed delivery, reentrant source cleanup, effects
return focus and coordinate editor cancellation/revocation/pending-state bugs.

## Validation

Native Windows, Node 26.13.0, Python 3.13.13. Client dependencies match its lockfile;
a separate `.tools/server-venv` was synchronized from `server/uv.lock` with all
declared groups. The pre-existing Linux environment was preserved. Imports resolve
to this checkout. CI uses Node 26.5.1; that exact Node patch was not run locally.

- Client: 717 tests passed; lint, type checking and production build passed.
  The final voice registry metadata refinement additionally passed its 42 affected
  audio/peer tests and another build.
- Server: 1,074 tests passed, 3 existing skips, 3 deselections. Deselected tests are
  filesystem symlink cases that were attempted earlier and failed with Windows
  privilege error 1314, before reaching application code.
- Server Ruff lint/format, mypy and Bandit passed.
- No audible listening session was performed. The build retains its existing
  dependency annotation and bundle-size warnings.

See [Audio architecture](audio-architecture.md),
[Acoustic projections](acoustic-projections.md),
[Runtime services](runtime-services.md), [Menu architecture](menu-architecture.md)
and [Protocol notes](protocol-notes.md) for ownership, extension and lifetime
contracts. Media adapters retain their established runtime cleanup and compatible
stream pools; the renderer registry owns their spatial graphs. Existing domain
transaction rules remain in their services/controllers rather than being merged
into menu focus ownership.
