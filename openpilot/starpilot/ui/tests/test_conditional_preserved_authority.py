import unittest
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from openpilot.starpilot.ui.wheel_feature import PREFIX as BUTTON_PREFIX
from openpilot.starpilot.conditional_mode.preferences import SavedPreferences, decode_preferences, encode_preferences
from openpilot.starpilot.conditional_mode.actions import stock_document
from openpilot.starpilot.conditional_mode.runtime_settings import ConditionalSettingsOwner
from openpilot.starpilot.conditional_mode.policy import ModeChoice
from openpilot.starpilot.ui.feature_settings_state import FeaturePage, FeatureSettingsRequest
from openpilot.starpilot.ui.tests.conditional_feature_preserved_fixture import PreservedConditionalFixture
from openpilot.starpilot.ui.tests.test_conditional_feature import required_change


class TestPreservedConditionalAuthority(PreservedConditionalFixture, unittest.TestCase):
  def test_retired_chill_mode_uses_automatic_and_has_no_editable_menu(self):
    from openpilot.starpilot.ui.conditional_status import configured_choice
    path = Path(self.params.get_param_path("ConditionalModeConfig"))
    raw = encode_preferences(replace(SavedPreferences(), mode=ModeChoice.CCM))
    path.write_bytes(raw)
    self.assertEqual(self.row("conditional:mode").value, "Automatic")
    self.assertEqual(configured_choice(self.params), ModeChoice.CEM)
    settings = ConditionalSettingsOwner(self.params)
    snapshot = settings.refresh(1_000_000_000)
    verdict = settings.verdict(snapshot, now_mono_ns=1_000_000_000, drive_id=1)
    assert verdict.selection is not None
    self.assertEqual(verdict.selection.choice, ModeChoice.CEM)
    self.assertFalse(any(row.page == FeaturePage.CONDITIONAL_CCM for row in self.rows()))
    self.assertEqual(self.rows(FeaturePage.CONDITIONAL_CCM), ())
    retired = FeatureSettingsRequest("conditional:ccm:launch_assist", raw, "On", confirmation=True)
    self.assertFalse(self.owner.apply(retired))
    self.assertEqual(path.read_bytes(), raw)

  def test_chill_label_and_signal_rows_preserve_existing_consumers(self):
    path = Path(self.params.get_param_path("ConditionalModeConfig"))
    path.write_bytes(stock_document())
    original = path.read_bytes()
    mode = self.row("conditional:mode")
    self.assertEqual(mode.value, "Chill")
    self.assertNotIn("Stock", mode.choices)
    self.assertEqual(path.read_bytes(), original)
    self.assertFalse(any(row.key.endswith((":signal_lane_detection", ":signal_lane_width_m"))
                         for row in self.rows(FeaturePage.CONDITIONAL_CEM)))
    row = self.row("conditional:cem:signal_lane_detection", FeaturePage.LANE_CHANGE)
    self.assertIn("requests End to End", row.reason)
    self.assertTrue(self.owner.apply(required_change(row)))
    saved = decode_preferences(path.read_bytes())
    self.assertEqual(saved.mode, ModeChoice.STOCK)
    self.assertNotEqual(saved.cem.signal_lane_detection, decode_preferences(original).cem.signal_lane_detection)
    mode = self.row("conditional:mode")
    self.assertTrue(self.owner.apply(replace(required_change(mode), value="Chill")))
    self.assertEqual(decode_preferences(path.read_bytes()).mode, ModeChoice.STOCK)

  def test_core_configuration_without_car_params_keeps_media_vehicle_bound(self):
    self.cp = None
    mode = self.row("conditional:mode")
    self.assertTrue(mode.available)
    self.assertIsNone(mode.vehicle_fingerprint)
    self.assertTrue(self.owner.apply(required_change(mode)))
    self.assertFalse(any(row.key.startswith(BUTTON_PREFIX) for row in self.rows(FeaturePage.WHEEL)))
    self.cp = SimpleNamespace(carFingerprint="UNSUPPORTED", openpilotLongitudinalControl=False,
                              pcmCruise=True, notCar=False, dashcamOnly=False, passive=False)
    threshold = self.row("conditional:cem:speed_mps", FeaturePage.CONDITIONAL_CEM)
    self.assertTrue(threshold.available)
    self.assertTrue(self.owner.apply(required_change(threshold)))
    pending = required_change(self.row("conditional:cem:open_road", FeaturePage.CONDITIONAL_CEM))
    self.parked = False
    self.assertFalse(self.owner.apply(pending))

  def test_native_authority_uses_system_long_without_pcm_cruise_veto(self):
    from openpilot.starpilot.ui import runtime_app
    shell = runtime_app.StarShellSession.__new__(runtime_app.StarShellSession)
    shell._mode = runtime_app.ShellMode.SETTINGS
    with patch.object(shell, "confirmed_offroad", return_value=True), \
         patch.object(runtime_app.ui_state, "CP", self.cp):
      self.assertTrue(shell._feature_authority("conditional"))
      self.assertTrue(shell._feature_authority("long"))
      assert self.cp is not None
      self.cp.openpilotLongitudinalControl = False
      self.assertFalse(shell._feature_authority("conditional"))
      self.assertFalse(shell._feature_authority("long"))
      self.assertTrue(shell._feature_authority("preferences"))
      self.cp.openpilotLongitudinalControl = True
      for field in ('passive', 'dashcamOnly', 'notCar'):
        with self.subTest(field=field):
          setattr(self.cp, field, True)
          self.assertFalse(shell._feature_authority("conditional"))
          self.assertFalse(shell._feature_authority("long"))
          self.assertTrue(shell._feature_authority("preferences"))
          setattr(self.cp, field, False)

  def test_native_saved_actions_use_settings_mode_and_supported_current_car(self):
    from openpilot.starpilot.ui import runtime_app
    shell = runtime_app.StarShellSession.__new__(runtime_app.StarShellSession)
    shell._mode = runtime_app.ShellMode.SETTINGS
    with patch.object(shell, "confirmed_offroad", return_value=False), \
         patch.object(runtime_app.ui_state, "CP", self.cp):
      self.assertTrue(shell._feature_authority("lane_change"))
      self.assertTrue(shell._feature_authority("conditional_wheel"))
      self.assertTrue(shell._feature_authority("conditional"))
      self.assertTrue(shell._feature_authority("aol"))
      shell._mode = runtime_app.ShellMode.ONROAD
      self.assertFalse(shell._feature_authority("lane_change"))
      self.assertFalse(shell._feature_authority("conditional_wheel"))

  def test_threshold_units_and_exact_source_guard(self):
    speed = self.row("conditional:cem:speed_mps", FeaturePage.CONDITIONAL_CEM)
    self.assertEqual(speed.unit, "mph")
    request = required_change(speed)
    self.params.put_bool("IsMetric", True, block=True)
    self.assertFalse(self.owner.apply(request))
    self.assertIsNone(self.params.get("ConditionalModeConfig"))
    speed = self.row("conditional:cem:speed_mps", FeaturePage.CONDITIONAL_CEM)
    self.assertEqual(speed.unit, "km/h")
    self.assertTrue(self.owner.apply(required_change(speed)))
    saved = decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes())
    self.assertAlmostEqual(saved.cem.speed_mps, 1 / 3.6)
    stale = required_change(self.row("conditional:cem:open_road", FeaturePage.CONDITIONAL_CEM))
    Path(self.params.get_param_path("ConditionalModeConfig")).write_bytes(b'{"bad":true}')
    self.assertFalse(self.owner.apply(stale))
