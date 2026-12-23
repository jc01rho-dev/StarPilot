from openpilot.starpilot.ui.feature_settings_state import FeaturePage
from openpilot.starpilot.ui.tests.test_conditional_feature import ConditionalFeatureFixture
from openpilot.starpilot.ui.wheel_feature import PREFIX as BUTTON_PREFIX


class PreservedConditionalFixture(ConditionalFeatureFixture):
  def setUp(self):
    super().setUp()
    self.owner.authority = lambda group: self.parked and group in ("conditional", "preferences", "parked_preferences")

  def rows(self, page=FeaturePage.CONDITIONAL):
    return self.owner.snapshot(page, parked=self.parked, system_long=False,
                               lateral_context=False, metric=False).rows

  def row(self, key, page=FeaturePage.CONDITIONAL):
    return next(row for row in self.rows(FeaturePage.WHEEL if key.startswith(BUTTON_PREFIX) else page) if row.key == key)
