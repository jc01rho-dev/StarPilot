import unittest

from opendbc.car import structs
from opendbc.safety.tests.libsafety import libsafety_py


class TestProfileGuards(unittest.TestCase):
  def setUp(self):
    self.safety = libsafety_py.libsafety
    self.safety.init_tests()
    self.addCleanup(self.safety.set_alternative_experience, 0)

  def test_camera_brake_rejects_unadmitted_word_and_full_table(self):
    for admitted in (False, True):
      self.assertTrue(self.safety.safety_test_gm_camera_brake_guard(admitted))

  def test_refresh_main_policy(self):
    self.safety.set_alternative_experience(32)
    for word in (0x840E, 0x8C0E):
      self.assertEqual(self.safety.set_safety_hooks(structs.CarParams.SafetyModel.hyundai, word), 0)
      self.assertTrue(self.safety.safety_test_hyundai_main_tracks())
