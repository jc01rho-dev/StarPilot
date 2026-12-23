import unittest
from unittest.mock import Mock
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch
from openpilot.starpilot.conditional_mode.preferences import MPH_TO_MPS, SavedPreferences, decode_preferences, encode_preferences
from openpilot.starpilot.conditional_mode.actions import commit_manual, stock_document
from openpilot.starpilot.conditional_mode.policy import ModeChoice
from openpilot.starpilot.conditional_mode.manual_saved import SavedCodes, decode as decode_manual, encode as encode_manual
from openpilot.starpilot.ui.feature_settings_state import FeaturePage, FeatureSettingsRequest, row_change
import subprocess
import sys
from openpilot.starpilot.ui.tests.conditional_feature_preserved_fixture import PreservedConditionalFixture
from openpilot.starpilot.ui.tests.test_conditional_feature import required_change


class TestPreservedConditionalManual(PreservedConditionalFixture, unittest.TestCase):
  def test_bounds_and_manual_persistence_clears_only_selected_code(self):
    row = self.row("conditional:cem:model_stop_s", FeaturePage.CONDITIONAL_CEM)
    forged = FeatureSettingsRequest(row.key, row.source, "100", vehicle_fingerprint=row.vehicle_fingerprint,
                                    capability=row.capability, dependencies=row.dependencies, display_unit=row.display_unit)
    self.assertFalse(self.owner.apply(forged))
    self.assertIsNone(self.params.get("ConditionalModeConfig"))
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    persist = self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM)
    self.assertEqual(persist.value, "Off")
    self.assertTrue(self.owner.apply(required_change(persist)))
    self.assertTrue(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).cem.persist_manual)
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=0, ccm=1))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    self.assertTrue(self.owner.apply(required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))))
    self.assertFalse(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).cem.persist_manual)
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=0, ccm=1))

  def test_manual_source_stale_and_partial_clear_cannot_resurrect_override(self):
    from openpilot.starpilot.conditional_mode import actions
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    config_path = Path(self.params.get_param_path("ConditionalModeConfig"))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    request = required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=1, ccm=1)))
    self.assertFalse(self.owner.apply(request))
    self.assertFalse(config_path.exists())
    request = required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))
    original = actions.os.replace
    def fail_config(source, destination):
      if Path(destination) == config_path:
        raise OSError("simulated config rename failure")
      return original(source, destination)
    with patch.object(actions.os, "replace", side_effect=fail_config):
      self.assertFalse(self.owner.apply(request))
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=0, ccm=1))
    self.assertFalse(config_path.exists())

  def test_failed_manual_clear_never_changes_config(self):
    from openpilot.starpilot.conditional_mode import actions
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    config_path = Path(self.params.get_param_path("ConditionalModeConfig"))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    request = required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))
    original = actions.os.replace
    def fail_manual(source, destination):
      if Path(destination) == manual_path:
        raise OSError("simulated manual rename failure")
      return original(source, destination)
    with patch.object(actions.os, "replace", side_effect=fail_manual):
      self.assertFalse(self.owner.apply(request))
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=2, ccm=1))
    self.assertFalse(config_path.exists())

  def test_parked_authority_loss_after_clear_leaves_config_off(self):
    from openpilot.starpilot.conditional_mode.preferences import encode_preferences
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    config_path = Path(self.params.get_param_path("ConditionalModeConfig"))
    original = encode_manual(SavedCodes(cem=2, ccm=1))
    manual_path.write_bytes(original)
    desired = SavedPreferences()
    desired = replace(desired, cem=replace(desired.cem, persist_manual=True))
    calls = 0
    def authority():
      nonlocal calls
      calls += 1
      return calls < 3
    result = commit_manual(self.params, expected_config=None, expected_units=None, expected_safe=None,
                           expected_manual=original, authorized=authority, choice=ModeChoice.CEM,
                           config_raw=encode_preferences(desired))
    self.assertTrue(result.manual_cleared)
    self.assertFalse(result.committed)
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=0, ccm=1))
    self.assertFalse(config_path.exists())

  def test_stock_is_not_a_manual_saved_family(self):
    path = Path(self.params.get_param_path("ConditionalManualState"))
    raw = encode_manual(SavedCodes(cem=2, ccm=1))
    path.write_bytes(raw)
    result = commit_manual(self.params, expected_config=None, expected_units=None, expected_safe=None,
                           expected_manual=raw, authorized=lambda: True, choice=ModeChoice.STOCK,
                           config_raw=stock_document())
    self.assertFalse(result.committed)
    self.assertEqual(path.read_bytes(), raw)
    malformed_commit = Mock(wraps=commit_manual)
    result = malformed_commit(self.params, expected_config=None, expected_units=None, expected_safe=None,
                              expected_manual=raw, authorized=lambda: True, choice="conditional_experimental",
                              config_raw=stock_document())
    malformed_commit.assert_called_once()
    self.assertFalse(result.committed)
    self.assertEqual(path.read_bytes(), raw)

  def test_invalid_manual_bytes_need_explicit_confirmed_reset(self):
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    manual_path.write_bytes(b'{"version":9}')
    persist = self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM)
    self.assertFalse(persist.available)
    reset = self.row("conditional:manual_reset")
    request = FeatureSettingsRequest(reset.key, reset.source, "confirm", vehicle_fingerprint=reset.vehicle_fingerprint,
                                     capability=reset.capability, dependencies=reset.dependencies)
    self.assertFalse(self.owner.apply(request))
    self.assertEqual(manual_path.read_bytes(), b'{"version":9}')
    request = replace(request, confirmation=True)
    self.parked = False
    self.assertFalse(self.owner.apply(request))
    self.parked = True
    self.assertTrue(self.owner.apply(request))
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes())

  def test_active_manual_writer_lease_defers_persist_toggle(self):
    from openpilot.starpilot.conditional_mode.manual_saved import manual_lock_path
    path = Path(self.params.get_param_path("ConditionalManualState"))
    path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    request = required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))
    script = "import fcntl,sys; f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); sys.stdin.read(1)"
    child = subprocess.Popen([sys.executable, "-c", script, str(manual_lock_path(self.params))],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
      assert child.stdout is not None
      self.assertEqual(child.stdout.readline().strip(), "ready")
      self.assertFalse(self.owner.apply(request))
      self.assertEqual(decode_manual(path.read_bytes()), SavedCodes(cem=2, ccm=1))
      self.assertIsNone(self.params.get("ConditionalModeConfig"))
    finally:
      child.communicate(input="x", timeout=5)
    self.assertTrue(self.owner.apply(request))

  def test_safe_mode_source_change_invalidates_pending_toggle(self):
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    manual_path.write_bytes(encode_manual(SavedCodes(cem=2, ccm=1)))
    request = required_change(self.row("conditional:cem:persist_manual", FeaturePage.CONDITIONAL_CEM))
    self.params.put_bool("SafeMode", True, block=True)
    self.assertFalse(self.owner.apply(request))
    self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes(cem=2, ccm=1))
    self.assertIsNone(self.params.get("ConditionalModeConfig"))

  def test_valid_other_unit_value_can_step_down_without_clamping_on_render(self):
    preferences = SavedPreferences()
    preferences = replace(preferences, cem=replace(preferences.cem, speed_mps=99 * MPH_TO_MPS))
    path = Path(self.params.get_param_path("ConditionalModeConfig"))
    path.write_bytes(encode_preferences(preferences))
    self.params.put_bool("IsMetric", True, block=True)
    row = self.row("conditional:cem:speed_mps", FeaturePage.CONDITIONAL_CEM)
    self.assertGreater(float(row.value), 150.0)
    self.assertEqual(row.maximum, float(row.value))
    self.assertIsNone(row_change(row, 1))
    self.assertTrue(self.owner.apply(required_change(row, -1)))
    self.assertLess(decode_preferences(path.read_bytes()).cem.speed_mps, 99 * MPH_TO_MPS)
    preferences = SavedPreferences()
    preferences = replace(preferences, cem=replace(preferences.cem, signal_lane_width_m=15.0),
                          ccm=replace(preferences.ccm, set_speed_margin_mps=30 / 3.6))
    path.write_bytes(encode_preferences(preferences))
    self.params.put_bool("IsMetric", False, block=True)
    for key, page, old in (("conditional:cem:signal_lane_width_m", FeaturePage.LANE_CHANGE, 15.0),):
      row = self.row(key, page)
      self.assertGreater(float(row.value), 15.0)
      self.assertTrue(self.owner.apply(required_change(row, -1)))
      current = decode_preferences(path.read_bytes())
      section, field = key.split(":")[1:]
      self.assertLess(getattr(getattr(current, section), field), old)
