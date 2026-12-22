"""Conditional driving settings through the shared gateway and its authenticated HTTP surface."""

from pathlib import Path

from openpilot.starpilot.galaxy.settings import AuthorityContext, SettingsChanged
from openpilot.starpilot.galaxy.tests.settings_http_fixture import SettingsHttpFixture
from openpilot.starpilot.galaxy.tests.test_settings import SettingsGatewayFixture


class ConditionalSettingsGatewayTest(SettingsGatewayFixture):
  def test_moved_signal_lane_preference_keeps_onroad_source_guards(self):
    from openpilot.starpilot.conditional_mode.preferences import decode_preferences
    self.context.value = AuthorityContext(False, None, None)
    page = self.page("lane_change")
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Signal lane detection")
    intent = self.gateway.preview(page["view"], index, 1, self.session, self.generation)
    self.assertTrue(self.gateway.confirm(intent["intent"], self.session, self.generation))
    saved = Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()
    self.assertEqual(decode_preferences(saved).cem.signal_lane_detection, intent["proposed"] == "On")
    page = self.page("lane_change")
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Signal lane width")
    intent = self.gateway.preview(page["view"], index, 1, self.session, self.generation)
    self.params.put_bool("IsMetric", True, block=True)
    self.assertFalse(self.gateway.confirm(intent["intent"], self.session, self.generation))
    self.assertEqual(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes(), saved)

  def test_conditional_intent_can_save_during_drive_and_rechecks_source(self):
    from openpilot.starpilot.conditional_mode.preferences import decode_preferences
    self.context.value.cp.pcmCruise = True  # Nidec still supports native long.
    self.params.put_bool("ExperimentalMode", True, block=True)
    page = self.page("conditional")
    self.assertEqual(page["rows"][0]["value"], "End to End")
    intent = self.gateway.preview(page["view"], 0, 0, self.session, self.generation, value="Chill")
    self.assertIn("Chill", intent["question"])
    self.context.value = AuthorityContext(False, self.context.value.cp, b"verified-cp")
    self.assertTrue(self.gateway.confirm(intent["intent"], self.session, self.generation))
    self.assertEqual(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).mode.value,
                     "stock")
    page = self.page("conditional/cem")
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Open road")
    intent = self.gateway.preview(page["view"], index, 1, self.session, self.generation)
    self.context.value = AuthorityContext(False, self.context.value.cp, b"different-cp")
    with self.assertRaises(SettingsChanged):
      self.gateway.confirm(intent["intent"], self.session, self.generation)

  def test_conditional_manual_persist_clears_only_selected_saved_code(self):
    from openpilot.starpilot.conditional_mode.manual_saved import SavedCodes, decode, encode
    from openpilot.starpilot.conditional_mode.preferences import decode_preferences
    manual = Path(self.params.get_param_path("ConditionalManualState"))
    manual.write_bytes(encode(SavedCodes(cem=2, ccm=1)))
    page = self.page("conditional/cem")
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Remember manual choice")
    self.assertTrue(page["rows"][index]["available"])
    intent = self.gateway.preview(page["view"], index, 1, self.session, self.generation)
    self.assertIn("Automatic", intent["question"])
    self.assertEqual(decode(manual.read_bytes()), SavedCodes(cem=2, ccm=1))
    self.assertTrue(self.gateway.confirm(intent["intent"], self.session, self.generation))
    self.assertEqual(decode(manual.read_bytes()), SavedCodes(cem=0, ccm=1))
    config = Path(self.params.get_param_path("ConditionalModeConfig"))
    self.assertTrue(decode_preferences(config.read_bytes()).cem.persist_manual)
    manual.write_bytes(b'{"version":7}')
    page = self.page("conditional")
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Reset remembered manual choices")
    intent = self.gateway.preview(page["view"], index, 0, self.session, self.generation)
    self.assertIn("both", intent["question"].lower())
    self.assertTrue(self.gateway.confirm(intent["intent"], self.session, self.generation))
    self.assertEqual(decode(manual.read_bytes()), SavedCodes())


class ConditionalSettingsHttpTest(SettingsHttpFixture):
  def test_conditional_mode_over_authenticated_loopback_http(self):
    from openpilot.starpilot.conditional_mode.preferences import decode_preferences
    self.context.value.cp.pcmCruise = True
    self.params.put_bool("ExperimentalMode", True, block=True)
    cookie = self.login()
    status, page, _ = self.request("/api/settings/pages/conditional", cookie=cookie)
    self.assertEqual(status, 200)
    self.assertEqual(page["rows"][0]["value"], "End to End")
    status, preview, _ = self.request("/api/settings/preview", cookie=cookie,
      payload={"view": page["view"], "row": 0, "value": "Chill"})
    self.assertEqual(status, 200)
    self.assertIsNone(self.params.get("ConditionalModeConfig"))
    self.context.value = AuthorityContext(False, self.context.value.cp, self.context.value.cp_raw)
    status, result, _ = self.request("/api/settings/confirm", cookie=cookie,
      payload={"intent": preview["intent"], "confirmed": True})
    self.assertEqual((status, result), (200, {"saved": True}))
    saved = Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()
    self.assertEqual(decode_preferences(saved).mode.value, "stock")

  def test_conditional_manual_persist_over_authenticated_loopback_http(self):
    from openpilot.starpilot.conditional_mode.manual_saved import SavedCodes, decode, encode
    from openpilot.starpilot.conditional_mode.preferences import decode_preferences
    manual = Path(self.params.get_param_path("ConditionalManualState"))
    manual.write_bytes(encode(SavedCodes(cem=2, ccm=1)))
    cookie = self.login()
    status, page, _ = self.request("/api/settings/pages/conditional%2Fcem", cookie=cookie)
    self.assertEqual(status, 200)
    index = next(i for i, row in enumerate(page["rows"]) if row["label"] == "Remember manual choice")
    status, preview, _ = self.request("/api/settings/preview", cookie=cookie,
      payload={"view": page["view"], "row": index, "direction": 1})
    self.assertEqual(status, 200)
    status, result, _ = self.request("/api/settings/confirm", cookie=cookie,
      payload={"intent": preview["intent"], "confirmed": True})
    self.assertEqual((status, result), (200, {"saved": True}))
    self.assertEqual(decode(manual.read_bytes()), SavedCodes(cem=0, ccm=1))
    self.assertTrue(decode_preferences(Path(self.params.get_param_path("ConditionalModeConfig")).read_bytes()).cem.persist_manual)
