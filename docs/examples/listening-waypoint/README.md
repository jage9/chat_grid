# Listening waypoint

Copy this directory to `server/app/items/types/listening_waypoint/` to install
the example. Its primary use runs a starting **Teleport** rule that travels to
the **destination** shown in its properties. Its secondary use privately reports
the current track and elapsed time for **Playlist source item ID**.

Place a widget with a playlist, then place two waypoints on the listener's
square within the widget's hearing range. Set each waypoint's source field
to the widget ID. Use either waypoint's secondary action, change the selected
track through the widget's ordinary playlist controls, then check the other
waypoint. Both resolve the widget's live playhead, including elapsed time.

The package calls `received_playlist` with the actor and the currently offered
secondary action. The projection checks the live session, item identity,
action offer and listener-specific source admission. A source must be on the
ground, enabled and playing a playlist. Only the requesting actor receives
the readout. Moving the source out of range, picking it up, deleting it or
revoking item use takes effect on the next request.

The example links existing public item playback metadata. The source owns
the timer, selection and operator controls. [Installed example test](../../../server/tests/test_runtime_example.py)
