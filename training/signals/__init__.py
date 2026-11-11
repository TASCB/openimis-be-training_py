import logging

logger = logging.getLogger(__name__)


def bind_service_signals():
    try:
        from core.service_signals import ServiceSignalBindType
        from core.signals import bind_service_signal
        from training import approval_adapter
        bind_service_signal('approval_service.finalized', approval_adapter.on_finalized,
                            bind_type=ServiceSignalBindType.AFTER)
        bind_service_signal('approval_service.return_for_correction', approval_adapter.on_returned,
                            bind_type=ServiceSignalBindType.AFTER)
    except Exception as exc:
        logger.warning("training: approval-engine binding skipped (%s)", exc)
