# Display panel

Copy the two Python files to `server/app/items/types/display_panel/`. Copy
`client/src/items/types/examples/displayPanel.ts` to
`client/src/items/types/display_panel/plugin.ts` and build the client.

Use a nearby panel to open its location readout. The grid checks the normal
use offer and issues a session ID. Escape sends that ID through
`item_session_exit`. Moving out of range or losing permission closes the
matching session through the grid's ordinary invalidation path.
