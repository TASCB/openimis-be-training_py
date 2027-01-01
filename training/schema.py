"""GraphQL schema (Query + Mutation) for the Training module.

Concatenated into the global openIMIS schema by the assembly (same mechanism as
``payment_cycle``).
"""
import graphene
import graphene_django_optimizer as gql_optimizer
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils.translation import gettext as _

from core.schema import OrderedDjangoFilterConnectionField
from core.services import wait_for_mutation
from location.models import Location

from training.apps import TrainingConfig
from training.models import (
    Training, TrainingCategory, TrainerProfile,
    TrainingAssignment, TrainingParticipant, TrainingMaterial, TrainingEvidence,
    TrainingSession, ParticipantCategory, JobTitle, StaffUserGroup, TrainingLevel,
    TrainingTopic, QuestionSet, Question, QuestionResponse,
)
from training.gql_queries import (
    JobTitleGQLType, StaffUserGroupGQLType, TrainingLevelGQLType,
    TrainingGQLType, TrainingCategoryGQLType, TrainerProfileGQLType,
    ParticipantCategoryGQLType,
    TrainingAssignmentGQLType, TrainingParticipantGQLType, TrainingSessionGQLType,
    TrainingMaterialGQLType, TrainingEvidenceGQLType,
    TrainingConflictGQLType, TrainingSummaryGQLType,
    StatusCountGQLType, CategoryCountGQLType,
    TrainingTopicGQLType, QuestionSetGQLType, QuestionGQLType, QuestionResponseGQLType, TrainingStaffGQLType,
)
from training.services import (
    ConflictService, TrainingSummaryService, resolve_paa_reference, scope_to_user_districts, search_staff,
)
from training.gql_mutations import (
    CreateTrainingMutation, UpdateTrainingMutation, DeleteTrainingMutation,
    SubmitTrainingMutation, ApproveTrainingMutation, RejectTrainingMutation,
    ScheduleTrainingMutation, StartTrainingMutation, CompleteTrainingMutation,
    CancelTrainingMutation, CloseTrainingMutation, ReviseTrainingMutation, RescheduleTrainingMutation,
    CreateTrainingCategoryMutation, UpdateTrainingCategoryMutation, DeleteTrainingCategoryMutation,
    CreateParticipantCategoryMutation, UpdateParticipantCategoryMutation, DeleteParticipantCategoryMutation,
    CreateJobTitleMutation, UpdateJobTitleMutation, DeleteJobTitleMutation,
    CreateTrainingLevelMutation, UpdateTrainingLevelMutation, DeleteTrainingLevelMutation,
    CreateTrainerProfileMutation, UpdateTrainerProfileMutation, DeleteTrainerProfileMutation,
    CreateTrainingAssignmentMutation, UpdateTrainingAssignmentMutation, DeleteTrainingAssignmentMutation,
    CreateTrainingParticipantMutation, UpdateTrainingParticipantMutation, DeleteTrainingParticipantMutation,
    CreateTrainingSessionMutation, UpdateTrainingSessionMutation, DeleteTrainingSessionMutation,
    DeleteTrainingMaterialMutation, DeleteTrainingEvidenceMutation,
    CreateTrainingTopicMutation, UpdateTrainingTopicMutation, DeleteTrainingTopicMutation,
    CreateQuestionSetMutation, UpdateQuestionSetMutation, DeleteQuestionSetMutation,
    CreateQuestionMutation, UpdateQuestionMutation, DeleteQuestionMutation,
    CreateQuestionResponseMutation, DeleteQuestionResponseMutation,
)


def _check(user, perms):
    if type(user) is AnonymousUser or not user.id or not user.has_perms(perms):
        raise PermissionDenied(_("unauthorized"))


def _in_user_districts(queryset, info):
    return scope_to_user_districts(queryset, info.context.user, prefix='training__location')


def _list_filters(kwargs):
    filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
    client_mutation_id = kwargs.get('client_mutation_id')
    if client_mutation_id:
        wait_for_mutation(client_mutation_id)
        filters.append(Q(mutations__mutation__client_mutation_id=client_mutation_id))
    return filters


def _location_filter(parent_location, parent_location_level):
    from location.apps import LocationConfig
    q, key = Q(), "location__uuid"
    for _i in range(len(LocationConfig.location_types)):
        q |= Q(**{key: parent_location})
        key = key.replace("location__", "location__parent__", 1)
    return q


class Query(graphene.ObjectType):
    training = OrderedDjangoFilterConnectionField(
        TrainingGQLType,
        orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(),
        show_deleted=graphene.Boolean(),
        parent_location=graphene.String(),
        parent_location_level=graphene.Int(),
    )
    training_category = OrderedDjangoFilterConnectionField(
        TrainingCategoryGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean())
    participant_category = OrderedDjangoFilterConnectionField(
        ParticipantCategoryGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean())
    training_level = OrderedDjangoFilterConnectionField(
        TrainingLevelGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean())
    training_topic = OrderedDjangoFilterConnectionField(
        TrainingTopicGQLType, orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(), show_deleted=graphene.Boolean())
    question_set = OrderedDjangoFilterConnectionField(
        QuestionSetGQLType, orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(), show_deleted=graphene.Boolean())
    question = OrderedDjangoFilterConnectionField(
        QuestionGQLType, orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(), show_deleted=graphene.Boolean())
    question_response = OrderedDjangoFilterConnectionField(
        QuestionResponseGQLType, orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(), show_deleted=graphene.Boolean())
    training_staff = graphene.List(TrainingStaffGQLType, search=graphene.String(required=True))
    job_title = OrderedDjangoFilterConnectionField(
        JobTitleGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean())
    staff_user_group = OrderedDjangoFilterConnectionField(
        StaffUserGroupGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean())
    trainer_profile = OrderedDjangoFilterConnectionField(
        TrainerProfileGQLType, orderBy=graphene.List(of_type=graphene.String),
        client_mutation_id=graphene.String(), show_deleted=graphene.Boolean())
    training_assignment = OrderedDjangoFilterConnectionField(
        TrainingAssignmentGQLType, orderBy=graphene.List(of_type=graphene.String))
    training_participant = OrderedDjangoFilterConnectionField(
        TrainingParticipantGQLType, orderBy=graphene.List(of_type=graphene.String),
        show_deleted=graphene.Boolean(),
        parent_location=graphene.String(), parent_location_level=graphene.Int())
    training_session = OrderedDjangoFilterConnectionField(
        TrainingSessionGQLType, orderBy=graphene.List(of_type=graphene.String))
    training_material = OrderedDjangoFilterConnectionField(
        TrainingMaterialGQLType, orderBy=graphene.List(of_type=graphene.String))
    training_evidence = OrderedDjangoFilterConnectionField(
        TrainingEvidenceGQLType, orderBy=graphene.List(of_type=graphene.String))

    training_calendar = graphene.List(
        TrainingGQLType,
        date_from=graphene.DateTime(required=True),
        date_to=graphene.DateTime(required=True),
        status=graphene.String(),
        category_id=graphene.UUID(),
        location_id=graphene.Int(),
        trainer_id=graphene.UUID(),
    )

    training_conflicts = graphene.List(
        TrainingConflictGQLType,
        start_datetime=graphene.DateTime(required=True),
        end_datetime=graphene.DateTime(required=True),
        training_id=graphene.UUID(),
        venue=graphene.String(),
        location_id=graphene.Int(),
        trainer_ids=graphene.List(graphene.UUID),
        staff_user_ids=graphene.List(graphene.UUID),
        topic_ids=graphene.List(graphene.UUID),
    )

    training_summary = graphene.Field(
        TrainingSummaryGQLType,
        date_from=graphene.DateTime(),
        date_to=graphene.DateTime(),
        location_id=graphene.Int(),
    )

    # Lets the form show the PAA live without shipping the Zanzibar mapping to the browser.
    paa_for_location = graphene.String(location_id=graphene.Int(required=True))

    # -- resolvers ----------------------------------------------------------
    def resolve_training(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_training_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        client_mutation_id = kwargs.get("client_mutation_id")
        if client_mutation_id:
            wait_for_mutation(client_mutation_id)
            filters.append(Q(mutations__mutation__client_mutation_id=client_mutation_id))
        if kwargs.get('parent_location') is not None:
            filters.append(_location_filter(kwargs['parent_location'], kwargs.get('parent_location_level')))
        # .distinct() guards against duplicate rows when filtering across the
        # reverse `assignments` relation (e.g. assignments_Trainer_Id).
        qs = scope_to_user_districts(Training.objects.filter(*filters), info.context.user)
        return gql_optimizer.query(qs.distinct(), info)

    def resolve_training_category(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_training_category_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        return gql_optimizer.query(TrainingCategory.objects.filter(*filters), info)

    def resolve_participant_category(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_participant_category_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        return gql_optimizer.query(ParticipantCategory.objects.filter(*filters), info)

    def resolve_training_level(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_training_level_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        return gql_optimizer.query(TrainingLevel.objects.filter(*filters), info)

    def resolve_training_topic(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_topic_search_perms)
        return gql_optimizer.query(TrainingTopic.objects.filter(*_list_filters(kwargs)), info)

    def resolve_question_set(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_question_set_search_perms)
        return gql_optimizer.query(QuestionSet.objects.filter(*_list_filters(kwargs)), info)

    def resolve_question(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_question_set_search_perms)
        return gql_optimizer.query(Question.objects.filter(*_list_filters(kwargs)), info)

    def resolve_question_response(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_question_response_search_perms)
        responses = QuestionResponse.objects.filter(*_list_filters(kwargs))
        return gql_optimizer.query(_in_user_districts(responses, info), info)

    def resolve_training_staff(self, info, search, **kwargs):
        user = info.context.user
        needs = (TrainingConfig.gql_participant_create_perms, TrainingConfig.gql_assignment_create_perms,
                 TrainingConfig.gql_trainer_create_perms)
        if type(user) is AnonymousUser or not user.id or not any(user.has_perms(perms) for perms in needs):
            raise PermissionDenied(_("unauthorized"))
        return [
            TrainingStaffGQLType(id=str(staff.id), username=staff.username,
                                 other_names=staff.i_user.other_names, last_name=staff.i_user.last_name)
            for staff in search_staff(search)
        ]

    def resolve_job_title(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_job_title_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        return gql_optimizer.query(JobTitle.objects.filter(*filters), info)

    def resolve_staff_user_group(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_staff_user_group_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        return gql_optimizer.query(StaffUserGroup.objects.filter(*filters), info)

    def resolve_trainer_profile(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_trainer_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        client_mutation_id = kwargs.get("client_mutation_id")
        if client_mutation_id:
            wait_for_mutation(client_mutation_id)
            filters.append(Q(mutations__mutation__client_mutation_id=client_mutation_id))
        return gql_optimizer.query(TrainerProfile.objects.filter(*filters), info)

    def resolve_training_assignment(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_assignment_search_perms)
        return gql_optimizer.query(_in_user_districts(TrainingAssignment.objects.filter(is_deleted=False), info), info)

    def resolve_training_participant(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_participant_search_perms)
        filters = [] if kwargs.get('show_deleted') else [Q(is_deleted=False)]
        parent_location = kwargs.get('parent_location')
        parent_location_level = kwargs.get('parent_location_level')
        if parent_location is not None and parent_location_level is not None:
            filters.append(_location_filter(parent_location, parent_location_level))
        qs = _in_user_districts(TrainingParticipant.objects.filter(*filters), info)
        return gql_optimizer.query(qs.distinct(), info)

    def resolve_training_session(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_session_search_perms)
        return gql_optimizer.query(_in_user_districts(TrainingSession.objects.filter(is_deleted=False), info), info)

    def resolve_training_material(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_material_search_perms)
        return gql_optimizer.query(_in_user_districts(TrainingMaterial.objects.filter(is_deleted=False), info), info)

    def resolve_training_evidence(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_evidence_search_perms)
        return gql_optimizer.query(_in_user_districts(TrainingEvidence.objects.filter(is_deleted=False), info), info)

    def resolve_training_calendar(self, info, date_from, date_to, **kwargs):
        _check(info.context.user, TrainingConfig.gql_dashboard_view_perms)
        qs = (scope_to_user_districts(Training.objects.filter(is_deleted=False), info.context.user)
              .filter(start_datetime__lt=date_to, end_datetime__gt=date_from))
        if kwargs.get('status'):
            qs = qs.filter(status=kwargs['status'])
        if kwargs.get('category_id'):
            qs = qs.filter(category_id=kwargs['category_id'])
        if kwargs.get('location_id'):
            qs = qs.filter(location_id=kwargs['location_id'])
        if kwargs.get('trainer_id'):
            qs = qs.filter(assignments__trainer_id=kwargs['trainer_id'], assignments__is_deleted=False)
        return gql_optimizer.query(qs.distinct().order_by('start_datetime'), info)

    def resolve_training_conflicts(self, info, start_datetime, end_datetime, **kwargs):
        _check(info.context.user, TrainingConfig.gql_training_search_perms)
        conflicts = ConflictService(info.context.user).check(
            start=start_datetime, end=end_datetime,
            training_id=kwargs.get('training_id'), venue=kwargs.get('venue'),
            location_id=kwargs.get('location_id'),
            trainer_ids=kwargs.get('trainer_ids'), staff_user_ids=kwargs.get('staff_user_ids'),
            topic_ids=kwargs.get('topic_ids'),
        )
        return [TrainingConflictGQLType(**c) for c in conflicts]

    def resolve_paa_for_location(self, info, location_id, **kwargs):
        _check(info.context.user, TrainingConfig.gql_training_search_perms)
        return resolve_paa_reference(Location.objects.filter(id=location_id).first())

    def resolve_training_summary(self, info, **kwargs):
        _check(info.context.user, TrainingConfig.gql_dashboard_view_perms)
        data = TrainingSummaryService(info.context.user).get_summary(
            date_from=kwargs.get('date_from'), date_to=kwargs.get('date_to'),
            location_id=kwargs.get('location_id'))
        return TrainingSummaryGQLType(
            total_trainings=data['total_trainings'],
            trainings_this_week=data['trainings_this_week'],
            upcoming_trainings=data['upcoming_trainings'],
            ongoing_trainings=data['ongoing_trainings'],
            completed_trainings=data['completed_trainings'],
            cancelled_trainings=data['cancelled_trainings'],
            active_trainers=data['active_trainers'],
            by_status=[StatusCountGQLType(**r) for r in data['by_status']],
            by_category=[CategoryCountGQLType(**r) for r in data['by_category']],
        )


class Mutation(graphene.ObjectType):
    # Training CRUD
    create_training = CreateTrainingMutation.Field()
    update_training = UpdateTrainingMutation.Field()
    delete_training = DeleteTrainingMutation.Field()
    # Training status workflow
    submit_training = SubmitTrainingMutation.Field()
    approve_training = ApproveTrainingMutation.Field()
    reject_training = RejectTrainingMutation.Field()
    schedule_training = ScheduleTrainingMutation.Field()
    start_training = StartTrainingMutation.Field()
    complete_training = CompleteTrainingMutation.Field()
    cancel_training = CancelTrainingMutation.Field()
    close_training = CloseTrainingMutation.Field()
    revise_training = ReviseTrainingMutation.Field()
    reschedule_training = RescheduleTrainingMutation.Field()
    # Category
    create_training_category = CreateTrainingCategoryMutation.Field()
    update_training_category = UpdateTrainingCategoryMutation.Field()
    delete_training_category = DeleteTrainingCategoryMutation.Field()
    create_training_level = CreateTrainingLevelMutation.Field()
    update_training_level = UpdateTrainingLevelMutation.Field()
    delete_training_level = DeleteTrainingLevelMutation.Field()
    create_training_topic = CreateTrainingTopicMutation.Field()
    update_training_topic = UpdateTrainingTopicMutation.Field()
    delete_training_topic = DeleteTrainingTopicMutation.Field()
    create_question_set = CreateQuestionSetMutation.Field()
    update_question_set = UpdateQuestionSetMutation.Field()
    delete_question_set = DeleteQuestionSetMutation.Field()
    create_question = CreateQuestionMutation.Field()
    update_question = UpdateQuestionMutation.Field()
    delete_question = DeleteQuestionMutation.Field()
    create_question_response = CreateQuestionResponseMutation.Field()
    delete_question_response = DeleteQuestionResponseMutation.Field()
    create_job_title = CreateJobTitleMutation.Field()
    update_job_title = UpdateJobTitleMutation.Field()
    delete_job_title = DeleteJobTitleMutation.Field()
    create_participant_category = CreateParticipantCategoryMutation.Field()
    update_participant_category = UpdateParticipantCategoryMutation.Field()
    delete_participant_category = DeleteParticipantCategoryMutation.Field()
    # Trainer profile
    create_trainer_profile = CreateTrainerProfileMutation.Field()
    update_trainer_profile = UpdateTrainerProfileMutation.Field()
    delete_trainer_profile = DeleteTrainerProfileMutation.Field()
    # Assignment
    create_training_assignment = CreateTrainingAssignmentMutation.Field()
    update_training_assignment = UpdateTrainingAssignmentMutation.Field()
    delete_training_assignment = DeleteTrainingAssignmentMutation.Field()
    # Participant
    create_training_participant = CreateTrainingParticipantMutation.Field()
    update_training_participant = UpdateTrainingParticipantMutation.Field()
    delete_training_participant = DeleteTrainingParticipantMutation.Field()
    create_training_session = CreateTrainingSessionMutation.Field()
    update_training_session = UpdateTrainingSessionMutation.Field()
    delete_training_session = DeleteTrainingSessionMutation.Field()
    # Material / Evidence (create via DRF upload endpoints)
    delete_training_material = DeleteTrainingMaterialMutation.Field()
    delete_training_evidence = DeleteTrainingEvidenceMutation.Field()
