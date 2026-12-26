"""Failure-path proof for the hardware-mesh + robot chat controls.

Every ``_control_*`` method in ``runtime_hardware_mesh`` (and
``_control_robot``) ends its ``except`` with a ``record_failure``
call — and until this fix every one of those calls passed
``(self, exc, context=...)`` to a ``record_failure(site, exc)``
signature, so the failure path itself raised ``TypeError`` and the
real failure was never recorded. These tests force each control's
underlying sync call to raise and prove the reply is the honest
``<verb>: failed (...)`` text, the ledger holds the right site, and
no ``TypeError`` escapes.
"""
from __future__ import annotations

import pytest

from nomorals.agents.partner import failures as partner_failures
from nomorals.agents.partner.runtime_hardware_mesh import (
    RuntimeHardwareMeshMixin,
)
from nomorals.agents.partner.runtime_robot import RuntimeRobotMixin

# (tool module, sync fn, control method, tail that reaches the sync
#  call, expected ledger site)
CASES = [
    ("nomorals.tools.kinect", "kinect_query", "_control_kinect",
     "status", "hardware_mesh.kinect"),
    ("nomorals.tools.mesh", "mesh_query", "_control_mesh",
     "nodes", "hardware_mesh.mesh"),
    ("nomorals.tools.hub_server", "hub_server_sync", "_control_hubserver",
     "status", "hardware_mesh.hubserver"),
    ("nomorals.tools.native_kernels", "native_sync", "_control_native",
     "status", "hardware_mesh.native"),
    ("nomorals.tools.offline", "offline_sync", "_control_offline",
     "status", "hardware_mesh.offline"),
    ("nomorals.tools.devon_os", "devon_os_sync", "_control_devonos",
     "status", "hardware_mesh.devonos"),
    ("nomorals.tools.host_access", "host_access_sync", "_control_host",
     "status", "hardware_mesh.host"),
    ("nomorals.tools.power", "power_sync", "_control_powerplan",
     "status", "hardware_mesh.powerplan"),
    ("nomorals.tools.system_profile", "system_profile_sync",
     "_control_sysprofile", "", "hardware_mesh.sysprofile"),
]


@pytest.mark.parametrize("module,fn,method,tail,site", CASES)
def test_mesh_control_failure_path_records(monkeypatch, module, fn,
                                          method, tail, site):
    import importlib

    tool = importlib.import_module(module)

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tool, fn, _boom)
    partner_failures.clear_failures()
    mixin = RuntimeHardwareMeshMixin()
    reply = getattr(mixin, method)(tail, "test")
    assert "failed (boom)" in reply, reply
    assert "TypeError" not in reply
    recorded = partner_failures.recent_failures(limit=5)
    assert recorded, "failure path must record the failure"
    assert recorded[0].site == site
    assert recorded[0].exc_type == "RuntimeError"
    assert "boom" in recorded[0].message


def test_sysprofile_failure_path_exact_reply(monkeypatch):
    """The flagged call site: sysprofile's failure reply, verbatim."""
    from nomorals.tools import system_profile as sp

    def _boom(*args, **kwargs):
        raise RuntimeError("probe exploded")

    monkeypatch.setattr(sp, "system_profile_sync", _boom)
    partner_failures.clear_failures()
    mixin = RuntimeHardwareMeshMixin()
    reply = mixin._control_sysprofile("show", "test")
    assert reply == "sysprofile: failed (probe exploded)"
    assert partner_failures.recent_failures(limit=1)[0].site == \
        "hardware_mesh.sysprofile"


def test_robot_control_failure_path_records(monkeypatch):
    from nomorals.tools import robot as robot_tool

    def _boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(robot_tool, "robot_query", _boom)
    partner_failures.clear_failures()
    mixin = RuntimeRobotMixin()
    reply = mixin._control_robot("status", "test")
    assert "failed (boom)" in reply, reply
    assert "TypeError" not in reply
    recorded = partner_failures.recent_failures(limit=5)
    assert recorded and recorded[0].site == "robot.robot"
