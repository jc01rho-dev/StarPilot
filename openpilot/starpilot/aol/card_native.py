"""Select Card's existing native AOL observation and restriction handlers."""

from opendbc.car import structs
from opendbc.car.ford.aol import (native_observation as ford_native_observation,
                                  temporary_restriction as ford_temporary_restriction)
from opendbc.car.honda.stock_aol import (native_observation as honda_native_observation,
                                         temporary_restriction as honda_temporary_restriction)
from opendbc.car.hyundai.canfd_angle_aol import native_observation, temporary_restriction
from opendbc.car.mazda.stock_aol import (native_observation as mazda_native_observation,
                                         temporary_restriction as mazda_temporary_restriction)
from opendbc.car.rivian.stock_aol import (native_observation as rivian_native_observation,
                                          temporary_restriction as rivian_temporary_restriction)
from opendbc.car.tesla.preap.aol import (native_observation as preap_native_observation,
                                         temporary_restriction as preap_temporary_restriction)
from opendbc.car.volkswagen.stock_aol import native_observation as volkswagen_native_observation
from openpilot.starpilot.car.nissan.aol import (native_observation as nissan_native_observation,
                                                temporary_restriction as nissan_temporary_restriction)
from openpilot.starpilot.car.volkswagen.aol import temporary_restriction as volkswagen_temporary_restriction
from openpilot.starpilot.car.volvo.aol import (native_observation as volvo_native_observation,
                                               temporary_restriction as volvo_temporary_restriction)

from openpilot.starpilot.car.volkswagen.aol import qualified as qualified_volkswagen_aol
from opendbc.car.rivian.stock_aol import qualified as qualified_rivian_aol
from opendbc.car.mazda.stock_aol import qualified as qualified_mazda_aol
from opendbc.car.hyundai.canfd_angle_aol import qualified as qualified_angle_aol
from openpilot.starpilot.car.nissan.aol import qualified as qualified_nissan_aol
from openpilot.starpilot.car.volvo.aol import qualified as qualified_volvo_aol
from opendbc.car.honda.stock_aol import qualified as qualified_honda_stock_aol
from opendbc.car.tesla.preap.aol import qualified as qualified_tesla_preap
from openpilot.starpilot.car.ford.aol import qualified as qualified_ford_aol
from openpilot.starpilot.aol.vehicle import policy_for
from openpilot.starpilot.aol.runtime import AXIS_MAX_AGE_NS, current_axis
from openpilot.starpilot.aol.transport_pause import cp_identity


def aol_configuration(card):
  cp = card.CP
  cached = getattr(card, '_aol_configuration', None)
  if cached is None or cached[0] is not cp:
    angle = qualified_angle_aol(cp, marked_only=True)
    ford = qualified_ford_aol(cp, marked_only=True)
    honda = qualified_honda_stock_aol(cp, marked_only=True)
    mazda = qualified_mazda_aol(cp, marked_only=True)
    preap = qualified_tesla_preap(cp, marked_only=True)
    volkswagen = qualified_volkswagen_aol(cp, marked_only=True)
    nissan = qualified_nissan_aol(cp, marked_only=True)
    rivian = qualified_rivian_aol(cp, marked_only=True)
    volvo = qualified_volvo_aol(cp, marked_only=True)
    owners = (angle, ford, honda, mazda, preap, volkswagen, rivian)
    handlers = native_handlers(card, volvo_aol=volvo, rivian_aol=rivian, volkswagen_aol=volkswagen,
                               nissan_aol=nissan, preap_aol=preap, mazda_aol=mazda, honda_aol=honda,
                               ford_aol=ford) if any(owners) or nissan or volvo else None
    cached = card._aol_configuration = (cp, (policy_for(cp), owners, handlers))
  return cached[1]


def native_handlers(card, *, volvo_aol: bool, rivian_aol: bool, volkswagen_aol: bool, nissan_aol: bool, preap_aol: bool,
                    mazda_aol: bool, honda_aol: bool, ford_aol: bool):
  # The caller determines permission. Honda's bound handler is only read if Honda wins.
  observe = (volvo_native_observation if volvo_aol else rivian_native_observation if rivian_aol else
             volkswagen_native_observation if volkswagen_aol else nissan_native_observation if nissan_aol else
             preap_native_observation if preap_aol else mazda_native_observation if mazda_aol else card.aol_honda_native_observation if honda_aol else
             ford_native_observation if ford_aol else native_observation)
  restrict = (volvo_temporary_restriction if volvo_aol else rivian_temporary_restriction if rivian_aol else
              volkswagen_temporary_restriction if volkswagen_aol else nissan_temporary_restriction if nissan_aol else
              preap_temporary_restriction if preap_aol else mazda_temporary_restriction if mazda_aol else honda_temporary_restriction if honda_aol else
              ford_temporary_restriction if ford_aol else temporary_restriction)
  return observe, restrict


def cancel_source(self, CS, now_ns: int) -> int:
  """Bind Cancel to this parsed CAN batch and its local monotonic receipt."""
  observation = getattr(self, '_aol_can_observation', None)
  if self.CP.brand == 'volkswagen':
    from opendbc.car import Bus
    from openpilot.starpilot.car.volkswagen.aol import cancel_source as volkswagen_cancel_source
    return volkswagen_cancel_source(self.CP, CS, self.CI.can_parsers[Bus.pt], observation, now_ns)
  if getattr(getattr(self, 'CP', None), 'brand', '') == 'honda' and qualified_honda_stock_aol(self.CP, marked_only=True):
    from opendbc.car import Bus
    parser = self.CI.can_parsers[Bus.pt]
    stamp = int(parser.ts_nanos.get('SCM_BUTTONS', {}).get('CRUISE_BUTTONS', 0))
    if observation is None or observation[0] is not CS:
      return 0
    _, received_ns, can_source_ns, boot_ns = observation
    if (parser.vl.get('SCM_BUTTONS', {}).get('CRUISE_BUTTONS') != 2 or
        not any(e.type == structs.CarState.ButtonEvent.Type.cancel and e.pressed for e in CS.buttonEvents) or
        not 0 < received_ns <= now_ns or now_ns - received_ns > 30_000_000 or
        not 0 < stamp <= can_source_ns <= boot_ns or boot_ns - stamp > 30_000_000 or
        can_source_ns - stamp > 30_000_000):
      return 0
    return received_ns
  from opendbc.car.hyundai.values import Buttons
  state = getattr(getattr(self, 'CI', None), 'CS', None)
  observation = getattr(self, '_aol_can_observation', None)
  if (state is None or observation is None or observation[0] is not CS or
      not getattr(state, 'ev6_aol_source_healthy', False)):
    return 0
  _, received_ns, can_source_ns, boot_ns = observation
  stamp = int(state.ev6_aol_sample_stamp_ns)
  # Parser source and CAN batch use the producer clock; compare only those.
  # The fixed intent-retention deadline uses the local MONOTONIC receipt.
  if (not 0 < received_ns <= now_ns or now_ns - received_ns > 30_000_000 or
      not 0 < stamp <= can_source_ns <= boot_ns or
      boot_ns - stamp > min(int(state.ev6_aol_timeout_ns), 30_000_000) or
      can_source_ns - stamp > min(int(state.ev6_aol_timeout_ns), 30_000_000) or
      not any(e.type == structs.CarState.ButtonEvent.Type.cancel and e.pressed for e in CS.buttonEvents) or
      not any(cruise == Buttons.CANCEL for _, _, cruise in state.ev6_aol_samples)):
    return 0
  return received_ns


def honda_observation(self, native, *, latched, panda_ready, restricted, now_ns, pending_since_ns):
  acknowledged = getattr(self, '_honda_aol_acknowledgment', None)
  key = None
  host_requested = False
  if native is not None and qualified_honda_stock_aol(self.CP, marked_only=True):
    key = (cp_identity(self.CP), str(native.axisSessionId), str(native.pandaSerial),
           tuple((p.hardwareSerial, p.safetyModel, p.safetyParam) for p in native.pandaInventory))
    try:
      axis = current_axis(self.sm, now_ns=now_ns)
      feedback = self.aol_transport_feedback
      # A pre-publication OFF cannot revoke this newer host request.
      # Unmatched denial still uses the existing bounded pending timeout.
      host_requested = bool(feedback is not None and axis is not None and axis.sessionId == native.axisSessionId and
        axis.observedMonoTime == self.sm.logMonoTime['aolAxisState'] and
        axis.validUntilMonoTime == axis.observedMonoTime + AXIS_MAX_AGE_NS and
        axis.faultSessionId == axis.sessionId and str(axis.faultReason) == 'none' and
        self.sm.seen['onroadEvents'] and self.sm.valid['onroadEvents'] and self.sm.alive['onroadEvents'] and
        0 < axis.faultEventMonoTime == self.sm.logMonoTime['onroadEvents'] <= axis.observedMonoTime and
        now_ns - axis.faultEventMonoTime <= 1_500_000_000 and
        not any(event.immediateDisable or event.softDisable for event in self.sm['onroadEvents']) and
        axis.sequence > 0 and axis.nativeAcknowledged and axis.desiredLateral and axis.lateralActive and
        axis.intentProducerSessionId == self.slc_producer_session and
        0 < axis.sourceCarStateMonoTime <= axis.observedMonoTime <= native.observedMonoTime <= now_ns and
        now_ns - axis.sourceCarStateMonoTime <= AXIS_MAX_AGE_NS and
        not feedback.qualified and not feedback.retention_qualified and not feedback.paused and
        not feedback.awaiting and not feedback.retention_pending)
    except (AttributeError, KeyError, TypeError, ValueError):
      host_requested = False
  previously_acknowledged = bool(acknowledged is not None and acknowledged[0] == key and
                                  0 < acknowledged[1] <= native.observedMonoTime) if native is not None else False
  if not latched or not panda_ready or key is None:
    self._honda_aol_acknowledgment = None
  elif native.requestedLateral and native.lateralAllowed:
    self._honda_aol_acknowledgment = (key, int(native.observedMonoTime))
  elif acknowledged is not None and acknowledged[0] != key:
    self._honda_aol_acknowledgment = None
  return honda_native_observation(native, latched=latched, panda_ready=panda_ready, restricted=restricted,
    now_ns=now_ns, pending_since_ns=pending_since_ns,
    previously_acknowledged=previously_acknowledged, host_requested_lateral=host_requested)
