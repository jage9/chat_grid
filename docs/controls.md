# Controls Reference

This document is the authoritative keymap for the client.

## Page focus

- `Alt+1` moves focus to the Chat Grid when connected.
- In the browser, `Alt+S` moves focus to the Settings button. Press `Enter` to open it.
- Close an open dialog to use either shortcut.

## Announcement output

Open **Settings** before or after connecting. **Announcement output** defaults to **Screen reader** on every device. Choose **Built-in speech** to hear game announcements through the browser's voice. Your choices are saved in this browser.

- Choose a **Speech voice** or leave it on **Browser default**. If a saved voice is missing, the browser uses its default until that voice returns. Select **Browser default** to keep using it.
- Adjust **Speech rate** and **Speech pitch** from 0 to 100 percent. Both start at 50 percent, the normal setting.
- Adjust **Speech volume** from 5 to 100 percent. This affects only the browser's speech.

The sliders move in steps of 5 percentage points. Built-in speech reads a speech control's name and value on focus, then just the value as you adjust it.

If voices are unavailable or the browser refuses speech, announcements go to the screen reader. Settings shows the saved choice and explains the fallback. Built-in speech resumes when voices load. After a speech failure, switch to **Screen reader** and back or reload to retry. Leave **Screen reader** selected to keep using it.

## Property editors

In property editors, moving to a setting reads its name and current value. Adjusting the selected setting reads only the new value. For example, stepping a door's unlock timeout from 10 to 11 seconds reads “11 seconds.” Validation errors still explain what needs to change.

Press Space on a property row or in its option list to hear what the setting or choice changes. While you edit a number, Space reads its help too; while you type text, such as a stop name, Space types a space. When the current choice has its own help, Space reads just that, without the other choices. Shared help reads the range and step once for numeric properties. An accepted adjustment plays a blip and speaks the value. In a numeric editor, Up and Down move one step, and Page Up and Page Down move ten. Text fields and private PIN entry keep their typing controls. While typing in a field that offers variables, such as rule text or a teleporter's use text, right-click, Applications or Shift+F10 opens **Variables**. Choosing one inserts it at the cursor.

For saved platforms and items, you can press adjustment keys again or move to another property while an edit is pending. Each step builds on the server's accepted value. A successful adjustment is spoken only while its property is selected.

## Touch Controls

- Touch controls appear automatically on coarse-pointer devices and can be shown or hidden from Settings.
- Tap a direction for one movement step; press and hold to continue moving.
- The directional buttons remain Up, Down, Left, and Right; menu screens may use those same directions for navigation.
- `Use` performs the current primary action; in menus it becomes `Select`.
- `Back` cancels or exits the current menu.
- `Chat` opens a native mobile text field and `Commands` opens a visual popup list of available commands.
- `Mute` and `Unmute` show and change the same microphone choice as `M`. Replacing the microphone keeps that choice.
- The control dock can be collapsed without covering the grid.

## Normal Mode

### Movement
- Use the arrow keys or WASD to walk. W, A, S and D act like Up, Left, Down and Right respectively, including for diagonals. Holding opposite directions cancels movement on that axis. Standard mode uses compass directions. In HRTF mode, movement is relative to your facing.
- `PageUp` / `PageDown`: Climb or descend stairs and ramps (inclines). A held page key takes precedence over held arrows; holding both page keys walks with the arrows instead. At a landing, `PageUp` steps onto the incline that goes up from your square and `PageDown` onto the one that goes down. On an incline, `PageUp` steps uphill and `PageDown` downhill, whichever way you face. A one-way incline accepts only its configured direction. Hold the key to keep going, through landings where the next flight continues the same way; a page key stays silent when there is no incline in that direction. A closed end explains why you cannot enter. When several flights go the requested way, turn with Q or E to face the announced direction and press the page key again. The Commands menu also offers a single step up or down.
- A quick Page Up or Page Down tap requests one step. If the previous movement is still finishing, that tap waits for its movement window. Opening another screen, leaving grid focus or disconnecting cancels a waiting tap. Releasing the key stops further repeats.
- `Q` / `E`: Turn facing left/right by 45 degrees in standard or HRTF mode; confirmed turns announce the new compass direction
- `Shift+K`, `Applications`, or `Shift+F10`: Open the command palette in supported modes
- `?`: Open help viewer
- `C`: Speak coordinates and any walls bordering the current square. On an incline, it names the incline in place of the platform and reports the regions of its lower floor. It also names walls crossed by the next step up or down, including a wall or door at a landing.
- `F`: Announce your facing direction, one of eight compass directions
- `Escape`: Press once for disconnect prompt, press again to disconnect

### Users, Nickname, Chat
- `L`: Locate the nearest connected user by 3-D distance across all elevations
- `Shift+L` lists users alphabetically and announces their direction and relative height. Press `Enter` to ask the grid to teleport you to the selected user. The grid checks their current location and whether the destination platform allows teleporting. If it refuses the travel, it reads the reason and keeps the user list open. Left/Right adjusts that user's volume.
- `R` reads the nearest landmark: the structure whose nearest part is closest, such as a platform, named region, ambiance, wall, door, travelator, incline or elevator, with its kind, direction and distance, or **here** when you stand in it. It skips platforms containing your current square on your floor and stays quiet when no eligible landmark remains. Platforms on other floors remain eligible. `Shift+R` and World Builder include the complete list.
- `Shift+R` lists landmarks nearest first, using the same order as World Builder's lists. `Up`/`Down` and first letters browse. `Enter` reads the entry again. The context menu (right-click, Applications, `Shift+F10` or `Shift+K`) offers **Edit** for a landmark you can edit. The grid checks the landmark and your permission when you choose it, then opens its World Builder editor or announces the refusal. A door opens its settings on its wall. `Escape` returns from the editor to its World Builder list and leaves the landmark list when browsing it.
- In the user list, press `Applications` or `Shift+F10` to open actions for the selected person. You can also right-click their displayed row or use **Actions** on the touch dock. The grid offers **Teleport** when travel is available and **Send private message** when you can message that person. **Mute voice for me** silences only their incoming voice. Choose **Unmute voice for me** to hear them again at their selected volume. Muted rows announce “voice muted for you.” Signed-in listeners' choices are remembered for this grid and account on this device.
- `U`: Item actions: choose a named action, such as Pet or Knock, on an item on your square or one you hold. The item is named when several offer actions. The same actions appear in item context menus.
- **Contents** in an item's management actions lets an authorized author open its children, create or move an item inside, or take a child out. Open a child's Contents to work one level deeper. Choose **Stock** on a child to enter a whole number or `Unlimited`.
- `Shift+U`: Speak connected users
- `N`: Edit nickname
- `/`: Start chat
- Each regular chat message plays a sound, including your own when it arrives.
- To message one online user, type `/msg Alex Hello` in chat, or press the apostrophe key during play and type `Alex Hello`. In chat, `'Alex Hello` works too. Match the full displayed nickname, ignoring case. Quote a name with spaces, for example `/msg "Alex Lee" Hello`. Inside a quoted name, use `\"` for a literal quote and `\\` for a literal backslash. Unquoted names are read literally.
- The user's **Actions** menu offers **Mute voice for me** (or **Unmute voice for me**), **Teleport**, and, when you have chat permission, **Send private message**. In the message field, Enter sends and Escape cancels. On touch, use the same action and the native text field.
- A delivered private message plays a distinct sound. The sender hears “Private to” and the recipient hears “Private from.” Use the ordinary chat history keys to review either line.
- **All** collects the messages from the other three review buffers. **Public** contains public chat and chat actions, **Private** contains private messages, and **System** contains connection notices, item messages, inventory receipts and explicit coordinate readouts. Each buffer retains up to 10,000 messages for the current session. Buffered lines that arrive together can be spoken as one update and remain separate in history. Menus, prompts, typing, movement and volume feedback speak immediately and stay out of history. Both update the visible status. The compact display shows recent messages from the selected buffer. Open **History** for timestamps, category selection and older or newer pages. Close it to return to the grid or menu you were using. The visible history follows new messages until you scroll up, page back, or review an older entry. Return to the latest messages to resume following. Incoming messages still update the status and are announced while you review.
- In chat, commands are supported when `/` is the first character:
  - `/me <action>`: Send action text without `name:`
  - `/up`: Show server uptime (self only)
  - `/version`: Show server version (self only)
  - `/motd`: Read the current message of the day (self only)
- `Shift+Z`: Open Administration. Choose **Grid settings** if your role has **Manage server settings**. Up/Down selects a property, Space reads its help, and Enter edits it. Enter saves and Escape backs out. For **Start square**, type three signed integers separated by commas, such as `-3, 12, 40`. The square must be on a platform at that elevation. Grid title and description appear before login. The message of the day appears after login.
- `,` / `.`: Previous/next message in the selected buffer
- `Shift+,` / `Shift+.`: First/last message in the selected buffer
- `[` / `]`: Previous/next buffer
- `Shift+[` / `Shift+]`: First/last buffer
- Message review, buffer selection and master volume (`=`, `-`, Numpad Add/Subtract) also work while grid menus, chooser lists and editor lists are open. They preserve the open screen and its selection. These shortcuts require grid focus and pause during text or numeric entry, composition and native dialogs. Browser modifier shortcuts keep their usual behavior. Other gameplay shortcuts retain their existing mode scope.

### Items
- `H`: Inventory: list the items you hold, with stack sizes, or hear that you hold nothing. Arrows and first letters move through the list, and `Enter` or the context menu opens the selected item's actions, such as Use, Inspect, Edit, Rules, Drop, Hand and Delete. A dropped, handed or used-up item leaves the list while it is open. `Escape` closes it.
- `I`: Locate the nearest unheld item by 3-D distance across all elevations, including on platforms that disable teleporting
- `Shift+I`: List unheld items on all elevations, nearest occupied point first by three-dimensional distance. Each entry gives its direction and relative height. Teleport to the selected item with `Enter`. The grid chooses the closest occupied square on a platform with **Teleportable** turned on
- Item context menus in `H`, `Shift+I`, and on the map list **Use** and **Secondary action** when available, followed by named actions and the other item actions.
- `Shift+A`: Add item. Browse item types alphabetically or type the first letter of a name. Presets, such as **Magic 8-ball, preset**, follow the base types. If your role or ownership quota prevents creation, the shortcut announces the grid's reason.
- `O`: Edit properties of an unheld item on your current square. Use its actions in `H` to edit something you hold.
- `Shift+O`: Inspect properties of an unheld item on your current square. The first row is the item's type. Use its actions in `H` to inspect something you hold.
- `Shift+D`: Pick up or drop item
- `Z`: Manage items on your square. Manage held items from the inventory, `H`.
- **Export template** in the item's actions opens read-only JSON. Press `Ctrl+C` and listen for “copied” before pressing `Escape` to close the field. With touch controls, choose **Copy**, listen for “copied”, then choose **Cancel** to close. Share the text with another builder.
- In `Shift+A`, choose **Import template** after the presets. Paste with `Ctrl+V` and press `Enter` to check the template. The preview identifies local sound matches and missing sounds. It starts on **No**. Press `Enter` on **No** to review or change the text, or press `Down`, then `Enter` to place it on your square. If the grid refuses, the text stays in the field for you to correct or replace. If the grid says the preview is out of date, press `Enter` to hear the current one. Press `Escape` to leave. See [Sharing one item](item-types.md#sharing-one-item) for an example.
- `Duplicate here` in item management creates a separate copy on your square, owned by you, and returns you to the grid with a status message. Anyone with item creation permission can duplicate another user's ground item, including from the item list or map. The usual creation quota and rate limit apply.
- **Duplicate linked here** places a copy that shares its authored properties with the selected item. **Edit shared definition** updates the linked items together. **Issued copy mode** sets how item rules make copies. Choose **Independent** in a linked item's properties to detach it for individual edits.
- `Hand to user`: Select an eligible nearby user to receive a held item without changing ownership.
- `Transfer ownership`: Change an item’s owner without moving it or changing who holds it.
- `Space` in item management menu: Read tooltip/help for the selected action
- `Enter`: Use an item on your square, a nearby door, or an elevator. Use `H` to open a held item's actions.
- `Shift+Enter`: Choose the secondary action for an item on your square, a nearby door, or an elevator.
- **Sign**: Press Enter to read the sign to yourself. Its owner or a user with edit-all permission can change **Text** under `O`. Walking onto the sign announces its title without reading its text.
- **Whiteboard**: Enter or **Read messages** in the item menu opens the list and reads its first row. Up and Down read one row at a time. Enter on a message offers **Replace message** and **Erase message**. Replace opens the existing text for editing. Erase asks for confirmation and defaults to No. When the board holds fewer than 20 messages, the last row is **Add message**. Shift+Enter is a shortcut to add. Escape backs out.
- For an elevator, `Enter` on a stop square calls or starts opening it, enters or exits only after the door is fully open, and has no boarding effect while the door is opening or closing. Inside, `Enter` acts on the car and `Shift+Enter` reports its status.
- A two-stop car selects the other stop when you board. With three or more stops, boarding opens the shared floor selector. `Up`/`Down` browse destinations and direction, `Enter` requests the selected stop, and `Escape` closes the selector while you remain aboard. An open selector updates silently at departure and arrival, keeping the highlighted stop when it is still available. The grid still announces arrival. During a trip, each listed stop is described as above or below the current destination. **Choose floor** in Commands or touch controls reopens it. So does `Enter` while the car is parked with its door shut and has three or more stops; that list starts with **Open door**, which opens the door so you can step out. In a two-stop car, `Enter` opens the door. `Shift+Enter` reports the car's status.
- Build elevators in World Builder; see [Elevators (World Builder)](#elevators-world-builder). Exiting at a stop without a platform lands you on the highest platform below; with none, you stay aboard.

### Wall doors

With Navigation on, landing beside a door plays an A6 tone from the door and announces its compass direction, for example “Door north” or “Door west (Studio).” If the landing also announces an item, you hear the item's E6 followed by the door's A6. When several doors are discovered together, each distinct direction gets a tone. When `C` reports an adjacent door or wall, its coordinate blip sounds at A5.

Door PINs are 1–12 digits. Leading zeroes count, so 007 and 7 are different PINs. The keypad beeps once per digit. After submission, the result sound follows the digit beeps.

- Press Enter (touch Use) beside a door to open or close it. When a door shares a square with a usable item, choose the target. C includes each adjacent door's direction and state.
- From a keypad-protected side, Enter at a locked door requests unlock. If a PIN is required, type all its digits and press Enter to submit, or use the submit button on touch. Escape cancels entry. After a successful unlock the door is still closed and anyone can open it with Enter. The free side of a one-sided door can open without a PIN.
- Shift+Enter (or the secondary action under Commands) requests manual Lock or Unlock. Closing an unlocked door leaves it unlocked. Only one person can enter digits on a door at once. Cancel or the grid-reported inactivity timeout releases the keypad.

### World Builder

Open **World Builder** with Shift+W or through Commands. Choose **World issues** to find missing incline landings, elevator stops without a platform, teleporter destinations without a platform, and named regions with no platform in their elevation span. Up/Down reads each warning, Escape returns to the menu, and reopening checks the current world. When available, **World checkpoints** is the last menu item. It refreshes when your permissions change, including while you are looking at a preview.

- **Save checkpoint** takes an optional label. Press Enter or touch Save checkpoint. The server confirms after writing the checkpoint.
- **Browse checkpoints** lists the newest first, 25 per page. Enter or Select previews a checkpoint with the changes it would make to the current world. Space reads help. Back returns to the selected row.
- **Restore this checkpoint** replaces the shared authored world for everyone. The confirmation starts on No. If the world changed after preview, review the new comparison and confirm again. A successful restore leaves a recovery checkpoint labeled **Before restore**.


- `Shift+W`: Open World Builder when the account has `world.structure.edit`.
- Choose **Walls**, **Ambiances**, **Regions** or **Audio channels**. Each list opens on its Add option, followed by existing objects across all platforms, nearest first (channels have no place, so they're listed by name) from where you stood when you opened the list. Distance is to the nearest part of each object, such as the nearest edge and elevation of a wall or an elevator's nearest served stop; ties go by name. A wall's door list orders its doors the same way, by each door's edge and elevation. The order refreshes when you open a list and after a builder adds, moves or removes something, and the list keeps your place. Reopen the list after walking somewhere else to reorder. Each object's row includes its coordinates and elevation.
- In **Walls**, choose **Add wall**, select a type, then select the north, south, east, or west edge of your current square. New walls cover only your current elevation. Select an existing wall to edit it.
- **Start Z** and **End Z** set the lowest and highest elevations the wall covers, including both ends. **Slide Z** moves the whole wall and its doors up or down. Left and Right change one unit. Page Down and Page Up change ten. Press Enter to type a whole elevation. For Slide Z, enter the new bottom elevation to move directly between supported floors. A brick wall from 0 to 40 blocks at both default floors and on ramps crossing between them.
- `Set start edge` / `Set end edge`: Each entry shows its current `x, y, z` unit-edge anchor at the bottom of the wall. Start and end are inclusive, so a one-square wall reports the same coordinate for both. `ArrowLeft` decreases that anchor's run-axis coordinate by one; `ArrowRight` increases it. The result announces only the authoritative new coordinate.
- **Slide Y** moves a horizontal wall north or south. **Slide X** moves a vertical wall east or west. Both keep its length.
- `Orientation`: `ArrowLeft`/`ArrowRight` cycles horizontal and vertical directly; `Enter` opens the shared option selector. Rotation keeps the start coordinate fixed and is rejected if the rotated run is outside the world or overlaps another wall.
- `Type`: This is the first wall action. `ArrowLeft`/`ArrowRight` cycles presets directly; `Enter` opens the shared option selector. Choosing a preset resets title, movement behavior, transmission, low-pass, and contact sound. The wall keeps its position, dimensions and doors.
- `Edit properties`: Change sound transmission (`0..1`), occlusion low-pass (`20..20000` hertz), or the contact-sound URL.
- On transmission or low-pass, `ArrowLeft`/`ArrowRight` changes one numeric step and `PageDown`/`PageUp` changes ten steps. Inside the numeric editor, use `ArrowDown`/`ArrowUp` and the corresponding page keys.
- `Space`: Read specific help for the selected World Builder action, preset, direction, or wall. Property help uses shared metadata to report its type, options or numeric range, and editability.
- In **Walls**, select a wall and choose **Doors** to list its attached doors. **Add door** lists free positions by edge and elevation where both sides are walkable. You can put doors on the same edge at different elevations. Opening one leaves the other elevations unchanged. Doors move with the wall. Remove a door before trimming away its edge or elevation.
- When a door has a PIN, its **Clear PIN** row asks for confirmation before clearing it.
- Selecting a door opens its settings. The grid includes the removal action and its confirmation with the other available settings. Door settings uses the World Builder controls. Up/Down selects a property, Left/Right adjusts an option or timeout, Enter edits a value or opens its option list, and Escape goes back. Choosing Keypad and confirming its PIN arms the lock. An open door stays open and requires the PIN on its protected side after it closes. Keypad mode adds a PIN you enter and confirm, keypad side(s), Require PIN for (Unlock by default, Lock, or Both), and an unlock timeout of 0 to 300 seconds. A newly configured keypad defaults to 10 seconds. Zero keeps the door unlocked until manually locked. Expiry arms the lock even if the door is open; passage remains possible until it closes.
- Walls are edited live. Other connected clients receive and render changes immediately.
- In **Regions**, **Add region** creates a one-square region at your current tile. Edit its name with Enter, adjust Start X/Y and End X/Y with Left/Right, or slide its complete rectangle with Slide X/Y. Set **Elevation** with Left/Right or press Enter to type a signed whole number. Deletion uses the default-No confirmation. Regions may overlap and have no audio settings.
- `C` reads coordinates first, then every containing named region from smallest inclusive volume to largest, then the platform name. For example, inside a closet within a studio on the Main floor it reads `x, y, z, Closet, Studio, Main floor`. On an incline the coordinates include tenths when needed, and the incline name replaces the platform name. Regions that span elevations follow the exact step. Single-elevation regions are read against the incline's lower floor. Adjacent wall information follows the location when present. Other location readouts use the same coordinates, regions, then platform order.
- Wall deletion uses the same default-No confirmation flow as item deletion; confirmation choices do not have tooltips.
- Brick, glass, and fence walls block movement. Curtains may be crossed; wall impacts and curtain crossings play the structure's contact sound locally and spatially for nearby users.
- New curtain, glass, and fence walls use their matching contact sounds; brick uses the standard wall sound. Builders may edit any wall's sound URL.

### Audio

The number-key audio toggles act once per press; holding a key does not toggle repeatedly.

- `P`: Ping server
- `V`: Set microphone gain
- `Shift+V`: Microphone calibration
- `M`: Mute or unmute your microphone when the grid offers voice and your account can send. On a grid without voice, or with a listen-only account, joining in the browser leaves the microphone idle.
- `Shift+M`: Toggle stereo or mono for all playback, including previews, interface sounds and effects. Switching back to stereo restores your spatial audio preference.
- `Shift+1` (`!`): Toggle loopback monitor
- `1`: Toggle voice layer
- `2`: Toggle item layer (emit sounds)
- `3`: Toggle media layer (radio)
- `4`: Toggle world layer (other-user world sounds and ambiances)
- `5`: Toggle the Navigation layer. It defaults on and remembers your choice in this browser. On arrival it announces doors, named regions, stair entrances, stair landings and exits to other directly reachable platforms. They share a short tone. Doors, stairs and platform exits sound in their direction. Regions and arrival landings sound centered. A platform exit can be on an ordinary platform or along a climb at an exact whole X/Y position and elevation. The grid omits exits behind blocking walls and notices for continuing on the same platform. You can still use `C` for a location readout with Navigation off.
- `Shift+4`: Toggle HRTF spatial audio (saved per browser; standard mode is the default)
- `Shift+E`: Open your microphone effects. The browser remembers the chain and applies it to outgoing voice and local loopback. Muting discards any voice waiting in microphone effects, even if you unmute immediately.
- `-` / `=`: Lower/raise master volume
- `_` / `+` (`Shift+-` / `Shift+=`): Lower/raise the selected microphone effect by five percentage points. For Delay this changes the base delay by 50 ms and preserves any finer adjustment. Each accepted change reads its value once.

### Editing effects

Open **Effects** on an emitted sound or an ambiance, or press **Shift+E** for voice. The chain list reads each effect's configured values and whether it is bypassed. Choose **Add effect**, then select an effect. Space on an effect choice describes what it sounds like. Up and Down browse its controls and read each label and value. Left and Right adjust the highlighted value, and Page Up and Page Down make a larger adjustment. Enter opens the standard numeric text field. Accepted adjustments read the value once. Space reads help. Changes take effect as the grid accepts them. Escape returns to the previous menu. Use **Move up**, **Move down**, **Bypass**, and **Remove effect** to arrange the chain. On the chain list, right-click, Applications, Shift+F10 or Shift+K offers the selected effect's actions, and Alt+Up and Alt+Down move it earlier or later. Those actions keep the list open with the effect selected.

Right-click the current selection, press the Applications key, **Shift+F10**, or **Shift+K** to open its Effects commands. The grid offers **Preview**, **Open controls**, **Bypass** or **Enable**, valid reorder actions, and **Remove effect** for the selected stage. Escape returns to the same selection.

**Shift+Enter** starts or stops a private preview. For voice it monitors the active microphone. A placed source can use **Delay** to play one delayed signal. Set **Base delay** from 0 to 1000 ms for a fixed time and **Delay per square** from 0 to 10 ms for extra time with listener distance. Both controls adjust in 0.01 ms steps. At 20 ms base and 2 ms per square, a listener ten squares away gets 40 ms of delay. The combined delay tops out at five seconds. Echo adds repeats separately.

### Sound selection

Sound fields first offer **Sound** and **Link**, then the corresponding list. A field you can clear lists **None** first. **Upload file** or **Add link** follows when permitted. Browse with the shared list controls, press Enter to select, or use Shift+Enter for a private preview. Applications, Shift+F10, Shift+K and right-click open the selected source's actions. Commands includes **Filter sounds**. Adding a link, naming an upload, renaming and **Change URL** use the standard text entry controls. Escape returns through the lists to the property.

## Text Entry Modes (`nickname`, `chat`, `itemPropertyEdit`, `worldBuilderPropertyEdit`)

- `Enter`: Confirm
- `Escape`: Cancel
- `ArrowLeft` / `ArrowRight`: Move cursor by character
- `Ctrl+ArrowLeft` / `Ctrl+ArrowRight`: Move cursor by word (notepad-style)
- `Home` / `End`: Move to start/end
- `Backspace`: Delete previous character
- `Delete`: Delete current character
- `Ctrl+A`: Select all (replace-on-next-type)
- `Ctrl+C`: Copy current text
- `Ctrl+X`: Cut current text
- `Ctrl+V`: Paste
- `Cmd+A` / `Cmd+C` / `Cmd+X` / `Cmd+V` (macOS): same behavior as `Ctrl` shortcuts above

## Numeric Edit Fields

- `ArrowUp` / `ArrowDown`: Step value
- `PageUp` / `PageDown`: Step by 10 increments
- In **Microphone gain**, `Space` reads the range and describes what the gain changes.

Stepping places the caret at the end; subsequent typing appends. Left/Right keep
ordinary caret movement, and Escape cancels the draft.

## Menu/List Navigation Modes

Applies to effect select, user/item list modes, item selection, item property list, and the shared option selector.

- `ArrowUp` / `ArrowDown`: Move selection
- `PageUp` / `PageDown` in item property list: Jump 10 values for left/right-editable option fields
- `PageUp` / `PageDown` in the option selector: Jump 10 options backward/forward
- `ArrowLeft` / `ArrowRight` in user list: Lower/raise selected user listen volume (`0.5..4.0`)
- `Enter`: Confirm selection
- `Escape`: Exit/cancel
- `Space`: Read tooltip/help for current option (where metadata is available)
- In the user and item lists, `Space` repeats the selected row's details.
- First-letter navigation: jump to next matching entry

## Command Palette

Opening the normal grid command list requests current rows from the server. The grid supplies their ordering, labels, shortcuts and Space help using current permissions and world targets. Clients report their supported commands and local help availability. Escape can dismiss a pending menu, and a late response cannot reopen it. Actions continue to recheck their world rules when selected.

- Available in `normal` mode and `pianoUse` mode
- With the grid focused, `Shift+K`, `Applications`, or `Shift+F10` opens the ChatGrid palette without showing the browser's context menu.
- Shows only commands available in the current mode/context
- `ArrowUp` / `ArrowDown`: Move selection
- `Enter`: Run selected command
- `Escape`: Close palette and return to prior mode
- `Space`: Read tooltip/help for selected command
- First-letter navigation: jump to next matching command

## Yes/No Confirmation Menu

- `ArrowUp` / `ArrowDown`: Move between `No` and `Yes`
- `Enter`: Confirm current choice (default selection is `No`)
- `Escape`: Cancel

## Administration

- `Shift+Z`: Open Administration
- Users, roles and grid settings announce their first row when ready. A loading message is spoken only if the request takes more than half a second. Creating or deleting a role announces the result, with a progress message only if the grid takes more than half a second.
- `Space` on root actions: Read tooltip/help for the selected action
- Menu options are permission-gated and include:
  - edit Grid settings (`server.manage_settings`)
  - list registered users with role, account status, and online/last-seen presence (`user.list`; built-in user, editor, and admin roles)
  - role management
  - change user role
    - When someone on the grid is promoted, everyone hears the server notification sound and gets one history line. A promotion keeps all previous permissions and adds at least one. The same rule applies when a role is deleted. Offline role changes are silent.
  - ban user
  - unban user
  - delete account
  - recover stowed items (`item.recover`, granted only to admins by default)
- In **Recover stowed items**, choose an offline account by name, then an item. Each entry includes the title, quantity, type and owner. The grid numbers identical entries, such as “1 of 2”. Press `Enter` to choose a destination.
  - **Place here** puts the item where you stand. Move to a square that supports the whole item before opening Administration. Step off inclines and out of elevators first.
  - **Return to owner** puts the item in the owner’s inventory. An online owner gets a private notice. An offline owner gets the item on their next login. If the owner already holds the item, has no free slot or no longer has an account, selecting this option explains why the grid can’t return it.
  - `Escape` goes back one list at a time. After a successful recovery you hear the result and return to **Recover stowed items** in Administration. If the holder has logged in or someone else moved the item, the grid refuses the request.
- In admin role management:
  - role list includes role user-counts
  - `Enter` on role opens permission toggles
  - `Enter` on `Add role` opens role name editor
  - every role shows **Delete role**. Selecting it on a protected role reads the grid's reason. For a deletable role, choose a replacement for its members.

## Piano Use Mode

- `1-9` (and `0` for the 10th slot): Switch instrument preset quickly
- `A S D F G H J K L ; '`: Play white keys (C major from C4 upward)
- `W E T Y U O P ]`: Play sharps
- Multiple keys can be held/played at once
- Shifted note keys are ignored
- `?`: Open piano-mode help viewer
- `-` / `=`: Shift octave down/up
- `Z`: Start, pause, or resume recording on this piano (max 30s recorded time)
- `X`: Play back saved recording on this piano (stops demo first)
- `Enter`: Play demo melody (press again to restart; stops recording playback first)
- `C`: Stop demo, recording playback, and active recording
- `Escape`: Exit piano mode

Piano keyboard and command bindings use the same server-projected actions as the browser command palette.
Shift+K, Applications, Shift+F10 or right-click opens the piano command list.
The grid supplies the available actions, their labels and help. Opening the list refreshes recording ownership, saved recording and edit permissions. Keyboard shortcuts use the same accepted actions. Live note presses and releases remain responsive while the grid processes commands.

Property editors open after the grid confirms the edit action and render the server's projected fields. A live permission change refreshes that action from the grid and closes an editor that has lost access. A stale edit keeps its draft, records the current revision for retry, and announces a short grid notice. Use normal navigation or Space to review the current controls. Numeric piano previews operate within the active piano or selected editor.
Enter requests the server's demo; X requests the saved recording. Neither starts
while recording or paused. Z starts, pauses or resumes recording; C stops playback
and recording. Session commands act once per held key, while Minus and Equals can
repeat octave steps. Escape exits piano mode and stops a demo started by that user.
Focus loss releases held notes while retaining the active piano mode.

## Help Viewer Mode

- `ArrowUp` / `ArrowDown`: Previous/next help line
- `Home` / `End`: First/last help line
- `Escape`: Exit help viewer
- No first-letter navigation in this mode

### Platforms (World Builder)

- Choose **Platforms** to browse every elevation or **Add platform** to enter a new flat rectangle. Creating a platform opens an unsaved draft at your position. Set its Name, Start X/Y, End X/Y and Elevation, then choose **Create platform**. This permits coordinate entry for disconnected islands and new elevations.
- Use the shared property controls. `Up`/`Down` browse rows, `Left`/`Right` adjust coordinates by one, and page keys adjust by ten. `Enter` opens text entry, where `Up`/`Down` step the value. `Space` reads the selected property's tooltip and range. Signed integer coordinates range from -1,000,000 to 1,000,000.
- Existing platform edits are validated and saved by the server. Only the accepted property value is announced. Reversed corners are normalized. Platforms may touch, and platforms at different elevations may share X/Y coordinates. Same-height overlaps are rejected. Disconnected platforms are allowed.
- **Footsteps** selects the platform's walking sounds, starting with **Default**. Use Left/Right to change the sound set or Enter to open the shared options list. Space reads help. After the server accepts a change, only the selected sound set's name is announced.
- **Teleportable** is on by default. Turn it off to prevent arrivals by teleporter or by selecting a player or item from a list. Players can still walk onto the platform, arrive by elevator, and teleport away.
- **Delete platform** uses the shared confirmation controls. Deleting or shrinking a platform moves anyone whose square loses support to `0, 0, 0` if it is supported, or to the lowest X/Y corner of the first remaining platform. People on retained squares stay in place. Placed items and required landings can block the change, and at least one platform must remain. A rejected edit announces the server's reason. `Escape` returns to the previous menu or cancels text entry.

### Travelators (World Builder)

- In World Builder, choose **Travelators**, then **Add travelator** or an existing belt. **Direction** selects North, East, South or West. Use Left/Right to cycle or Enter to choose. Choosing the opposite direction swaps the entrance and exit on the same squares. A quarter turn keeps the entrance and length fixed.
- **Set start edge** adjusts the entrance and **Set end edge** adjusts the exit. East/west belts adjust along X and slide along Y. North/south belts adjust along Y and slide along X. **Slide vertically** or **Slide horizontally** moves both edges together. Space reads help for the selected row.
- **Elevation** sets the height for the whole belt. Every belt square needs platform support at that elevation, and a belt needs at least two squares. Choose **Create travelator** to save a draft. Edits to existing belts save as the server accepts them. **Delete travelator** asks for confirmation.
- **Speed (seconds per square)** defaults to 0.10. Left/Right adjusts by 0.01, or press Enter to type a value from 0.05 to 1.00. Smaller values move riders faster. Changing the setting also affects anyone already riding.
- During play, the entrance has its own step sound. Walk one square toward the exit to board. Landing farther along the belt starts the ride immediately. Use the normal movement keys to step off or walk against the belt. Doors, keypads and teleporters still work while riding.
- Nearby players hear the boarding sound and the slide following the rider. Walking on the belt plays the platform's usual footsteps. Standing still while the belt carries you produces only the slide.

### Inclines (World Builder)

- In World Builder, choose **Inclines**, then **Add incline**. Start at either landing. **Start X**, **Start Y** and **Start elevation** default to your square. Choose the compass **Direction from start** toward the other landing and set **Steps** from 1 to 1000. **Step length (squares)** is the horizontal distance per step, from 0 to 10 in increments of 0.1, and defaults to 1.
- **Height change per step** is positive going up and negative going down. From elevation 10, 20 steps with a height change of -0.5 ends at elevation 0. Enter a nonzero change from -100 to 100 in tenths. Left/Right adjusts by 0.1, the page keys by 1, and Enter lets you type. Space reads help.
- Fractional endpoint elevation can be saved as unfinished work. **World issues** reports it, and the player stays on the incline until reaching an exact whole platform landing.
- Set **Step length (squares)** to 0 to make a vertical ladder. For example, 10 steps with a height change of 1 climbs ten squares vertically in ten Page Up presses. **Travel time per step (ms)** controls each step, from 100 to 1000 ms, default 200.
- **End point** shows the calculated coordinates. Choose **Create incline** when X, Y and elevation are whole numbers. You can add the landing platforms later. Saved inclines keep their chosen start and direction when reopened. You can edit **Name** and **Travel time per step (ms)** while someone is on the incline. Geometry changes and deletion require it to be unoccupied.
- **Entry ends** selects both ends, the authored start or end only, or neither. A single enabled end makes the incline one-way. Closing both ends lets current riders finish.
- During play, press `PageUp` to climb and `PageDown` to descend. At a landing they step onto the incline that goes up or down from that square, as announced by its entrance; on the incline they step uphill or downhill whichever way you face. Arrows and WASD walk across the landing in any supported direction. On the incline itself, use the page keys to move. At an exact whole X/Y position and elevation, arrows can leave for a directly reachable platform. With Navigation on, the destination platform name and direction are announced with a directional cue. You can reach the final stair even when its landing is missing. On a two-way incline, reverse with the opposite page key to return. With Navigation on, stepping onto an entrance announces it, for example “West stairs, up east” at the bottom or “West stairs, down west” at the top. Closed entrances are identified as closed. On arrival, you hear any other entrances or exits. A wall can block any part of a climb where you cross its edge within its elevation range. You can open a landing door from the adjacent incline square. It lets you through its wall on that stair. If a single step joins two landing doors, both must be open. Other doors and items on the floor below remain out of reach. Drop and place items after stepping off.

### Elevators (World Builder)

- In World Builder, choose **Elevators**, then **Add elevator** or an existing elevator. A new elevator starts with one stop where you stand, named after the smallest named region there (or left blank for the floor's name). Add more stops after creating it. Choose **Create elevator** to save the draft. Edits to existing elevators save as the grid accepts them.
- **Stops**, on a saved elevator, opens the stop editor, which works like the effects editor. It lists the stops in the order the car travels them, each with its floor name and `x, y, z`. **Add stop** adds a stop at your current square, after the last one, even where a stop already is; Edit it to move it. **World issues** lists two stops on one square until one is moved or removed. Until then the car is out of service: calling it, boarding it and choosing a floor are refused with that square named, while Status still reads and the stop editor stays open to finish the route. In the World Builder list, an elevator reads its name and number of stops. A stop's context menu offers **Edit**, Bypass, Move up, Move down and Remove. Enter opens a stop with **Name**, **X**, **Y** and **Z**. **Name**, such as Lobby or Food Court, replaces the floor's name in the stop list, the stop chooser, status and arrival announcements; leave it empty to use the floor's name, and rename stops even while the car is in use. Left and Right step X, Y and Z, and Enter types a whole number. The stop's page also offers **Bypass**, **Move up**, **Move down** and **Remove stop**; Alt+Up and Alt+Down move the selected stop. From the stop list, a move, bypass or other stop action keeps the list open with that stop selected; from a stop's page, you stay on its page. A bypassed stop is a waypoint: the car passes through it, but nobody can call the car there or choose it, and it needn't be on a platform. An elevator keeps at least one stop; while you work, it may serve fewer than two, and **World issues** lists it until it can take riders somewhere. A refused change is announced and leaves the editor where it was. The car moves in a straight line from one stop to the next and passes stops between its position and its destination without opening, so one car can climb a shaft, cross a floor or run diagonally. Stops can change only while the car is parked and empty with no calls waiting. **Speed** controls squares traveled per second along the route, defaulting to 10, and **Door open seconds** how long the door stays open.
- **Emitted sound** and **Outside emitted sound** accept recordings, live streams and playlists. Each playlist loops independently. The emitter settings appear once a sound is chosen, and **Emit effects** opens the shared effects editor.
- **Outside emitted sound** uses the same picker and defaults to None. Its volume, range, speed, tempo, initial delay, loop delay, effects, directional setting and facing are independent of the cabin emitter. The outside effects editor previews the outside sound. Both sounds can play together. Passengers hear the exterior through the doors, and nearby players outside hear it in the open air with ordinary wall attenuation.
- **World issues** lists an elevator with no stop on a platform and each stop that opens into the air.
- **Delete elevator** asks for confirmation and works only while the car is parked and empty.

### Named regions and ambiances (World Builder)

- In **Regions** or **Ambiances**, choose **Add region** or **Add ambiance** to create one at your current square. Set **Start Z** and **End Z** for its inclusive elevation span. **Slide Z** moves both elevations together, keeping the height. The X and Y rows work the same way. Single-elevation regions use equal Z endpoints.
- `Up` / `Down`: Browse Name, start/end X, Y and Z, and the slide rows. The Ambiance editor also offers Type, Volume, Fade distance and Effects.
- `Left` / `Right`: Adjust the selected edge, slide, type, or numeric property. `Enter` opens a type selector or name/numeric entry; `Space` reads its tooltip and controls.
- `Escape`: Cancel text/selection or return to the previous menu. Deletion uses the shared confirmation dialog.
- World audio layer (`4`): Includes ambiance loops. An ambiance plays at its configured volume throughout its bounds, and fades with distance from its nearest point. One ambiance keeps the same playback as you move between elevations it spans. `Shift+4` changes HRTF as usual.
- Value adjustments play one confirmation when accepted by the server. Pressing past an existing numeric limit plays only the boundary sound.

### Sound library

Choose a playlist for **Use sound**, **Play sound** or **Contact sound** to hear one recording per event. The picker counts usable recordings. Streams and unavailable entries are skipped. For a widget or a Play sound rule, choose **Random** (the default), **Sequential** to follow list order and wrap, or **Shuffle** to use each entry once per round. Wall contacts always pick randomly.

Open **Sounds** in World Builder to manage the grid's library. An item's **Use sound** or **Emitted sound**, an ambiance's sound, or a wall's **Contact sound** opens the same picker. A field with a library assignment opens on that entry in Sounds, Links or Playlists. Use Up or Down to browse from there, choose **None** at the top of the list to clear a field that permits it, or press Escape to choose a different source. Search by name, press Space for help, and press Enter to choose.

Press Shift+Enter to start or stop a private preview, played at the sound's library volume. Right-click a sound, press Applications or Shift+F10, or choose **Source actions** to open its menu. The menu offers preview and the source actions available to you. For example, **Test source** checks the link and whether your browser can play it. With permission, **Add link** and **Upload file** are available inside the picker. A successful upload or link addition highlights the new sound. **Rename** changes only the library name. On a link, **Change URL** opens the current URL for editing and keeps the name, type and assignments. On an upload, **Replace file** opens the file chooser and keeps the name and assignments. **Volume** shows the sound's current percent and sets how loud it plays everywhere it is used, from 0 to 100. A rejected change keeps your draft so you can correct it and press Enter again. Escape or cancelling the file chooser returns to the sound's actions. While the grid saves, checks, tests or uploads, you hear a progress message only if it takes more than half a second. A long upload then reports its percentage at most every two seconds.

The grid offers **Delete sound** for an unused resource you can edit. The confirmation names the sound and defaults to No. If the sound changes or someone assigns it before you confirm, the grid refuses the deletion.

### Item actions

In **World Builder → Sounds → Playlists**, choose **New playlist** or open an existing list and choose **Edit playlist**. Shift+Enter previews the selected entry privately. Enter offers move and removal actions. Choose **Save playlist** to publish changes.

For a radio playing a playlist, choose **Next station or track** or **Previous station or track** from Item actions to change the shared station. **Random** allows repeats and **Shuffle** plays entries in a shuffled order. Turning either one on turns the other off. Turn both off for sequential order. **Repeat** cycles through Off, One and All. A live station keeps playing until you change it. Background playback failures are logged silently in the browser console. **Retry audio** appears in Item actions when you can retry on this device.

Right-click an item on the map to open its actions. In the item list (Shift+I), press Applications or Shift+F10, or use Commands on touch. The menu shows the actions you have permission to use on the selected item. **Edit item**, **Transfer ownership**, and **Duplicate here** work from any square when the item is on the ground or you are holding it. Select a recipient and confirm to transfer ownership. The recipient list opens on its first name, and **Loading users** is spoken only if the list takes more than half a second. **Duplicate here** creates an independent copy you own on your current square. Choose **Pick up item** while standing on a carryable item and **Drop item** while holding it. To **Delete item**, stand on the item or hold it, then confirm.

**Rules**, in Item actions and in the `Z` menu, opens the item's rule list when you may edit its rules. **Variables**, right after it, opens the item's variables directly: **Add variable**, each variable with its current value, **Save variables** and **Reset**. Saving, or Escape with nothing changed, closes Variables and returns to the grid; Escape with unsaved changes asks first.

- The rule list's rows are **Add rule**, then each rule read as a sentence, then **Watch rule traces** (on or off).
- Enter on a rule offers **Edit**, **Check**, **Run now** and **Delete**. Delete asks you to press Enter again.
- Rules, a rule's conditions and actions, and variables are ordered lists. Right-click, Applications, Shift+F10 or Shift+K on an entry opens its actions menu from the grid: **Move up**, **Move down** where it can move, and **Remove** or **Delete**, plus a rule's **Edit**, **Check** and **Run now**, and an action's **Add action here**, which opens a new action before it, and **Duplicate**, which puts a copy with its conditions, but not its label, right after it and selects the copy. Alt+Up and Alt+Down move the entry directly. The grid confirms the new position, such as "Moved to 1.", and the cursor stays on the moved entry; at either end you hear "It cannot move further."
- The rule editor lists **Enabled**, **Trigger**, each **If** condition, **Add condition**, each **Then** action, **Add action**, **Cooldown** and **Save rule**. Enter on a trigger, condition or action opens its fields: **Kind**, **Not** for conditions, the kind's own fields, an action's own conditions and **Add condition**, an action's **Label**, and **Remove**. A **Go to** action's **Go to** row lists the rule's labels to choose from. These use the shared [property editor controls](#property-editors): Space reads a field's range, and on **Kind** it explains the current choice instead of the field. Enter on a sound field opens the sound chooser. Its context menu has **Edit template**, which opens text entry for `{result}` or a declared `{var:name}`. **Choose** can offer eligible sound-library sources as answers; later actions can play `{result}` or save it to a text or list variable. A typed sound name must identify one library entry, ignoring case, and is saved as its stable reference; templates are resolved again against the current library when played. While typing rule text, right-click, Applications or Shift+F10 opens **Variables**: `{actor}`, `{item}`, `{result}`, `{description}` and the item's saved variables. Choosing one inserts it at the cursor.
- Left and Right change on/off, number and choice rows in place; Enter on a text row opens it for typing. Changes are held by the grid until **Save rule** or **Save variables**. Escape with unsaved changes asks whether to discard them.
- **Check** reads whether the rule would run for you now without doing anything. **Run now** runs it for real; each step arrives as a private message. While watching, each step of a real firing arrives as a private message.
- If the grid takes more than half a second to answer, you hear "Working..." once.
- If someone else changed the item after you started editing, saving is refused and your draft stays open. Save again to keep your version.
- Watching stays on after you close the editor, until you turn it off or log out.

Once editable properties are open, you can continue changing that item if the player moves off it. Closing the editor ends that access. Permissions and ownership are checked for every edit.


### Interactive item menus

The grid describes item interactions as lists, text entry, and default-No confirmations. Use Up/Down to browse, Enter to choose, Space to hear the selected row's help, and Escape to return to the parent view or grid. The grid supplies action IDs, text labels, and character limits; rejected edits keep the draft for correction. Whiteboard navigation and actions are covered under [Items](#items).

### Platform and region editors

Platform and region editors use the same [property editor controls](#property-editors). Up/Down browses fields; Left/Right and Page keys adjust values; Enter opens text or coordinate entry or an option list; Space reads field help. The grid validates each edit against current world state and returns the accepted value. If another builder changes the object while an editor or delete confirmation is open, review the refreshed values after a stale edit is rejected. Platform creation starts from a grid-provided draft; region creation starts at the current tile.

Coordinate properties offer **Complete coordinates** and individual **X**, **Y**, **Z** rows followed by **Save coordinates**. Complete entry accepts exactly three signed integers separated by commas. Enter accepts direct entry into the same local draft used by axis adjustments. Left/Right and Page Up/Down adjust a selected axis using projected limits. In an axis text field, Up/Down steps the typed value. Switching entry methods preserves all three values. Save submits the complete tuple once. The grid checks current permissions, revision and destination rules. Escape from direct entry returns to its row. Escape from the menu cancels the entire draft. Touch uses signed text entry with the same parser.


Platform and named-region property menus include **Environment priority** and
**Environmental effects**. Priority uses the shared numeric field controls;
higher values win where configured environments overlap, with stable identity
breaking ties. An empty effects chain leaves that space unconfigured. The
Environmental effects row opens the same ordered stage editor used by item and
ambiance effects, including its field help and private preview. Permission and
revision are checked again when an adjustment is submitted. Live application of
these environment profiles is completed by the dependent renderer migration.
