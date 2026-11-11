import logging

logger = logging.getLogger(__name__)

DOMAIN = 'training.Training'
FLOW_CODE = 'TRAINING_APPROVAL'


def _latest_comment(appr, decision):
    from approval.models import ApprovalDecision
    return (ApprovalDecision.objects.filter(step__approval_request=appr, decision=decision, is_deleted=False)
            .order_by('-decided_at').values_list('comment', flat=True).first()) or ''


def _apply(request_id, decision, user):
    from approval.models import ApprovalRequest
    from training.models import Training, TrainingStatus

    appr = ApprovalRequest.objects.filter(id=request_id).select_related('flow').first()
    if not appr or appr.flow.domain != DOMAIN:
        return
    training = Training.objects.filter(id=appr.object_id, is_deleted=False).first()
    if not training or training.status != TrainingStatus.SUBMITTED:
        return  # already moved on (e.g. decided on the training page before this request)

    json_ext = dict(training.json_ext or {})
    if decision == 'APPROVED':
        training.status = TrainingStatus.APPROVED
        json_ext.pop('reject_reason', None)
    elif decision in ('REJECTED', 'RETURNED'):
        training.status = TrainingStatus.REJECTED
        json_ext['reject_reason'] = _latest_comment(appr, decision)
    elif decision == 'CANCELLED':
        training.status = TrainingStatus.DRAFT
    else:
        return
    training.json_ext = json_ext
    username = getattr(user, 'username', None)
    if username:
        training.save(username=username)
    else:
        Training.objects.filter(id=training.id).update(status=training.status, json_ext=json_ext)


def _payload(kwargs):
    result = kwargs.get('result') or {}
    return (result.get('data') or {}) if isinstance(result, dict) and result.get('success') else {}


def on_finalized(**kwargs):
    try:
        data = _payload(kwargs)
        if data.get('domain') == DOMAIN:
            _apply(data.get('id'), str(data.get('decision') or '').upper(), getattr(kwargs.get('cls_'), 'user', None))
    except Exception:
        logger.error("training approval adapter failed", exc_info=True)


def on_returned(**kwargs):
    try:
        data = _payload(kwargs)
        if str(data.get('status') or '').upper() == 'RETURNED':
            _apply(data.get('id'), 'RETURNED', getattr(kwargs.get('cls_'), 'user', None))
    except Exception:
        logger.error("training approval adapter (returned) failed", exc_info=True)
