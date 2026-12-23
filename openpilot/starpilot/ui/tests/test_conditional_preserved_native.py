import unittest
from unittest.mock import Mock
from openpilot.starpilot.ui.presentation import BitmapFonts
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from openpilot.starpilot.conditional_mode.preferences import decode_preferences
from openpilot.starpilot.conditional_mode.manual_saved import SavedCodes, decode as decode_manual
from openpilot.starpilot.ui.feature_settings_state import FeatureInput, FeaturePage, FeatureSettingsRequest
from openpilot.starpilot.ui import feature_settings_compact as compact
from openpilot.starpilot.ui import feature_settings as large
from openpilot.starpilot.ui.presentation import Profile
import subprocess
import sys
from openpilot.starpilot.ui.tests.conditional_feature_preserved_fixture import PreservedConditionalFixture
from openpilot.starpilot.ui.tests.test_conditional_feature import required_change


class TestPreservedConditionalNative(PreservedConditionalFixture, unittest.TestCase):
  def test_core_configuration_survives_car_change_and_params_lock_contention(self):
    request = replace(required_change(self.row("conditional:mode")), value="Automatic")
    assert self.cp is not None
    self.cp.carVin = "VIN2"
    self.assertTrue(self.owner.apply(request))
    self.cp.carVin = "VIN1"
    Path(self.params.get_param_path("ConditionalModeConfig")).unlink()
    request = replace(required_change(self.row("conditional:mode")), value="Automatic")
    root = Path(self.params.get_param_path("ConditionalModeConfig")).parent.parent
    script = "import fcntl,sys; f=open(sys.argv[1],'a'); fcntl.flock(f,fcntl.LOCK_EX); print('ready',flush=True); sys.stdin.read(1)"
    child = subprocess.Popen([sys.executable, "-c", script, str(root / ".lock")],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
      assert child.stdout is not None
      self.assertEqual(child.stdout.readline().strip(), "ready")
      self.assertFalse(self.owner.apply(request))
      self.assertIsNone(self.params.get("ConditionalModeConfig"))
    finally:
      child.communicate(input="x", timeout=5)
    self.assertTrue(self.owner.apply(request))

  def test_large_hit_target_and_compact_parent_child_reset(self):
    state = self.owner.snapshot(FeaturePage.CONDITIONAL, parked=True, system_long=False,
                                lateral_context=False, metric=False)
    hit = FeatureInput.target(2000, 285, state)
    assert hit is not None and hit.row is not None
    self.assertEqual(hit.row.key, "conditional:mode")
    class Button:
      def __init__(self, text, value):
        self.text, self.value, self.click = text, value, None
      def set_click_callback(self, callback):
        self.click = callback
      def set_enabled(self, enabled):
        self.enabled = enabled
    class Scroller:
      def __init__(self, *_args):
        self.items = []
        self._scroller = self
      def add_widgets(self, widgets):
        self.items.extend(widgets)
      def dismiss(self, callback):
        callback()
    class Session:
      def __init__(self, owner):
        self.owner = owner
      def feature_snapshot(self, page):
        return self.owner.snapshot(page, parked=True, system_long=False, lateral_context=False, metric=False)
      def feature_request(self, request):
        return self.owner.apply(request)
    stack = []
    with patch.object(compact, "BigButton", Button), patch.object(compact, "GreyBigButton", Button), \
         patch.object(compact, "NavScroller", Scroller), \
         patch.object(compact, "SettingDescriptionDialog", Scroller), patch.object(compact.gui_app, "texture"), \
         patch.object(compact, "BigConfirmationCircleButton", side_effect=lambda _title, _icon, callback: SimpleNamespace(callback=callback)), \
         patch.object(compact.gui_app, "push_widget", stack.append), \
         patch.object(compact.gui_app, "get_active_widget", side_effect=lambda: stack[-1]):
      adapter = compact.FeatureSettingsCompact(Session(self.owner))
      adapter.open(FeaturePage.HUB)
      next(card for card in stack[-1].items if card.text == "driving modes").click()
      child = stack[-1]
      next(card for card in child.items if card.text == "driving mode").click()
      self.assertEqual(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).mode.value,
                       "stock")
      next(card for card in child.items if card.text == "automatic conditions").click()
      self.assertTrue(any(card.text.startswith("speed threshold") for card in stack[-1].items))
      stack.pop()
      Path(self.params.get_param_path("ConditionalModeConfig")).write_bytes(b'{"version":2}')
      adapter.open(FeaturePage.CONDITIONAL)
      next(card for card in stack[-1].items if card.text == "restore chill defaults").click()
      dialog = stack.pop()
      dialog.items[-1].callback()
      self.assertEqual(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).mode.value,
                       "stock")
      manual_path = Path(self.params.get_param_path("ConditionalManualState"))
      manual_path.write_bytes(b'{"version":9}')
      adapter.open(FeaturePage.CONDITIONAL)
      next(card for card in stack[-1].items if card.text == "reset remembered manual choices").click()
      dialog = stack.pop()
      dialog.items[-1].callback()
      self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes())

  def test_large_pane_renders_mode_and_child_labels_in_existing_geometry(self):
    labels = []
    fonts = SimpleNamespace(profile=Profile.LARGE,
                            draw=lambda value, *_args: labels.append(value),
                            measure=lambda value, _role, size: SimpleNamespace(width=len(value) * size * .5),
                            vertical_ink=lambda _value, _role, size: (size * .2, size * .8))
    state = self.owner.snapshot(FeaturePage.CONDITIONAL, parked=True, system_long=False,
                                lateral_context=False, metric=False)
    with patch.object(large.rl, "draw_rectangle_rounded"), patch.object(large.rl, "draw_rectangle_rounded_lines_ex"), \
         patch.object(large.rl, "draw_line"), patch.object(large.rl, "draw_line_ex"), patch.object(large.rl, "draw_circle"), \
         patch.object(large.clip, "begin_scissor_mode"), \
         patch.object(large.clip, "end_scissor_mode"):
      large.FeatureSettingsView(Mock(spec=BitmapFonts, **vars(fonts))).render(state)
    self.assertIn("Driving Modes", labels)
    self.assertIn("Driving Mode", labels)
    self.assertIn("Automatic conditions", labels)
    self.assertNotIn("Chill conditions", labels)

  def test_large_manual_reset_confirmation_revoked_on_navigation(self):
    from openpilot.starpilot.ui.runtime_app import StarShellSession
    from openpilot.starpilot.ui.settings_state import Destination
    from openpilot.starpilot.ui.shell import ShellMode
    from openpilot.system.ui.widgets import DialogResult
    manual_path = Path(self.params.get_param_path("ConditionalManualState"))
    manual_path.write_bytes(b'{"version":9}')
    row = self.row("conditional:manual_reset")
    request = FeatureSettingsRequest(row.key, row.source, "confirm", confirmation=True,
                                     vehicle_fingerprint=row.vehicle_fingerprint, capability=row.capability,
                                     dependencies=row.dependencies)
    session = StarShellSession.__new__(StarShellSession)
    session._mode = ShellMode.SETTINGS
    session.selected = Destination.DRIVING_CONTROLS
    session.feature_page = FeaturePage.CONDITIONAL
    session._lane_change_request_epoch = 0
    dialogs = []
    with patch.object(StarShellSession, "feature_request", side_effect=self.owner.apply), \
         patch("openpilot.system.ui.widgets.confirm_dialog.ConfirmDialog",
               side_effect=lambda *args, **kwargs: SimpleNamespace(callback=kwargs["callback"])), \
         patch("openpilot.starpilot.ui.runtime_app.gui_app.push_widget", dialogs.append):
      session._confirm_conditional(request)
      session._lane_change_request_epoch += 1
      dialogs[-1].callback(DialogResult.CONFIRM)
      self.assertEqual(manual_path.read_bytes(), b'{"version":9}')
      session._confirm_conditional(request)
      dialogs[-1].callback(DialogResult.CONFIRM)
      self.assertEqual(decode_manual(manual_path.read_bytes()), SavedCodes())
