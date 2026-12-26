import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from opendbc.car.gm.interface import CarInterface
from opendbc.car.gm.tests.test_bolt_cc import params
from opendbc.car.gm.values import CAR
from opendbc.car.vehicle_model import VehicleModel
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.starpilot.lateral import bolt_policy
from openpilot.starpilot.lateral.torque_extension import selected_policy
from openpilot.starpilot.lateral.torque_shaping import KP, LOW_SPEED_X, LOW_SPEED_Y, MIN_SPEED

real_get_friction = bolt_policy.get_friction


def low_speed_factor(speed):
  return (np.interp(speed, LOW_SPEED_X, LOW_SPEED_Y) / max(speed, MIN_SPEED)) ** 2


def run_update(identity, speed, accel):
  cp = params(identity, alpha=True).as_reader()
  controller = LatControlTorque(cp, CarInterface(cp), 0.01)
  vm = VehicleModel(cp)
  cs = SimpleNamespace(vEgo=speed, steeringAngleDeg=0.0, steeringPressed=False, steeringRateDeg=0.0, standstill=False)
  live = SimpleNamespace(angleOffsetDeg=0.0, roll=0.0)
  curvature = accel / speed**2
  for _ in range(selected_policy(controller).buffer_len):
    controller.update(False, cs, vm, live, False, curvature, False, 0.2)
  friction_inputs = []

  def record_friction(error, *args, **kwargs):
    friction_inputs.append(error)
    return real_get_friction(error, *args, **kwargs)

  with patch.object(bolt_policy, 'get_friction', side_effect=record_friction):
    _, _, logged = controller.update(True, cs, vm, live, False, curvature, False, 0.2)
  return logged.error, friction_inputs[-1]


class TestBoltLowSpeedTaming(unittest.TestCase):
  def test_gen2018_p_and_friction_inputs_are_tamed_at_19_kph(self):
    speed = 19 / 3.6
    lsf = low_speed_factor(speed)
    error, friction = run_update(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0)
    self.assertAlmostEqual(error, 1.0 * (1 + 0.5 * lsf / KP), places=6)
    self.assertAlmostEqual(friction, 1.0 * (1 + 0.25 * lsf / KP), places=6)

  def test_gen2018_taming_blends_linearly_at_midpoint(self):
    speed = 9.75
    lsf = low_speed_factor(speed)
    error, friction = run_update(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0)
    self.assertAlmostEqual(error, 1.0 * (1 + 0.75 * lsf / KP), places=6)
    self.assertAlmostEqual(friction, 1.0 * (1 + 0.625 * lsf / KP), places=6)

  def test_gen2018_is_stock_above_transition_speed(self):
    speed = 40 / 3.6
    lsf = low_speed_factor(speed)
    error, friction = run_update(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0)
    self.assertAlmostEqual(error, 1.0 * (1 + lsf / KP), places=6)
    self.assertAlmostEqual(friction, 1.0 * (1 + lsf / KP), places=6)

  def test_gen2018_right_curve_limit_still_applies_to_friction_input(self):
    speed = 17.5
    lsf = low_speed_factor(speed)
    error, friction = run_update(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0)
    self.assertAlmostEqual(error, 0.85 * (1 + lsf / KP), places=6)
    self.assertAlmostEqual(friction, 0.85 * (1 + lsf / KP), places=6)

  def test_other_generation_keeps_stock_inputs_at_19_kph(self):
    speed = 19 / 3.6
    lsf = low_speed_factor(speed)
    error, friction = run_update(CAR.CHEVROLET_BOLT_CC_2022_2023, speed, 1.0)
    self.assertAlmostEqual(error, 1.0 * (1 + lsf / KP), places=6)
    self.assertAlmostEqual(friction, 1.0 * (1 + lsf / KP), places=6)
