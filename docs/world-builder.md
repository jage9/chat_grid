# World Builder And Structures

World Builder edits server-authoritative world geometry separately from runtime items. A wall run can contain doors along individual edges. A closed door inherits the current sound transmission and low-pass cutoff of its parent wall, including custom values. An open door allows sound through its edge. Both adjacent sides hear the opening and closing cues.

Platforms have a **Footsteps** property using the shared option controls. The server discovers nonempty Ogg sample folders under `client/public/sounds/steps/` at startup. Folder names identify sets and may contain letters, digits, underscores and hyphens. The shipped `default` folder contains the original eleven step samples. Add real sample folders before restarting the server and publishing the matching client assets. A saved choice whose folder is unavailable falls back to the default sound, and other platform properties remain editable.

**Travel time per square (ms)** controls walking on the platform. Enter any whole number from 100 to 1000. At the default of 200 ms, a held arrow moves five squares per second.

## Wall Runs

A wall lives on grid edges and does not consume either neighboring cell. Its canonical persisted geometry is a first unit-edge anchor (`startX`, `startY`, `floorZ`), horizontal or vertical orientation, and a positive unit-edge count (`length`). It also has a title, movement rule, sound-transmission value, height, preset id, and contact sound.

The server expands each run into canonical unit edges for collision checks. The editor reports the first and last occupied edge anchors inclusively: the last anchor is `start + length - 1` along the run axis, so a one-edge wall has matching start and end coordinates. This editor contract is deliberately distinct from the geometric boundary immediately after the final edge. Overlapping edges are rejected. Each wall edge needs a platform on at least one side. A door needs playable cells on both sides. Resizing changes one end of the complete run; editing only a middle portion requires splitting/replacing the wall in a later workflow.

Cardinal movement is rejected when its crossed edge has a movement-blocking wall. For a diagonal, the server considers both possible two-step routes around the shared corner and rejects the move when each route contains a blocking wall. This makes collision direction-independent while still allowing movement past a single wall endpoint. The browser client sends the intended step and presents the server's result.

## Presets

Wall presets are configured under `world.structure_presets` in `server/config.toml`. The shipped defaults are:

- `brick`: title `Brick`, height `40`, sound transmission `0`, movement blocked, contact sound `/sounds/wall.ogg`.
- `curtain`: title `Curtain`, height `40`, sound transmission `0.5`, movement allowed, contact sound `/sounds/curtain.ogg`.
- `glass`: title `Glass`, height `40`, sound transmission `0.35`, movement blocked, contact sound `/sounds/glass.ogg`.
- `fence`: title `Fence`, height `40`, sound transmission `0.7`, movement blocked, contact sound `/sounds/fence.ogg`.

Preset values are copied into each wall when it is created. Later preset edits therefore do not silently rewrite existing structures. Height is stored for future geometry but does not change ordinary floor movement while jumping and flying are deferred.

For same-floor positional audio, Chat Grid traces the center-to-center listener/source ray and multiplies every crossed wall's sound transmission into distance gain. This covers voice, radios, item emitters, elevator landing audio, footsteps, teleports, clocks, piano, and positional item-use sounds. Standard and HRTF modes use the same wall gain and low-pass filtering; turning does not change which walls the source-to-listener ray crosses. Exact diagonal corner checks consider walls on both sides of the corner, without counting a continuous wall twice. A completely blocking wall removes the voice subscription. Partial barriers keep the voice connected and change its gain and filtering. Opening a door restores the path if it is otherwise audible.

## Persistence And Authorization

Structures persist in `structures.json` beside the configured item state file. They are included in the initial welcome snapshot and broadcast as full upserts/removals when edited live.

The `world.structure.edit` permission gates every server mutation and World Builder visibility. It is granted by default to the built-in `editor` and `admin` roles. `Shift+W` opens World Builder, and the same menu flow is available through touch controls and the command palette.

Adding a wall selects its preset and the north, south, east, or west edge of the builder's current square, then opens that new wall in the same editor used for existing walls. Side is only a creation concept; orientation, inclusive start/end anchors, and perpendicular slide controls fully describe later placement. Type is a top-level wall action, while the properties submenu contains the detailed acoustic fields.

All users can press `C` to hear walls bordering their current square, including each wall's title and direction.

Hitting a blocking wall or crossing a passable wall plays its `contactSound` immediately for the mover. The server validates the attempted move and broadcasts the same sound positionally to other nearby users through the world-audio layer.

## Sounds

Open **Sounds** in World Builder to manage the grid's sound library. Item sound fields, wall contact sounds, and ambiance sounds use the same in-app lists. First choose **Sound** for built-in or uploaded audio, or **Link** for linked recordings, live streams and playlists. Each list puts **Add** first when your permissions allow it. Built-in sounds are labeled and read-only. Interface cues and footsteps have their own controls. Use the arrows to browse, Shift+Enter to start or stop a private preview, and Enter to select. Applications, Shift+F10, Shift+K or right-click opens source actions. **Filter sounds** in Commands searches the current list by name. Escape returns to the previous list or field. One-shot sound fields offer recordings. Ambiances offer recordings and live streams.

**Add** under **Link** requests a name, a public HTTP or HTTPS URL, and the source type. It accepts ordinary Dropbox file share links and public M3U or PLS playlists. Choose Recording, Live stream, or Playlist to describe the source. The grid checks the source and keeps its URL. If a live stream is temporarily unreachable, the library saves it with a warning. Use **Test source** to retry it, and preview to check that it plays in your browser. Existing saved radio URLs, including HTTP streams with explicit ports, appear as linked library resources after the grid loads them. HTTP URLs retain their original destination and use the site's existing media proxy for playback; a host that is offline or no longer serves audio can still fail to play.

**Add** under **Sound** opens the file chooser, then requests a name. It accepts MP3, Ogg Vorbis or Opus, WAV, FLAC, M4A, and AAC recordings, plus UTF-8 M3U, M3U8, and PLS station lists. Playlist uploads contain public HTTP or HTTPS links. For local tracks, upload the recording itself. The default upload limit is 25 MB. The grid checks the file for usable audio and keeps its original format. A rejected replacement leaves the previous source available.

Editors can manage linked sounds and uploads by default. Administrators can grant these separately in Roles. Each shared sound displays its current usage count. Replacing the source changes it for all assignments. **Replace all uses** assigns a different resource to those fields so you can then remove the old sound. Restoring a checkpoint brings back the sound assignments and source details from that checkpoint. **World issues** reports missing uploads or test failures for assigned sounds.

## Ambiances

World Builder's **Ambiances** list requires `world.structure.edit`. Its first entry, **Add ambiance**, creates a one-square ambiance at the builder's current position. The remaining entries list existing ambiances across all elevations. Creating or selecting an ambiance opens its editor with Type first.

Ambiances occupy inclusive rectangular areas on one floor. Each has a user-editable name, sound type, elevation, start/end X and Y coordinates, volume, and Fade distance. An ambiance can occupy open air at any valid elevation. The default name is Ambiance, the default volume is 25 percent, and the default Fade distance is five squares. Regions may overlap and their loops play together. They do not block movement or occupy item slots.

The editor reuses list navigation, option selection, numeric controls, text entry, Space tooltips, and delete confirmation. Left/Right adjusts the selected edge or slides the whole region along the chosen axis. The server rejects resizing below one square or moving outside the grid. Volume and Fade distance can also be entered directly. Zero Fade distance makes the sound audible only inside the region.

Inside a region its sound is centered. Outside, the nearest point on the rectangle determines the sound direction; volume follows a strong squared fade to silence at the configured Fade distance. With the default five-square distance, one square outside plays at 64 percent of the configured volume, two squares at 36 percent, three squares at 16 percent, four squares at 4 percent, and five squares is silent. Gain and direction use the same 0.2-second smoothing as other positional sounds, including a fade to silence before an out-of-range loop is released. Ambiances use the World audio layer, master volume, shared standard/HRTF renderer, and wall/acoustic-zone transmission. The rectangles are lightly shaded on the visual grid.

The server discovers sound types from `client/public/sounds/ambiances/` at startup and sends their IDs, titles, and web URLs in the welcome catalog. The supplied types are City, Dark, Forest, Nighttime, Ocean, and Waterfall. Add supported audio files to that folder, deploy the client assets, and restart the server to expose new types; no client code list needs editing. Regions persist in `ambiances.json` beside the configured item state file. A missing sound file leaves the region editable but silent until a valid type is selected or the file is restored.

## Inclines

An incline joins platforms at different elevations. Builders with `world.structure.edit` can choose **Inclines** and **Add incline** at either landing. The draft starts at your square and initially runs east for 10 steps, with a step length of 1 square and a height change of 1 per step (west if east would exceed the coordinate limit).

Choose a compass **Direction from start** from the starting landing toward the other landing. Set **Steps** from 1 to 1000, **Step length (squares)** from 0 to 10 in increments of 0.1, and **Height change per step** in tenths, up to 100 in either direction. The step length defaults to 1. For example, from an upper landing at `20, 5, 10`, choose west, 20 steps, a step length of 1 and a height change of -0.5. The calculated end is `0, 5, 0`. Starting at that lower landing instead, choose east and 0.5 to build the same slope. Players can use Page Up and Page Down on either version.

A step length of zero makes a vertical ladder. Its steps change elevation at the same X/Y square. For example, 10 steps with a height change of 1 per step joins elevations 0 and 10 in ten Page Up or Page Down steps. Direction selects this entrance by facing when multiple climbs share the landing.

**Entry ends** defaults to **Both ends**. Choose **Start only** or **End only** for one-way travel from that authored endpoint. For a fire pole built from the top, use zero step length, a negative height change and **Start only**. Players can descend with Page Down and leave at a reachable platform. **Neither end** closes the incline to new riders while people already on it can finish in either direction. Side platforms allow boarding intermediate steps only with **Both ends**.

Inclines offer **Travel time per step (ms)** from 100 to 1000 ms, with a default of 200 ms. Platforms retain their travel time per square. The read-only end coordinates update as you edit. A draft may have fractional end coordinates. **Create incline** requires whole X and Y at the endpoint. A fractional end elevation can be saved as unfinished work, and World issues explains how to adjust it to meet a platform. A missing landing platform also saves with a warning. You can travel all the way to the last step from a supported landing. If the far landing is missing, you stay on that step. On a two-way incline, the opposite page key takes you back. Provide an exit at the destination before opening a one-way route. Two enabled entrances cannot share the same endpoint and facing direction. Crossing flights are allowed. Saved inclines edit live. Nobody may change the geometry of, or delete, an incline someone is standing on, but its entry ends, name and travel time can be edited while occupied. Builders with structure or platform editing access can open **World issues** to check each missing landing. The report includes the incline name, which end needs support, and its exact coordinates. A fractional endpoint stays on the incline and cannot use a platform on the whole elevation below it. The same report lists teleporters whose exact destination lacks a platform and named regions whose elevation has no platform anywhere. Placing an ambiance in open air produces no warning. Reopen the report after editing to see the current warnings.

Press `PageUp` to climb and `PageDown` to descend. Standing on a landing, `PageUp` takes one step onto the incline whose lower end is your square and `PageDown` onto the one whose upper end is your square. A blocked direction with no incline is silent; a closed or one-way end explains why entry is refused. On the incline, the page keys step uphill and downhill whichever way you face. If several flights go the requested way, use Q or E to face the announced compass direction and press the page key again. Arrows and WASD walk across a landing. At a whole X/Y position and whole elevation along an incline, they can also leave it for a directly reachable platform. The page keys follow the permitted travel direction. When the destination platform exists, the final step places you on it, free to walk in any supported direction. Positions are recalculated from the step count in tenths, so reversing returns to the same exact position. Location readouts include tenths when needed.

Stepping onto an enabled entrance announces its direction, such as “West stairs, up east” at the bottom or “West stairs, down west” at the top. Boarding and leaving an incline do not repeat the flight or landing platform name; other available entrances and exits remain announced. While on an incline, `C` reports the coordinates, any regions on its lower floor and the incline name. Walls belong to platforms, so the only walls an incline meets are on the edges where it joins its landings, on each landing's floor. Those walls block or are crossed as usual, and on the square next to a landing `C` reports them and a door there is announced and can be used. A one-square step joins its two landings with a single edge, so a wall or door on that edge, on either floor, applies from both landings. Elsewhere on an incline no walls, doors or floor items are within reach, and items can't be dropped or placed until you step off. Inclines use the default footsteps and never carry you onto a travelator. While walking on an incline, you hear a region's ambiance at its floor elevation. It fades out as you climb away and returns when you descend to that elevation. Teleporting to someone on an incline takes you to its nearest supported endpoint.

With Navigation layer `5` on, a reachable exit to another platform announces its name and compass direction and pings in that direction. This includes exits from ordinary platforms and exits encountered while climbing. The grid recognizes a climb exit at an exact whole X/Y position and elevation. An exit behind a blocking wall is unavailable. Walking along the same surface does not repeat an exit notice. You can leave an announced exit with the corresponding arrow or continue climbing.

Each accepted Page key step takes the configured incline travel time, including a single step between landings. Everyone in range hears one footstep when the rider arrives: interior steps use the default footsteps, and a step onto a landing uses that platform's footstep set.

Inclines persist in `inclines.json` beside the other world files and are included in world checkpoints. A player who disconnects on an incline returns at its nearest supported whole endpoint, and items carried on an incline are saved at that endpoint. If neither endpoint is supported, recovery uses the grid start square. The users list says “here” only for someone in the same place. It says “same square” for someone on a different surface at your square and exact height, such as where two ramps cross, and gives the vertical distance for someone above or below you. Locate and the users list describe riders on the same incline by compass direction, straight-line distance and whether the other rider is uphill or downhill, even across whole elevations. A wide staircase made of parallel inclines with the same name announces its entrance once along its foot.

Environmental effects are available on existing platforms and named regions through
the shared effect editor. Environment priority uses the shared integer range
control (-1000 to 1000); higher priority wins at overlaps and stable identity breaks
ties. Empty effect chains preserve existing world sound. Source effects precede
source environment, transmission, a different listener environment, and output
preferences. A shared environment is applied once; boundary changes crossfade.
Editing effects rechecks the current object, permission and revision at submission.
