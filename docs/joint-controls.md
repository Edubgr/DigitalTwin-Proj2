# Joint controls

The 3D viewer saves edited joint limits in this browser's local storage, keyed
by the model fingerprint. Reloading preserves them; **↺ URDF** restores and
saves the default limits. A different model uses its own defaults. This does
not change the robot's physical calibration or the dashboard's servo ranges.

**Plan before execute** is enabled by default:

- Enabled: changing a joint updates the target ghost. Planning starts five
  seconds after the slider is released; **Execute** starts the movement.
- Disabled: each slider input sends that joint's target immediately, without
  MoveIt planning. Physical movement requires active **RUN**. Otherwise the
  enabled dynamic simulation receives the direct target; with dynamics disabled,
  only the local model is updated.

Changing this button never sends a movement. It cancels pending slider planning
and invalidates the previous plan. Reloading always returns to planned mode.
Direct control is unavailable during a sequence, playback, MIRROR, or while
another session owns control. Direct control retains servo angle limits but does
not perform MoveIt trajectory/collision validation.

## Repeating a Path

Select **Repeat path**, then **Execute Sequence**, to repeat every saved position
and gripper action in order. Each new cycle plans from the current position back
to the first saved position. Uncheck the option to finish after the current cycle,
or press **Stop path** to cancel the active sequence and request STOP immediately.
A rejected step, lost connection, or execution cancellation prevents further
cycles. Repeat is off on page load and never starts automatically.

**Step delay (s)** adds a configurable pause between Path steps (positions and
gripper open/close actions), including the last-to-first transition when repeating.
The default is 1 second; 0 disables the extra pause. Values from 0 to 60 seconds
are saved in this browser. **Stop path** cancels a pending pause immediately.
This setting does not affect dashboard/direct sliders or individual step execution.
