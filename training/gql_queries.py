"""GraphQL object types for the Training module."""
import graphene
from django.urls import reverse
from graphene_django import DjangoObjectType

from core import ExtendedConnection
from location.models import Location
from training.apps import TrainingConfig
from training.models import (
    Training, TrainingCategory, TrainerProfile,
    TrainingAssignment, TrainingParticipant, TrainingMaterial, TrainingEvidence,
    TrainingSession, ParticipantCategory, JobTitle, StaffUserGroup, TrainingLevel,
    TrainingTopic, QuestionSet, Question, QuestionResponse, QuestionAnswer,
)
from training.services import ANSWERS_OPEN, checkin_open, resolve_paa_reference, scope_to_user_districts
from training.validations import question_set_has_answers


class TrainingCategoryGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = TrainingCategory
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "date_created": ["exact", "lt", "lte", "gt", "gte"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class ParticipantCategoryGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = ParticipantCategory
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "sequence": ["exact", "lt", "lte", "gt", "gte"],
            "primary_for_levels__code": ["exact", "in"],
            "facilitator_for_levels__code": ["exact", "in"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "date_created": ["exact", "lt", "lte", "gt", "gte"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingLevelGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = TrainingLevel
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "sequence": ["exact", "lt", "lte", "gt", "gte"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingTopicGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = TrainingTopic
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "sequence": ["exact", "lt", "lte", "gt", "gte"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class StaffUserGroupGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = StaffUserGroup
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class JobTitleGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = JobTitle
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "sn": ["exact", "lt", "lte", "gt", "gte"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "user_group_id": ["exact"],
            "user_group__code": ["exact", "in"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainerProfileGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = TrainerProfile
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "full_name": ["exact", "istartswith", "icontains", "iexact"],
            "gender": ["exact", "in", "isnull"],
            "position_id": ["exact", "isnull"],
            "position__code": ["exact", "in"],
            "position__user_group__code": ["exact", "in"],
            "email": ["exact", "icontains"],
            "phone": ["exact", "icontains"],
            "organization": ["exact", "icontains"],
            "trainer_type": ["exact"],
            "specialization": ["exact", "icontains"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


def _str_list(value):
    return [str(v) for v in value] if isinstance(value, list) else []


class QuestionSetGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    set_type = graphene.String()
    question_count = graphene.Int()
    has_answers = graphene.Boolean()

    def resolve_question_count(self, info):
        return self.questions.filter(is_deleted=False).count()

    def resolve_has_answers(self, info):
        return question_set_has_answers(self.id)

    class Meta:
        model = QuestionSet
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "name": ["exact", "istartswith", "icontains", "iexact"],
            "set_type": ["exact", "in"],
            "is_active": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class QuestionGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    answer_type = graphene.String()
    choices = graphene.List(graphene.String)

    def resolve_choices(self, info):
        return _str_list(self.choices)

    class Meta:
        model = Question
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "question_set_id": ["exact"],
            "answer_type": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


def _own_answers(queryset, info, training):
    """Trainings, questions and question sets also lead to answers, past the check of the questionResponse query."""
    user = info.context.user
    if not user.has_perms(TrainingConfig.gql_question_response_search_perms):
        return queryset.none()
    return scope_to_user_districts(queryset, user, prefix=f'{training}__location')


class QuestionAnswerGQLType(DjangoObjectType):
    @classmethod
    def get_queryset(cls, queryset, info):
        return _own_answers(queryset, info, 'response__training')

    class Meta:
        model = QuestionAnswer
        fields = ('id', 'question', 'value', 'needs_action')


class QuestionResponseGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    answers = graphene.List(QuestionAnswerGQLType)

    def resolve_answers(self, info):
        return self.answers.select_related('question').order_by('question__sequence', 'question__date_created')

    @classmethod
    def get_queryset(cls, queryset, info):
        return _own_answers(queryset, info, 'training')

    class Meta:
        model = QuestionResponse
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "question_set_id": ["exact"],
            "question_set__set_type": ["exact"],
            "needs_action": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    learning_outcomes = graphene.List(graphene.String)
    intended_for = graphene.List(graphene.String)
    topics = graphene.List(TrainingTopicGQLType)
    answerable_set_types = graphene.List(graphene.String)

    def resolve_answerable_set_types(self, info):
        return [set_type for set_type, statuses in ANSWERS_OPEN.items() if self.status in statuses]

    def resolve_topics(self, info):
        return self.topics.order_by('sequence', 'name')

    def resolve_learning_outcomes(self, info):
        return _str_list(self.learning_outcomes)

    def resolve_intended_for(self, info):
        return _str_list(self.intended_for)

    class Meta:
        model = Training
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "code": ["exact", "istartswith", "icontains", "iexact"],
            "title": ["exact", "istartswith", "icontains", "iexact"],
            "status": ["exact", "in"],
            "venue": ["exact", "icontains"],
            "paa_reference": ["exact", "icontains"],
            "category_id": ["exact"],
            "level_id": ["exact"],
            "level__code": ["exact", "in"],
            "topics__id": ["exact"],
            "location_id": ["exact"],
            # reverse relation → GraphQL arg "assignments_Trainer_Id" (searcher trainer filter)
            "assignments__trainer__id": ["exact"],
            "start_datetime": ["exact", "lt", "lte", "gt", "gte"],
            "end_datetime": ["exact", "lt", "lte", "gt", "gte"],
            "expected_participants": ["exact", "lt", "lte", "gt", "gte"],
            "is_deleted": ["exact"],
            "date_created": ["exact", "lt", "lte", "gt", "gte"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingAssignmentGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')

    class Meta:
        model = TrainingAssignment
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "trainer_id": ["exact"],
            "staff_user_id": ["exact"],
            "role": ["exact", "in"],
            "status": ["exact", "in"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingParticipantGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    # Reporting unit for a participant: the district on the mainland, the island scope
    # (UNGUJA/PEMBA) in Zanzibar — regardless of how deep the stored location is.
    paa_reference = graphene.String()

    def resolve_paa_reference(self, info):
        """Resolved from location_id rather than self.location: the optimizer defers the
        relation when the query asks only for this field, and a select_related hint then
        collides with that deferral. Memoised per request, so a list of participants costs
        one query per distinct location instead of four per row."""
        if not self.location_id:
            return None
        cache = getattr(info.context, '_training_paa_cache', None)
        if cache is None:
            cache = {}
            setattr(info.context, '_training_paa_cache', cache)
        if self.location_id not in cache:
            location = (Location.objects.filter(id=self.location_id)
                        .select_related('parent__parent__parent').first())
            cache[self.location_id] = resolve_paa_reference(location) if location else None
        return cache[self.location_id]

    class Meta:
        model = TrainingParticipant
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "training__title": ["icontains"],
            "training__code": ["icontains"],
            "session_id": ["exact"],
            "full_name": ["exact", "istartswith", "icontains", "iexact"],
            "gender": ["exact", "in", "isnull"],
            "category_id": ["exact", "in", "isnull"],
            "category__code": ["exact", "in"],
            "attendance_status": ["exact", "in"],
            "self_registered": ["exact"],
            "internal_user_id": ["exact"],
            "location_id": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingSessionGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    # Effective public state, not the raw switch.
    checkin_open = graphene.Boolean()

    def resolve_checkin_open(self, info):
        return checkin_open(self)

    class Meta:
        model = TrainingSession
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "title": ["exact", "icontains"],
            "registration_open": ["exact"],
            "registration_token": ["exact"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingMaterialGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    file_url = graphene.String(description="Download address; checks the right and the district")

    def resolve_file_url(root, info):
        return reverse('training_material_download', args=[root.id]) if root.file else None

    class Meta:
        model = TrainingMaterial
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "file_name": ["exact", "icontains"],
            "file_type": ["exact", "icontains"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


class TrainingEvidenceGQLType(DjangoObjectType):
    uuid = graphene.String(source='uuid')
    file_url = graphene.String(description="Download address; checks the right and the district")

    def resolve_file_url(root, info):
        return reverse('training_evidence_download', args=[root.id]) if root.file else None

    class Meta:
        model = TrainingEvidence
        interfaces = (graphene.relay.Node,)
        filter_fields = {
            "id": ["exact"],
            "training_id": ["exact"],
            "evidence_type": ["exact", "in"],
            "file_name": ["exact", "icontains"],
            "file_type": ["exact", "icontains"],
            "is_deleted": ["exact"],
            "version": ["exact"],
        }
        connection_class = ExtendedConnection


# --- Non-model types -------------------------------------------------------
class TrainingConflictGQLType(graphene.ObjectType):
    type = graphene.String()
    hard = graphene.Boolean()
    message = graphene.String()
    conflicting_training_id = graphene.String()
    conflicting_training_code = graphene.String()
    subject_id = graphene.String()
    subject_label = graphene.String()


class TrainingStaffGQLType(graphene.ObjectType):
    id = graphene.String()
    username = graphene.String()
    other_names = graphene.String()
    last_name = graphene.String()


class StatusCountGQLType(graphene.ObjectType):
    status = graphene.String()
    count = graphene.Int()


class CategoryCountGQLType(graphene.ObjectType):
    category_id = graphene.String()
    category_name = graphene.String()
    count = graphene.Int()


class TrainingSummaryGQLType(graphene.ObjectType):
    total_trainings = graphene.Int()
    trainings_this_week = graphene.Int()
    upcoming_trainings = graphene.Int()
    ongoing_trainings = graphene.Int()
    completed_trainings = graphene.Int()
    cancelled_trainings = graphene.Int()
    active_trainers = graphene.Int()
    by_status = graphene.List(StatusCountGQLType)
    by_category = graphene.List(CategoryCountGQLType)
