"""Service layer for the Training module.

Per-entity CRUD services extend ``core.services.BaseService`` (uniform
``{success, data, error}`` contract, service signals).  ``ConflictService`` and
``TrainingSummaryService`` are standalone read services.  Status transitions live in
``TrainingService.transition`` — the single chokepoint that a Phase-2 maker-checker
flow can later wrap (see docs/06-workflow-status.md).
"""
import logging
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import User
from core.services import BaseService
from core.services.utils import (
    output_exception, output_result_success, model_representation, check_authentication,
)
from core.signals import register_service_signal
from location.models import Location, LocationManager

from training.apps import TrainingConfig
from training.models import (
    Training, TrainingCategory, TrainerProfile,
    TrainingAssignment, TrainingParticipant, TrainingMaterial, TrainingEvidence,
    TrainingSession, TrainingStatus, TERMINAL_STATUSES, AssignmentStatus,
    ActivityCodeSequence, ParticipantCategory, JobTitle, TrainingLevel,
    AttendanceStatus, QuestionSetType, TrainerType,
    TrainingTopic, QuestionSet, Question, QuestionResponse, QuestionAnswer,
)
from training.validations import (
    TrainingValidation, TrainingCategoryValidation, TrainerProfileValidation,
    TrainingAssignmentValidation, TrainingParticipantValidation,
    TrainingMaterialValidation, TrainingEvidenceValidation, TrainingSessionValidation,
    ParticipantCategoryValidation, JobTitleValidation, TrainingLevelValidation,
    TrainingTopicValidation, QuestionSetValidation, QuestionValidation,
    answer_needs_action, clean_answer,
)

logger = logging.getLogger(__name__)
TRAINING_CODE_PREFIX = 'TRN'

TRAINER_CODE_SEQUENCE = 'TRAINER'


# ---------------------------------------------------------------------------
# CRUD services
# ---------------------------------------------------------------------------
class _FalsyDefaultFixMixin:
    """Work around core's pre_save validator dropping falsy values.

    ``core.validation.base.validator`` runs on every HistoryModel save and resets any
    field that declares a model default back to that default when the incoming value is
    FALSY — it tests ``not attr`` rather than ``attr is None``. So ``is_active=False``
    never survives a save on any model whose field is ``BooleanField(default=True)``:
    deactivating a category, a programme area or a trainer silently did nothing.

    Core is an installed dependency, so the fix is applied here: let the normal save run
    (it writes the history row and bumps the version), then re-apply the falsy flags with
    a queryset update, which does not fire pre_save. The historical row therefore records
    the pre-reset value; the live row is correct, which is what reads and reports use.
    """

    FALSY_DEFAULT_FIELDS = ('is_active',)

    def _reapply_falsy_defaults(self, obj_data, result):
        overrides = {name: False for name in self.FALSY_DEFAULT_FIELDS
                     if obj_data.get(name) is False}
        if not overrides or not result.get('success') or not obj_data.get('id'):
            return result
        self.OBJECT_TYPE.objects.filter(id=obj_data['id']).update(**overrides)
        if isinstance(result.get('data'), dict):
            result['data'].update(overrides)
        return result


class TrainingCategoryService(_FalsyDefaultFixMixin, BaseService):
    OBJECT_TYPE = TrainingCategory

    def __init__(self, user, validation_class=TrainingCategoryValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_category_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_category_service.update')
    def update(self, obj_data):
        return self._reapply_falsy_defaults(obj_data, super().update(obj_data))

    @register_service_signal('training_category_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class ParticipantCategoryService(_FalsyDefaultFixMixin, BaseService):
    OBJECT_TYPE = ParticipantCategory

    def __init__(self, user, validation_class=ParticipantCategoryValidation):
        super().__init__(user, validation_class)

    @register_service_signal('participant_category_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('participant_category_service.update')
    def update(self, obj_data):
        return self._reapply_falsy_defaults(obj_data, super().update(obj_data))

    @register_service_signal('participant_category_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class TrainingLevelService(_FalsyDefaultFixMixin, BaseService):
    OBJECT_TYPE = TrainingLevel

    def __init__(self, user, validation_class=TrainingLevelValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_level_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_level_service.update')
    def update(self, obj_data):
        return self._reapply_falsy_defaults(obj_data, super().update(obj_data))

    @register_service_signal('training_level_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class _FalsyFlagsMixin:
    """Keep a flag saved as False; core's pre_save resets it to its default on create and update."""
    FALSE_FLAGS = ('is_active',)

    def save_instance(self, obj_):
        off = {name: False for name in self.FALSE_FLAGS if getattr(obj_, name) is False}
        result = super().save_instance(obj_)
        if off:
            self.OBJECT_TYPE.objects.filter(id=obj_.id).update(**off)
            result['data'].update(off)
        return result


class TrainingTopicService(_FalsyFlagsMixin, BaseService):
    OBJECT_TYPE = TrainingTopic

    def __init__(self, user, validation_class=TrainingTopicValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_topic_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_topic_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('training_topic_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class QuestionSetService(_FalsyFlagsMixin, BaseService):
    OBJECT_TYPE = QuestionSet

    def __init__(self, user, validation_class=QuestionSetValidation):
        super().__init__(user, validation_class)

    @register_service_signal('question_set_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('question_set_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('question_set_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class QuestionService(_FalsyFlagsMixin, BaseService):
    OBJECT_TYPE = Question
    FALSE_FLAGS = ('is_required',)

    def __init__(self, user, validation_class=QuestionValidation):
        super().__init__(user, validation_class)

    @register_service_signal('question_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('question_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('question_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class JobTitleService(_FalsyDefaultFixMixin, BaseService):
    OBJECT_TYPE = JobTitle

    def __init__(self, user, validation_class=JobTitleValidation):
        super().__init__(user, validation_class)

    @register_service_signal('job_title_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('job_title_service.update')
    def update(self, obj_data):
        return self._reapply_falsy_defaults(obj_data, super().update(obj_data))

    @register_service_signal('job_title_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class TrainerProfileService(_FalsyDefaultFixMixin, BaseService):
    OBJECT_TYPE = TrainerProfile

    def __init__(self, user, validation_class=TrainerProfileValidation):
        super().__init__(user, validation_class)

    @register_service_signal('trainer_profile_service.create')
    @transaction.atomic
    def create(self, obj_data):
        self._assign_code(obj_data)
        return super().create(obj_data)

    @register_service_signal('trainer_profile_service.update')
    def update(self, obj_data):
        return self._reapply_falsy_defaults(obj_data, super().update(obj_data))

    @register_service_signal('trainer_profile_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)

    @staticmethod
    def _assign_code(obj_data):
        sequence = ActivityCodeSequence.objects.select_for_update().get(prefix=TRAINER_CODE_SEQUENCE)
        sequence.last_number += 1
        sequence.save()
        obj_data['code'] = f'{sequence.last_number:04}'


class TrainingAssignmentService(BaseService):
    OBJECT_TYPE = TrainingAssignment

    def __init__(self, user, validation_class=TrainingAssignmentValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_assignment_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_assignment_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('training_assignment_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class TrainingParticipantService(BaseService):
    OBJECT_TYPE = TrainingParticipant

    def __init__(self, user, validation_class=TrainingParticipantValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_participant_service.create')
    def create(self, obj_data):
        return super().create(_normalized_phone_data(_with_user_contacts(obj_data)))

    @register_service_signal('training_participant_service.update')
    def update(self, obj_data):
        return super().update(_normalized_phone_data(obj_data))

    @register_service_signal('training_participant_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class TrainingSessionService(BaseService):
    OBJECT_TYPE = TrainingSession

    def __init__(self, user, validation_class=TrainingSessionValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_session_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_session_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('training_session_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


def _local_now():
    # Session times are wall-clock; the server clock is UTC (USE_TZ=False). See docs/QR_SESSION_ATTENDANCE.md §4.1.
    try:
        return datetime.now(ZoneInfo(TrainingConfig.checkin_timezone)).replace(tzinfo=None)
    except Exception:
        return timezone.now()


def _auto_open_today(session):
    if not TrainingConfig.checkin_auto_open_on_session_date or not session.session_date:
        return False
    if session.registration_opens_at or session.registration_closes_at:
        return False  # explicit window = the officer drives this session by hand
    starts = datetime.combine(session.session_date, session.start_time or time.min) \
        - timedelta(minutes=TrainingConfig.checkin_open_minutes_before)
    ends = datetime.combine(session.session_date, session.end_time or time.max) \
        + timedelta(minutes=TrainingConfig.checkin_open_minutes_after)
    return starts <= _local_now() <= ends


def normalize_phone(raw):
    """Tanzanian mobile number as 0XXXXXXXXX, or None when it is not one."""
    digits = re.sub(r'\D', '', raw or '')
    if digits.startswith('255') and len(digits) == 12:
        digits = '0' + digits[3:]
    elif len(digits) == 9:
        digits = '0' + digits
    return digits if re.fullmatch(r'0[67]\d{8}', digits) else None


def _normalized_phone_data(obj_data):
    phone = normalize_phone(obj_data.get('phone')) if obj_data.get('phone') else None
    return {**obj_data, 'phone': phone} if phone else obj_data


def _with_user_contacts(obj_data):
    if not obj_data.get('internal_user_id'):
        return obj_data
    user = User.objects.filter(id=obj_data['internal_user_id']).select_related('i_user').first()
    account = user.i_user if user else None
    return {
        **obj_data,
        'phone': obj_data.get('phone') or getattr(account, 'phone', None),
        'email': obj_data.get('email') or getattr(account, 'email', None),
    }


def search_staff(search, limit=20):
    search = (search or '').strip()
    if len(search) < 2:
        return []
    staff = User.objects.filter(i_user__isnull=False, i_user__validity_to__isnull=True)
    for word in search.split():
        staff = staff.filter(Q(username__icontains=word) | Q(i_user__other_names__icontains=word)
                             | Q(i_user__last_name__icontains=word))
    return staff.select_related('i_user').order_by('i_user__other_names', 'i_user__last_name')[:limit]


def checkin_open(session):
    """Whether public QR self check-in accepts submissions — docs/QR_SESSION_ATTENDANCE.md §4.1."""
    now = timezone.now()
    if session.registration_opens_at and now < session.registration_opens_at:
        return False
    if session.registration_closes_at and now > session.registration_closes_at:
        return False
    return bool(session.registration_open) or _auto_open_today(session)


class _FileService(BaseService):
    def save_instance(self, obj_):
        obj_.save(user=self.user, username=self.user.username)
        dict_repr = model_representation(obj_)
        dict_repr['file'] = obj_.file.name if obj_.file else None
        return output_result_success(dict_representation=dict_repr)


class TrainingMaterialService(_FileService):
    OBJECT_TYPE = TrainingMaterial

    def __init__(self, user, validation_class=TrainingMaterialValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_material_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_material_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('training_material_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


class TrainingEvidenceService(_FileService):
    OBJECT_TYPE = TrainingEvidence

    def __init__(self, user, validation_class=TrainingEvidenceValidation):
        super().__init__(user, validation_class)

    @register_service_signal('training_evidence_service.create')
    def create(self, obj_data):
        return super().create(obj_data)

    @register_service_signal('training_evidence_service.update')
    def update(self, obj_data):
        return super().update(obj_data)

    @register_service_signal('training_evidence_service.delete')
    def delete(self, obj_data):
        return super().delete(obj_data)


# ---------------------------------------------------------------------------
# Training CRUD + status workflow
# ---------------------------------------------------------------------------
# Allowed status transitions: action -> (from-states, to-state)
STATUS_TRANSITIONS = {
    'submit': ((TrainingStatus.DRAFT, TrainingStatus.REJECTED), TrainingStatus.SUBMITTED),
    'approve': ((TrainingStatus.SUBMITTED,), TrainingStatus.APPROVED),
    'reject': ((TrainingStatus.SUBMITTED,), TrainingStatus.REJECTED),
    'revise': ((TrainingStatus.REJECTED,), TrainingStatus.DRAFT),
    'schedule': ((TrainingStatus.APPROVED,), TrainingStatus.SCHEDULED),
    'start': ((TrainingStatus.SCHEDULED,), TrainingStatus.ONGOING),
    'complete': ((TrainingStatus.ONGOING,), TrainingStatus.COMPLETED),
    'cancel': ((TrainingStatus.DRAFT, TrainingStatus.APPROVED,
                TrainingStatus.SCHEDULED, TrainingStatus.ONGOING), TrainingStatus.CANCELLED),
    'close': ((TrainingStatus.COMPLETED,), TrainingStatus.CLOSED),
}

# Rescheduling moves the date window without changing status — not a STATUS_TRANSITIONS entry.
RESCHEDULE_FROM_STATUSES = (TrainingStatus.SCHEDULED,)

EDITABLE_STATUSES = (TrainingStatus.DRAFT, TrainingStatus.REJECTED)


def _drop_system_fields(obj_data):
    for key in ('status', 'code', 'paa_reference'):
        obj_data.pop(key, None)


def _paa_scope(location):
    # Owned by api_etl so a training and an ETL import cannot disagree; absent = mainland behaviour.
    try:
        from api_etl.paa_aliases import get_paa_scope
    except ImportError:
        return None
    return get_paa_scope(name=location.name, code=location.code)


def resolve_paa_reference(location):
    """The PAA a location belongs to — docs/PAA_LOCATION.md."""
    district = None
    node = location
    while node is not None:
        scope = _paa_scope(node)
        if scope:
            return scope
        if district is None and node.type == 'D':
            district = node
        node = node.parent
    return district.name if district else None


def scope_to_user_districts(queryset, user, prefix='location'):
    if user is None or getattr(user, 'is_anonymous', True):
        return queryset.none()
    if getattr(user, 'is_imis_admin', False):
        return queryset
    interactive = getattr(user, '_u', user)  # core.User wraps the InteractiveUser that holds districts
    return queryset.filter(LocationManager().build_user_location_filter_query(interactive, prefix=prefix))


def visible_trainings(user):
    return scope_to_user_districts(Training.objects.filter(is_deleted=False), user)


APPROVAL_FLOW_CODE = 'TRAINING_APPROVAL'


def _pending_approval(training):
    try:
        from approval.models import ApprovalRequest, RequestStatus
    except ImportError:
        return None
    from django.contrib.contenttypes.models import ContentType
    request = (ApprovalRequest.objects
               .filter(content_type=ContentType.objects.get_for_model(Training), object_id=str(training.pk),
                       status=RequestStatus.PENDING, is_deleted=False)
               .order_by('-requested_at').first())
    if not request:
        return None
    step = request.steps.filter(order=request.current_step_order, is_deleted=False).first()
    return (request, step) if step else None


def _prepared_by(training, user):
    if training.user_created_id and training.user_created_id == getattr(user, 'id', None):
        return True
    pending = _pending_approval(training)
    return bool(pending and pending[0].requested_by_id == getattr(user, 'id', None))


def _approval_summary(training, user):
    def day(value):
        return value.strftime('%d %b %Y') if value else ''

    details = [
        ('Code', training.code),
        ('Training Area', training.category.name if training.category_id else ''),
        ('Training level', f'{training.level.code} — {training.level.name}' if training.level_id else ''),
        ('Dates', f'{day(training.start_datetime)} to {day(training.end_datetime)}'),
        ('Venue', training.venue or ''),
        ('PAA', training.paa_reference or ''),
        ('Expected participants', str(training.expected_participants or '')),
        ('Submitted by', getattr(user, 'username', '')),
    ]
    return {
        'title': training.title,
        'reference_code': training.code,
        'details': [{'label': label, 'value': value} for label, value in details if value],
    }


class TrainingService(BaseService):
    OBJECT_TYPE = Training

    def __init__(self, user, validation_class=TrainingValidation):
        super().__init__(user, validation_class)
        self._topic_ids = None

    def _base_payload_adjust(self, obj_data):
        obj_data = dict(obj_data)
        topic_ids = obj_data.pop('topic_ids', None)
        self._topic_ids = None if topic_ids is None else {str(topic_id) for topic_id in topic_ids}
        return obj_data

    def save_instance(self, obj_):
        topics = self._chosen_topics()
        if topics is not None and obj_.id and set(obj_.topics.all()) != set(topics):
            obj_.date_updated = timezone.now()  # core refuses to save when only the topics changed
        obj_.save(user=self.user, username=self.user.username)
        if topics is not None:
            obj_.topics.set(topics)
        data = model_representation(obj_)
        data['topics'] = [str(topic.id) for topic in data['topics']]
        return output_result_success(dict_representation=data)

    def _chosen_topics(self):
        if self._topic_ids is None:
            return None
        topics = list(TrainingTopic.objects.filter(id__in=self._topic_ids, is_deleted=False))
        if len(topics) != len(self._topic_ids):
            raise ValidationError(_("One of the chosen topics no longer exists."))
        return topics

    @register_service_signal('training_service.create')
    @transaction.atomic
    def create(self, obj_data):
        _drop_system_fields(obj_data)
        obj_data['status'] = TrainingStatus.DRAFT
        self._assign_code(obj_data)
        self._assign_paa_reference(obj_data)
        return super().create(obj_data)

    @register_service_signal('training_service.update')
    def update(self, obj_data):
        _drop_system_fields(obj_data)
        training = visible_trainings(self.user).filter(id=obj_data.get('id')).first()
        if not training:
            return {"success": False, "message": _("training.validation.not_found"), "detail": str(obj_data.get('id'))}
        if training.status not in EDITABLE_STATUSES:
            return {"success": False,
                    "message": _("This training can be edited only while it is Draft or Rejected. "
                                 "Use Reschedule to change its dates."),
                    "detail": training.status}
        self._assign_paa_reference(obj_data)
        return super().update(obj_data)

    @staticmethod
    def _assign_paa_reference(obj_data):
        """PAA is derived from the chosen location, never typed."""
        if 'location_id' not in obj_data:
            return  # partial update leaving the location alone
        location = Location.objects.filter(id=obj_data.get('location_id')).first()
        obj_data['paa_reference'] = resolve_paa_reference(location)

    @staticmethod
    def _assign_code(obj_data):
        sequence = ActivityCodeSequence.objects.select_for_update().get(prefix=TRAINING_CODE_PREFIX)
        sequence.last_number += 1
        sequence.save()
        obj_data['code'] = f'{TRAINING_CODE_PREFIX}{sequence.last_number:06}'  # e.g. TRN000001 (max 999,999)

    @register_service_signal('training_service.delete')
    def delete(self, obj_data):
        training = visible_trainings(self.user).filter(id=obj_data.get('id')).first()
        if not training:
            return {"success": False, "message": _("training.validation.not_found"), "detail": str(obj_data.get('id'))}
        if training.status not in EDITABLE_STATUSES:
            return {"success": False,
                    "message": _("Only a Draft or Rejected training can be deleted. Cancel it instead."),
                    "detail": training.status}
        return super().delete(obj_data)

    @register_service_signal('training_service.transition')
    def transition(self, training_id, action, **ctx):
        """Guarded status transition. Returns the BaseService ``{success,...}`` shape."""
        try:
            if action not in STATUS_TRANSITIONS:
                return {"success": False, "message": _("training.validation.unknown_action"),
                        "detail": action}
            training = visible_trainings(self.user).filter(id=training_id).first()
            if not training:
                return {"success": False, "message": _("training.validation.not_found"),
                        "detail": str(training_id)}
            from_states, to_state = STATUS_TRANSITIONS[action]
            if training.status not in from_states:
                return {"success": False,
                        "message": _("training.validation.invalid_status_transition"),
                        "detail": f"{training.status} -> {to_state} ({action})"}
            # Re-check hard conflicts when (re)scheduling.
            if action == 'schedule':
                conflicts = ConflictService(self.user).check_for_training(training)
                hard = [c for c in conflicts if c['hard']]
                if hard:
                    return {"success": False,
                            "message": _("training.validation.hard_conflict"),
                            "detail": " | ".join(c['message'] for c in hard)}
            reason = (ctx.get('reason') or '').strip()
            if action == 'reject' and not reason:
                return {"success": False,
                        "message": _("Give the reason for rejecting, so the officer knows what to fix.")}
            if action == 'approve' and _prepared_by(training, self.user):
                return {"success": False,
                        "message": _("You created or submitted this training, so another person must approve it.")}
            if action in ('approve', 'reject'):
                pending = _pending_approval(training)
                if pending:
                    return self._decide_in_engine(training, *pending, action, reason)
            json_ext = dict(training.json_ext or {})
            if action == 'reject':
                json_ext['reject_reason'] = reason
            elif action in ('approve', 'submit'):
                json_ext.pop('reject_reason', None)
            training.json_ext = json_ext
            training.status = to_state
            training.save(username=self.user.username)
            if action == 'submit':
                self._request_approval(training)
            return {"success": True, "message": _("training.transition.success"),
                    "data": model_representation(training)}
        except Exception as exc:
            return output_exception(model_name=self.OBJECT_TYPE.__name__, method="transition", exception=exc)

    def _request_approval(self, training):
        try:
            from approval.services import ApprovalService
        except ImportError:
            return
        if _pending_approval(training):
            return
        res = ApprovalService(self.user).request_approval(
            training, APPROVAL_FLOW_CODE, summary=_approval_summary(training, self.user))
        if not (res or {}).get('success'):
            logger.warning("training %s: approval request not raised (%s)", training.code, (res or {}).get('detail'))

    def _decide_in_engine(self, training, request, step, action, reason):
        from approval.services import ApprovalService
        engine = ApprovalService(self.user)
        decide = engine.approve if action == 'approve' else engine.reject
        res = decide(str(request.id), str(step.id), comment=reason or None) or {}
        if not res.get('success'):
            return {"success": False, "message": res.get('message'), "detail": res.get('detail')}
        training.refresh_from_db()  # the approval adapter has applied the decision
        return {"success": True, "message": _("training.transition.success"),
                "data": model_representation(training)}

    @register_service_signal('training_service.reschedule')
    @transaction.atomic
    def reschedule(self, training_id, start, end, reason=None):
        """Move a scheduled training to a new window, keeping its status."""
        try:
            training = visible_trainings(self.user).filter(id=training_id).first()
            if not training:
                return {"success": False, "message": _("training.validation.not_found"),
                        "detail": str(training_id)}
            if training.status not in RESCHEDULE_FROM_STATUSES:
                return {"success": False,
                        "message": _("training.validation.invalid_reschedule_status"),
                        "detail": training.status}
            if not start or not end or start >= end:
                return {"success": False, "message": _("training.validation.invalid_window"),
                        "detail": f"{start} -> {end}"}

            was_start, was_end = training.start_datetime, training.end_datetime
            training.start_datetime = start
            training.end_datetime = end

            hard = [c for c in ConflictService(self.user).check_for_training(training) if c['hard']]
            if hard:
                return {"success": False, "message": _("training.validation.hard_conflict"),
                        "detail": " | ".join(c['message'] for c in hard)}

            shifted, outside = self._shift_sessions(training, was_start)

            log = list((training.json_ext or {}).get('reschedule_log') or [])
            log.append({
                'from_start': was_start.isoformat() if was_start else None,
                'from_end': was_end.isoformat() if was_end else None,
                'to_start': start.isoformat(),
                'to_end': end.isoformat(),
                'reason': reason or '',
                'by': self.user.username,
                'at': timezone.now().isoformat(),
                'sessions_shifted': shifted,
                'sessions_outside_window': outside,
            })
            training.json_ext = {**(training.json_ext or {}), 'reschedule_log': log}
            training.save(username=self.user.username)
            return {"success": True, "message": _("training.reschedule.success"),
                    "data": model_representation(training)}
        except Exception as exc:
            return output_exception(model_name=self.OBJECT_TYPE.__name__, method="reschedule", exception=exc)

    def _shift_sessions(self, training, was_start):
        """Move dated sessions by the whole-day delta; sessions left outside the
        new window are counted, not blocked. Returns ``(shifted, outside)``."""
        days = (training.start_datetime.date() - was_start.date()).days if was_start else 0
        delta = timedelta(days=days)
        window = (training.start_datetime.date(), training.end_datetime.date())
        shifted = outside = 0
        for session in TrainingSession.objects.filter(training=training, is_deleted=False):
            if not session.session_date:
                continue
            if days:
                session.session_date += delta
                if session.registration_opens_at:
                    session.registration_opens_at += delta
                if session.registration_closes_at:
                    session.registration_closes_at += delta
                session.save(username=self.user.username)
                shifted += 1
            if not window[0] <= session.session_date <= window[1]:
                outside += 1
        return shifted, outside


# ---------------------------------------------------------------------------
# Conflict detection
# ---------------------------------------------------------------------------
ACTIVE_ASSIGNMENT_STATUSES = (AssignmentStatus.ASSIGNED, AssignmentStatus.CONFIRMED)


class ConflictService:
    def __init__(self, user):
        self.user = user

    @check_authentication
    def check(self, *, start, end, training_id=None, venue=None, location_id=None,
              trainer_ids=None, staff_user_ids=None, topic_ids=None):
        """Return a list of conflict dicts. Hard conflicts block saving."""
        if not TrainingConfig.conflict_check_enabled or not start or not end:
            return []
        hard_types = set(TrainingConfig.conflict_hard_types or [])
        conflicts = []

        overlap = (Training.objects
                   .filter(is_deleted=False, start_datetime__lt=end, end_datetime__gt=start)
                   .exclude(status__in=TERMINAL_STATUSES))
        if training_id:
            overlap = overlap.exclude(id=training_id)

        # VENUE (hard)
        if venue:
            for t in overlap.filter(venue__iexact=venue.strip()):
                conflicts.append(self._mk('VENUE', 'VENUE' in hard_types, t,
                                          subject_label=venue,
                                          subject=_("Venue %(v)s") % {'v': venue}))
        # TRAINER (hard)
        if trainer_ids:
            qs = (TrainingAssignment.objects
                  .filter(is_deleted=False, trainer_id__in=trainer_ids,
                          status__in=ACTIVE_ASSIGNMENT_STATUSES, training__in=overlap)
                  .select_related('trainer', 'training'))
            for a in qs:
                conflicts.append(self._mk('TRAINER', 'TRAINER' in hard_types, a.training,
                                          subject_id=str(a.trainer_id),
                                          subject_label=a.trainer.full_name if a.trainer else None,
                                          subject=_("Trainer %(n)s") % {
                                              'n': a.trainer.full_name if a.trainer else a.trainer_id}))
        # STAFF (hard)
        if staff_user_ids:
            qs = (TrainingAssignment.objects
                  .filter(is_deleted=False, staff_user_id__in=staff_user_ids,
                          status__in=ACTIVE_ASSIGNMENT_STATUSES, training__in=overlap)
                  .select_related('staff_user', 'training'))
            for a in qs:
                label = getattr(a.staff_user, 'username', None)
                conflicts.append(self._mk('STAFF', 'STAFF' in hard_types, a.training,
                                          subject_id=str(a.staff_user_id), subject_label=label,
                                          subject=_("Staff member %(n)s") % {'n': label or a.staff_user_id}))
        # LOCATION / PAA (soft by default)
        if location_id:
            for t in overlap.filter(location_id=location_id):
                conflicts.append(self._mk('LOCATION', 'LOCATION' in hard_types, t,
                                          subject_id=str(location_id),
                                          subject=_("Location")))
        if topic_ids:
            conflicts += self._untrained(topic_ids, trainer_ids, staff_user_ids, 'TOPIC' in hard_types)
        return conflicts

    @staticmethod
    def _untrained(topic_ids, trainer_ids, staff_user_ids, hard):
        topics = {topic.id: topic.name for topic in TrainingTopic.objects.filter(id__in=topic_ids).order_by('sequence')}
        people, unlinked = {}, []
        for user in User.objects.filter(id__in=staff_user_ids or []).select_related('i_user'):
            people[user.id] = _staff_name(user)
        for trainer in TrainerProfile.objects.filter(id__in=trainer_ids or []):
            if trainer.staff_user_id:
                people[trainer.staff_user_id] = trainer.full_name
            elif trainer.trainer_type == TrainerType.INTERNAL:
                unlinked.append(trainer)

        trained = set(TrainingParticipant.objects.filter(
            internal_user_id__in=people, is_deleted=False, attendance_status=AttendanceStatus.ATTENDED,
            training__is_deleted=False, training__status__in=(TrainingStatus.COMPLETED, TrainingStatus.CLOSED),
            training__topics__in=topics,
        ).values_list('internal_user_id', 'training__topics'))

        def warning(subject_id, label, message):
            return {'type': 'TOPIC', 'hard': hard, 'message': message,
                    'subject_id': str(subject_id), 'subject_label': label}

        warnings = []
        for user_id, name in people.items():
            missing = [topic for topic_id, topic in topics.items() if (user_id, topic_id) not in trained]
            if missing:
                warnings.append(warning(user_id, name, _("%(name)s has no completed training on: %(topics)s.") % {
                    'name': name, 'topics': ', '.join(missing)}))
        for trainer in unlinked:
            warnings.append(warning(trainer.id, trainer.full_name, _(
                "%(name)s's trainer profile has no MIS user, so training on the topic cannot be checked.") % {
                    'name': trainer.full_name}))
        return warnings

    def check_for_training(self, training):
        """Convenience: conflict-check an existing (saved) Training using its assignments."""
        active = (TrainingAssignment.objects
                  .filter(training=training, is_deleted=False, status__in=ACTIVE_ASSIGNMENT_STATUSES))
        trainer_ids = [a.trainer_id for a in active if a.trainer_id]
        staff_ids = [a.staff_user_id for a in active if a.staff_user_id]
        return self.check(start=training.start_datetime, end=training.end_datetime,
                          training_id=training.id, venue=training.venue,
                          location_id=training.location_id,
                          trainer_ids=trainer_ids or None, staff_user_ids=staff_ids or None,
                          topic_ids=list(training.topics.values_list('id', flat=True)))

    @staticmethod
    def _mk(ctype, hard, training, subject=None, subject_id=None, subject_label=None):
        when = ConflictService._fmt_window(training)
        message = _("Conflict detected: %(subject)s is already assigned to Training "
                    "%(code)s %(when)s.") % {
                        'subject': subject or ctype, 'code': training.code, 'when': when}
        return {
            'type': ctype, 'hard': bool(hard), 'message': message,
            'conflicting_training_id': str(training.id),
            'conflicting_training_code': training.code,
            'subject_id': subject_id, 'subject_label': subject_label,
        }

    @staticmethod
    def _fmt_window(training):
        # localtime() raises on naive datetimes, and USE_TZ=False makes every one of these naive.
        def local(value):
            return timezone.localtime(value) if timezone.is_aware(value) else value

        try:
            s = local(training.start_datetime)
            e = local(training.end_datetime)
            if s.date() == e.date():
                return _("from %(s)s to %(e)s on %(d)s") % {
                    's': s.strftime('%H:%M'), 'e': e.strftime('%H:%M'), 'd': s.strftime('%Y-%m-%d')}
            return _("from %(s)s to %(e)s") % {
                's': s.strftime('%Y-%m-%d %H:%M'), 'e': e.strftime('%Y-%m-%d %H:%M')}
        except Exception:
            return ""


def _staff_name(user):
    account = user.i_user
    return ' '.join(filter(None, [account.other_names, account.last_name])) if account else user.username


# ---------------------------------------------------------------------------
# Answers to question sets
# ---------------------------------------------------------------------------
ANSWERS_OPEN = {
    QuestionSetType.BASELINE: (TrainingStatus.SCHEDULED, TrainingStatus.ONGOING),
    QuestionSetType.EVALUATION: (TrainingStatus.ONGOING, TrainingStatus.COMPLETED),
    QuestionSetType.TRAINER_FEEDBACK: (TrainingStatus.ONGOING, TrainingStatus.COMPLETED),
    QuestionSetType.SAFEGUARDS: (TrainingStatus.SCHEDULED, TrainingStatus.ONGOING, TrainingStatus.COMPLETED),
}


def checked_answers(question_set, answers):
    """[(question, value, needs_action)] for one answer sheet; raises on a missing or impossible answer."""
    questions = {str(q.id): q for q in question_set.questions.filter(is_deleted=False).order_by('sequence')}
    if not questions:
        raise ValidationError(_("This question set has no questions yet."))
    given = {str(answer['question_id']): answer.get('value') for answer in answers or []}
    if set(given) - set(questions):
        raise ValidationError(_("An answer belongs to a question that is not in this set."))
    rows = []
    for question_id, question in questions.items():
        try:
            value = clean_answer(question.answer_type, question.choices, given.get(question_id))
        except ValidationError as exc:
            raise ValidationError(f'{question.text}: {exc.messages[0]}')
        if value:
            rows.append((question, value, answer_needs_action(question, value)))
        elif question.is_required:
            raise ValidationError(_("Answer this question: %(text)s") % {'text': question.text})
    if not rows:
        raise ValidationError(_("Answer at least one question."))
    return rows


class QuestionResponseService(BaseService):
    OBJECT_TYPE = QuestionResponse

    @register_service_signal('question_response_service.create')
    @check_authentication
    def create(self, obj_data):
        try:
            with transaction.atomic():
                return self._record(**obj_data)
        except Exception as exc:
            return output_exception(model_name='QuestionResponse', method='create', exception=exc)

    def _record(self, training_id, question_set_id, answers, participant_id=None, respondent_name=None):
        training = self._training(training_id)
        question_set = (QuestionSet.objects.select_for_update()
                        .filter(id=question_set_id, is_deleted=False, is_active=True).first())
        if not question_set:
            raise ValidationError(_("This question set is not available."))
        if training.status not in ANSWERS_OPEN[question_set.set_type]:
            raise ValidationError(_("These questions cannot be answered while the training is %(status)s.") % {
                'status': TrainingStatus(training.status).label})
        if participant_id:
            self._check_participant(training, question_set, participant_id)

        response = QuestionResponse(
            training=training, question_set=question_set, participant_id=participant_id,
            respondent_name=(respondent_name or '').strip()[:255] or None)
        rows = checked_answers(question_set, answers)
        response.needs_action = any(needs_action for _question, _value, needs_action in rows)
        result = self.save_instance(response)
        QuestionAnswer.objects.bulk_create([
            QuestionAnswer(response=response, question=question, value=value, needs_action=needs_action)
            for question, value, needs_action in rows])
        return result

    def _training(self, training_id):
        training = visible_trainings(self.user).filter(id=training_id).first()
        if not training:
            raise ValidationError(_("training.validation.not_found"))
        return Training.objects.select_for_update().get(id=training.id)

    @staticmethod
    def _check_participant(training, question_set, participant_id):
        if not TrainingParticipant.objects.filter(id=participant_id, training=training, is_deleted=False).exists():
            raise ValidationError(_("This participant is not on this training."))
        if QuestionResponse.objects.filter(training=training, question_set=question_set,
                                           participant_id=participant_id, is_deleted=False).exists():
            raise ValidationError(_("The answers of this participant are already recorded."))

    @register_service_signal('question_response_service.delete')
    @check_authentication
    def delete(self, obj_data):
        try:
            with transaction.atomic():
                response = QuestionResponse.objects.filter(id=obj_data.get('id'), is_deleted=False).first()
                if not response:
                    raise ValidationError(_("These answers were not found."))
                if self._training(response.training_id).status == TrainingStatus.CLOSED:
                    raise ValidationError(_("This training is closed, so its answers cannot be deleted."))
                return self.delete_instance(response)
        except Exception as exc:
            return output_exception(model_name='QuestionResponse', method='delete', exception=exc)


# ---------------------------------------------------------------------------
# Dashboard summary 
# ---------------------------------------------------------------------------
class TrainingSummaryService:
    def __init__(self, user):
        self.user = user

    @check_authentication
    def get_summary(self, *, date_from=None, date_to=None, location_id=None):
        now = timezone.now()
        week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        week_end = week_start + timedelta(days=7)

        qs = visible_trainings(self.user)
        if location_id:
            qs = qs.filter(location_id=location_id)
        if date_from:
            qs = qs.filter(start_datetime__gte=date_from)
        if date_to:
            qs = qs.filter(start_datetime__lte=date_to)

        def count(**f):
            return qs.filter(**f).count()

        by_status = list(qs.values('status').order_by('status').annotate(count=Count('id')))
        by_category = list(qs.values('category_id', 'category__name')
                           .order_by('category__name')
                           .annotate(count=Count('id')))

        return {
            'total_trainings': qs.count(),
            'trainings_this_week': count(start_datetime__gte=week_start, start_datetime__lt=week_end),
            'upcoming_trainings': count(start_datetime__gte=now,
                                        status__in=[TrainingStatus.SCHEDULED, TrainingStatus.APPROVED]),
            'ongoing_trainings': count(status=TrainingStatus.ONGOING),
            'completed_trainings': count(status=TrainingStatus.COMPLETED),
            'cancelled_trainings': count(status=TrainingStatus.CANCELLED),
            'active_trainers': TrainerProfile.objects.filter(is_deleted=False, is_active=True).count(),
            'by_status': [{'status': r['status'], 'count': r['count']} for r in by_status],
            'by_category': [{'category_id': str(r['category_id']) if r['category_id'] else None,
                             'category_name': r['category__name'], 'count': r['count']} for r in by_category],
        }
