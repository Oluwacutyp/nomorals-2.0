"""Hardware organ — Devon's physical devices.

Two halves, one organ:

* the Azure Kinect depth sensor (``nomorals.hardware.kinect``) —
  ctypes bindings over libk4a/libk4arecord, calibration, frames,
  recording/playback and the end-to-end ``probe()``.
* the robot daemon (``nomorals.hardware.robot``) — differential-drive
  kinematics, occupancy grid, serial seam; driven from chat
  (``/robot``), CLI (``nm robot``) and the ``robot`` brain tool.

First-class surfaces: ``/kinect`` + ``nm kinect`` + the ``kinect``
brain tool run the Kinect probe; ``/robot`` + ``nm robot`` + the
``robot`` brain tool drive the daemon. With no hardware attached both
halves say so by name — a simulated drive or a missing SDK is a
report, never a silent skip and never a fake reading.
"""

from __future__ import annotations

from . import kinect, robot

__all__: list[str] = ["kinect", "robot"]
