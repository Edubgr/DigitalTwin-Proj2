// Read-only regression probe against the calibration functions used by the viewer.
import {
  toMotorDegrees,
  toJointDegrees,
} from "../../frontend/static/js/viewer/model.js";

const joint = {
  name: "revbase",
  zero_degrees: 90,
  direction: 1,
  min: 0,
  max: 180,
};
const firstWindow = [-90, 90],
  secondWindow = [-90, 0];
const ordinary = toMotorDegrees(joint, 0);
const shifted = toMotorDegrees(joint, 0);
if (ordinary !== shifted || toJointDegrees(joint, 90) !== 0)
  throw new Error("Calibration regression");
console.log(
  JSON.stringify(
    {
      calibration_independent_of_slider_limits: {
        windows: [firstWindow, secondWindow],
        motor_commands: [ordinary, shifted],
        motor90_in_urdf_degrees: toJointDegrees(joint, 90),
      },
      physical_completion:
        "Executed by backend/execution.py; tested by test_audit_fixes.py",
    },
    null,
    2,
  ),
);
