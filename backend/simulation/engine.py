"""Headless fixed-base MuJoCo adapter; profile order is never assumed to be DOF order."""

import math

import mujoco
import numpy as np


class DynamicsEngine:
    def __init__(self, description):
        self.description = description
        spec = mujoco.MjSpec.from_string(description.urdf)
        coupled = not np.allclose(description.coordinate_matrix, np.eye(len(description.joints)))
        if coupled:
            # Tendon armature represents the full B.T*I*B motor inertia, B=A^-1.
            for joint, row in zip(description.joints, description.coordinate_inverse, strict=True):
                if joint.rotor_inertia:
                    tendon = spec.add_tendon(
                        name=f"drive_inertia_{joint.name}", armature=joint.rotor_inertia
                    )
                    for source, coefficient in zip(description.joints, row, strict=True):
                        if coefficient:
                            tendon.wrap_joint(source.name, float(coefficient))
        for obstacle in description.profile.get("scene", {}).get("environment", []):
            roll, pitch, yaw = [value / 2 for value in obstacle["rpy"]]
            cr, sr, cp, sp, cy, sy = (
                math.cos(roll),
                math.sin(roll),
                math.cos(pitch),
                math.sin(pitch),
                math.cos(yaw),
                math.sin(yaw),
            )
            quat = [
                cr * cp * cy + sr * sp * sy,
                sr * cp * cy - cr * sp * sy,
                cr * sp * cy + sr * cp * sy,
                cr * cp * sy - sr * sp * cy,
            ]
            spec.worldbody.add_geom(
                name=f"twin-env-{obstacle['name']}",
                type=mujoco.mjtGeom.mjGEOM_BOX,
                pos=obstacle["position"],
                quat=quat,
                size=[value / 2 for value in obstacle["size"]],
                contype=1 if description.profile.get("contacts_enabled") else 0,
                conaffinity=1 if description.profile.get("contacts_enabled") else 0,
            )
        self.model = spec.compile()
        self.model.opt.timestep = description.timestep
        self.model.opt.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
        self.data = mujoco.MjData(self.model)
        self._gravity_data = mujoco.MjData(self.model)
        ids = [
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, joint.name)
            for joint in description.joints
        ]
        if any(index < 0 for index in ids) or self.model.nv != len(ids):
            raise ValueError("Compiled joints do not match the profile")
        self.q_indices = self.model.jnt_qposadr[ids]
        self.v_indices = self.model.jnt_dofadr[ids]
        self.model.dof_armature[self.v_indices] = (
            0 if coupled else [joint.rotor_inertia for joint in description.joints]
        )
        # All friction belongs to the configurable actuator model.
        self.model.dof_damping[:] = 0
        self.model.dof_frictionloss[:] = 0
        self.set_gravity(True)
        self.reset([joint.initial_degrees for joint in description.joints])

    @property
    def position(self):
        return self.description.from_urdf(self.data.qpos[self.q_indices])

    @property
    def velocity(self):
        return self.description.from_urdf(self.data.qvel[self.v_indices])

    def set_gravity(self, enabled):
        self.model.opt.gravity[:] = self.description.gravity if enabled else [0, 0, 0]
        mujoco.mj_forward(self.model, self.data)

    def reset(self, degrees):
        mujoco.mj_resetData(self.model, self.data)
        self.data.qpos[self.q_indices] = self.description.to_urdf(
            [
                joint.to_radians(value)
                for joint, value in zip(self.description.joints, degrees, strict=True)
            ]
        )
        mujoco.mj_forward(self.model, self.data)

    def gravity_torque(self):
        # Zero velocity isolates g(q), excluding the Coriolis component of qfrc_bias.
        self._gravity_data.qpos[:] = self.data.qpos
        self._gravity_data.qvel[:] = 0
        mujoco.mj_forward(self.model, self._gravity_data)
        return self.description.coordinate_matrix.T @ self._gravity_data.qfrc_bias[self.v_indices]

    def step(self, torque):
        self.data.qfrc_applied[:] = 0
        self.data.qfrc_applied[self.v_indices] = self.description.coordinate_inverse.T @ torque
        mujoco.mj_step(self.model, self.data)
        if any(
            self.data.warning[warning].number
            for warning in (
                mujoco.mjtWarning.mjWARN_BADQPOS,
                mujoco.mjtWarning.mjWARN_BADQVEL,
                mujoco.mjtWarning.mjWARN_BADQACC,
            )
        ):
            raise RuntimeError("Numerical instability detected by the physics engine")
        # Operational end stops; prevent integration from leaving the calibrated window.
        position, velocity = self.position, self.velocity
        clipped = False
        for index, joint in enumerate(self.description.joints):
            low, high = joint.limits
            value = position[index]
            if value < low or value > high:
                clipped = True
                position[index] = np.clip(value, low, high)
                if (value < low and velocity[index] < 0) or (value > high and velocity[index] > 0):
                    velocity[index] = 0
        if clipped:
            self.data.qpos[self.q_indices] = self.description.to_urdf(position)
            self.data.qvel[self.v_indices] = self.description.to_urdf(velocity)
            mujoco.mj_forward(self.model, self.data)
        if not np.all(np.isfinite(self.data.qpos)) or not np.all(np.isfinite(self.data.qvel)):
            raise RuntimeError("Non-finite dynamic state")

    def positions_degrees(self):
        return [
            joint.to_degrees(value)
            for joint, value in zip(self.description.joints, self.position, strict=True)
        ]
