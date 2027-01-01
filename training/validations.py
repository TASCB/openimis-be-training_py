"""Validation classes for Training entities (openIMIS core validation mixins)."""
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _, gettext_lazy

from core.models import User
from core.validation import BaseModelValidation, UniqueCodeValidationMixin, ObjectExistsValidationMixin
from core.validation.stringFieldValidationMixin import StringFieldValidationMixin

from training.models import (
    Training, TrainingCategory, TrainerProfile,
    TrainingAssignment, TrainingParticipant, TrainingMaterial, TrainingEvidence,
    TrainingSession, ParticipantCategory, JobTitle, StaffUserGroup, TrainingLevel,
    TrainingTopic, QuestionSet, Question, AnswerType, AttendanceStatus,
)


class _CodedValidation(BaseModelValidation, UniqueCodeValidationMixin,
                       ObjectExistsValidationMixin, StringFieldValidationMixin):
    """Shared create/update validation for entities carrying a unique ``code``."""

    @classmethod
    def validate_create(cls, user, **data):
        code = data.get('code', None)
        cls.validate_empty_string(code)
        cls.validate_unique_code_name(code)

    @classmethod
    def validate_update(cls, user, **data):
        id_ = data.get('id', None)
        cls.validate_object_exists(id_)
        code = data.get('code', None)
        if code:
            cls.validate_unique_code_name(code, id_)


class TrainingValidation(_CodedValidation):
    OBJECT_TYPE = Training

    @classmethod
    def validate_create(cls, user, **data):
        code = data.get('code', None)
        if code:
            cls.validate_empty_string(code)
            cls.validate_unique_code_name(code)
        cls._validate_dates(data)

    @classmethod
    def validate_update(cls, user, **data):
        id_ = data.get('id', None)
        cls.validate_object_exists(id_)
        if 'code' in data:
            existing = Training.objects.filter(id=id_).only('code').first()
            if existing and data.get('code') != existing.code:
                raise ValidationError(_("training.validation.code_immutable"))
            if data.get('code'):
                cls.validate_unique_code_name(data.get('code'), id_)
        cls._validate_dates(data)

    @staticmethod
    def _validate_dates(data):
        start = data.get('start_datetime')
        end = data.get('end_datetime')
        if start and end and end < start:
            raise ValidationError(_("training.validation.end_before_start"))


class TrainingCategoryValidation(_CodedValidation):
    OBJECT_TYPE = TrainingCategory


class ParticipantCategoryValidation(_CodedValidation):
    OBJECT_TYPE = ParticipantCategory


class TrainingLevelValidation(_CodedValidation):
    OBJECT_TYPE = TrainingLevel


class TrainingTopicValidation(_CodedValidation):
    OBJECT_TYPE = TrainingTopic

    @classmethod
    def validate_delete(cls, user, **data):
        if _in_use(TrainingTopic, data.get('id')):
            raise ValidationError(_("This topic is already used. Make it inactive instead."))


class QuestionSetValidation(_CodedValidation):
    OBJECT_TYPE = QuestionSet

    @classmethod
    def validate_update(cls, user, **data):
        super().validate_update(user, **data)
        new_type = data.get('set_type')
        if new_type and question_set_has_answers(data['id']) \
                and not QuestionSet.objects.filter(id=data['id'], set_type=new_type).exists():
            raise ValidationError(_("This question set already has answers, so its type cannot change."))

    @classmethod
    def validate_delete(cls, user, **data):
        if question_set_has_answers(data.get('id')):
            raise ValidationError(_("This question set already has answers. Make it inactive instead."))


def _in_use(model, object_id, ignore=()):
    # Goes through the relations because other modules (community_session) also point at these lists.
    return any(
        relation.related_model.objects.filter(**{relation.field.name: object_id}, is_deleted=False).exists()
        for relation in model._meta.related_objects
        if relation.related_model not in ignore and hasattr(relation.related_model, 'is_deleted')
    )


def question_set_has_answers(question_set_id):
    return _in_use(QuestionSet, question_set_id, ignore=(Question,))


ANSWERED_SET_LOCKED = gettext_lazy("This question set already has answers, so its questions cannot change. "
                                  "Make it inactive and create a new set.")


class QuestionValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = Question

    @classmethod
    def validate_create(cls, user, **data):
        cls._validate(data)

    @classmethod
    def validate_update(cls, user, **data):
        cls.validate_object_exists(data.get('id'))
        current = Question.objects.get(id=data['id'])
        if str(data.get('question_set_id', current.question_set_id)) != str(current.question_set_id):
            raise ValidationError(_("A question cannot move to another question set."))
        fields = ('question_set_id', 'text', 'answer_type', 'choices', 'action_answer')
        cls._validate({name: data.get(name, getattr(current, name)) for name in fields})

    @classmethod
    def validate_delete(cls, user, **data):
        question = Question.objects.filter(id=data.get('id')).first()
        if question and question_set_has_answers(question.question_set_id):
            raise ValidationError(ANSWERED_SET_LOCKED)

    @staticmethod
    def _validate(data):
        if not QuestionSet.objects.filter(id=data.get('question_set_id'), is_deleted=False).exists():
            raise ValidationError(_("Question set not found."))
        if question_set_has_answers(data['question_set_id']):
            raise ValidationError(ANSWERED_SET_LOCKED)
        if not (data.get('text') or '').strip():
            raise ValidationError(_("Write the question."))
        choices = data.get('choices') or []
        if data.get('answer_type') == AnswerType.CHOICE and len(set(choices)) < 2:
            raise ValidationError(_("Give at least two different answers to choose from."))
        action = data.get('action_answer')
        if not action:
            return
        if data.get('answer_type') == AnswerType.TEXT:
            raise ValidationError(_("A text answer cannot be marked as needing action."))
        try:
            clean_answer(data.get('answer_type'), choices, action)
        except ValidationError:
            raise ValidationError(_("The answer that needs action is not a possible answer to this question."))


def clean_answer(answer_type, choices, value):
    value = str(value if value is not None else '').strip()
    if not value:
        return ''
    if answer_type == AnswerType.YES_NO and value not in ('YES', 'NO'):
        raise ValidationError(_("Answer yes or no."))
    if answer_type == AnswerType.RATING and value not in ('1', '2', '3', '4', '5'):
        raise ValidationError(_("Give a rating from 1 to 5."))
    if answer_type == AnswerType.CHOICE and value not in (choices or []):
        raise ValidationError(_("Choose one of the listed answers."))
    if answer_type == AnswerType.NUMBER:
        try:
            number = Decimal(value)
        except InvalidOperation:
            number = None
        if number is None or not number.is_finite():
            raise ValidationError(_("Give a number."))
    return value


def answer_needs_action(question, value):
    if not question.action_answer or not value:
        return False
    if question.answer_type in (AnswerType.RATING, AnswerType.NUMBER):
        return Decimal(value) <= Decimal(question.action_answer)
    return value == question.action_answer


class JobTitleValidation(_CodedValidation):
    OBJECT_TYPE = JobTitle


class StaffUserGroupValidation(_CodedValidation):
    OBJECT_TYPE = StaffUserGroup


class TrainerProfileValidation(_CodedValidation):
    OBJECT_TYPE = TrainerProfile


class TrainingAssignmentValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = TrainingAssignment

    @classmethod
    def validate_create(cls, user, **data):
        if not data.get('trainer_id') and not data.get('staff_user_id') \
                and not data.get('trainer') and not data.get('staff_user'):
            raise ValidationError(_("training.validation.assignment_requires_trainer_or_staff"))

    @classmethod
    def validate_update(cls, user, **data):
        cls.validate_object_exists(data.get('id', None))


class TrainingParticipantValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = TrainingParticipant

    @classmethod
    def validate_create(cls, user, **data):
        cls._validate_once(data)

    @classmethod
    def validate_update(cls, user, **data):
        cls.validate_object_exists(data.get('id'))
        current = TrainingParticipant.objects.get(id=data['id'])
        fields = ('training_id', 'session_id', 'internal_user_id')
        if any(name in data and str(data[name]) != str(getattr(current, name)) for name in fields):
            cls._validate_once({**{name: getattr(current, name) for name in fields}, **data}, current.id)

    @staticmethod
    def _validate_once(data, own_id=None):
        if not data.get('internal_user_id'):
            return
        if not User.objects.filter(id=data['internal_user_id'], i_user__validity_to__isnull=True).exists():
            raise ValidationError(_("This MIS user does not exist or is no longer active."))
        same = TrainingParticipant.objects.filter(
            training_id=data.get('training_id'), session_id=data.get('session_id'),
            internal_user_id=data['internal_user_id'], is_deleted=False,
        ).exclude(attendance_status=AttendanceStatus.REPLACED).exclude(id=own_id)
        if same.exists():
            raise ValidationError(_("This staff member is already on this list."))


class TrainingSessionValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = TrainingSession


class TrainingMaterialValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = TrainingMaterial


class TrainingEvidenceValidation(BaseModelValidation, ObjectExistsValidationMixin):
    OBJECT_TYPE = TrainingEvidence


def validate_training_unique_code(code, uuid=None):
    """Helper for the ``trainingCodeValidity`` GraphQL query."""
    try:
        TrainingValidation().validate_unique_code_name(code, uuid)
        return []
    except ValidationError:
        return [{"message": _("training.validation.code_exists")}]
