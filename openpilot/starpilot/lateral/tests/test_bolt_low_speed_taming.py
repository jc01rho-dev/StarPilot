import unittest
from types import SimpleNamespace

import numpy as np

from opendbc.car.gm.interface import CarInterface
from opendbc.car.gm.tests.test_bolt_cc import params
from opendbc.car.gm.values import CAR
from opendbc.car.vehicle_model import VehicleModel
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.starpilot.lateral.torque_extension import selected_policy
from openpilot.starpilot.lateral.torque_shaping import KP, LOW_SPEED_X, LOW_SPEED_Y, MIN_SPEED


def logged_error(identity, speed, accel):
  cp = params(identity, alpha=True).as_reader()
  controller = LatControlTorque(cp, CarInterface(cp), 0.01)
  vm = VehicleModel(cp)
  cs = SimpleNamespace(vEgo=speed, steeringAngleDeg=0.0, steeringPressed=False, steeringRateDeg=0.0, standstill=False)
  live = SimpleNamespace(angleOffsetDeg=0.0, roll=0.0)
  curvature = accel / speed**2
  for _ in range(selected_policy(controller).buffer_len):
    controller.update(False, cs, vm, live, False, curvature, False, 0.2)
  _, _, logged = controller.update(True, cs, vm, live, False, curvature, False, 0.2)
  return logged.error


def low_speed_factor(speed):
  return (np.interp(speed, LOW_SPEED_X, LOW_SPEED_Y) / max(speed, MIN_SPEED)) ** 2


class TestBoltLowSpeedTaming(unittest.TestCase):
  def test_gen2018_p_term_is_tamed_below_transition_speed(self):
    speed = 19 / 3.6
    expected = 1.0 * (1 + 0.5 * low_speed_factor(speed) / KP)
    self.assertAlmostEqual(logged_error(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0), expected, places=9)

  def test_gen2018_p_term_is_stock_above_transition_speed(self):
    speed = 40 / 3.6
    expected = 1.0 * (1 + low_speed_factor(speed) / KP)
    self.assertAlmostEqual(logged_error(CAR.CHEVROLET_BOLT_CC_2018_2021, speed, 1.0), expected, places=9)

  def test_other_generations_keep_stock_low_speed_p_term(self):
    speed = 19 / 3.6
    expected = 1.0 * (1 + low_speed_factor(speed) / KP)
    self.assertAlmostEqual(logged_error(CAR.CHEVROLET_BOLT_CC_2022_2023, speed, 1.0), expected, places=9)
