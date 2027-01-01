from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace

from django.test import TestCase
from django.utils import timezone
from graphql_relay import to_global_id

from core.models import Role, RoleRight
from core.test_helpers import LogInHelper, create_test_interactive_user, create_test_role
from openIMIS.schema import schema
from training.models import (
    Question, QuestionAnswer, QuestionResponse, QuestionSet, Training, TrainingParticipant, TrainingStatus, TrainingTopic,
)
from training.services import (
    ConflictService, QuestionResponseService, QuestionService, QuestionSetService, TrainerProfileService,
    TrainingAssignmentService, TrainingParticipantService, TrainingService, TrainingTopicService, search_staff,
)


class TopicsAndQuestionsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = LogInHelper().get_or_create_user_api()
        cls.start = timezone.now() + timedelta(days=40)

    def ok(self, result):
        self.assertTrue(result['success'], result.get('detail'))
        return result['data']['id']

    def refused(self, result, text):
        self.assertFalse(result['success'])
        self.assertIn(text, result['detail'])

    def topic(self, code='T1', **data):
        return self.ok(TrainingTopicService(self.user).create({'code': code, 'name': f'Topic {code}', **data}))

    def training(self, status=TrainingStatus.DRAFT, topics=(), title='Topics'):
        training_id = self.ok(TrainingService(self.user).create({
            'title': title, 'start_datetime': self.start, 'end_datetime': self.start + timedelta(hours=2),
            'topic_ids': list(topics)}))
        Training.objects.filter(id=training_id).update(status=status)
        return training_id

    def question_set(self, *questions, **data):
        set_id = self.ok(QuestionSetService(self.user).create({'code': 'QS1', 'name': 'Set', 'set_type': 'EVALUATION', **data}))
        ids = [self.ok(QuestionService(self.user).create({'question_set_id': set_id, 'sequence': i, **q}))
               for i, q in enumerate(questions)]
        return set_id, ids

    def attended(self, topics, status, attendance='ATTENDED'):
        self.ok(TrainingParticipantService(self.user).create({
            'training_id': self.training(status, topics), 'full_name': 'A', 'internal_user_id': self.user.id,
            'attendance_status': attendance}))

    # topics
    def test_topics_can_be_the_only_change_and_are_kept_when_not_sent(self):
        first, second = self.topic('A'), self.topic('B')
        training_id = self.training(topics=[first])
        service = TrainingService(self.user)
        self.ok(service.update({'id': training_id, 'topic_ids': [first, second]}))
        self.ok(TrainingService(self.user).update({'id': training_id, 'title': 'Renamed'}))
        self.assertEqual(Training.objects.get(id=training_id).topics.count(), 2)
        self.ok(TrainingService(self.user).update({'id': training_id, 'topic_ids': []}))
        self.assertEqual(Training.objects.get(id=training_id).topics.count(), 0)

    def test_used_topic_cannot_be_deleted_but_can_be_made_inactive(self):
        topic = self.topic()
        self.training(topics=[topic])
        self.refused(TrainingTopicService(self.user).delete({'id': topic}), 'already used')
        self.ok(TrainingTopicService(self.user).update({'id': topic, 'is_active': False}))
        self.assertFalse(TrainingTopic.objects.get(id=topic).is_active)

    # trained in the topic
    def warnings(self, topic, **people):
        found = ConflictService(self.user).check(
            start=self.start, end=self.start + timedelta(hours=1), topic_ids=[topic], **people)
        return [c for c in found if c['type'] == 'TOPIC']

    def test_untrained_staff_gives_a_warning_that_does_not_block(self):
        topic = self.topic()
        found = self.warnings(topic, staff_user_ids=[self.user.id])
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0]['hard'])
        self.assertIn('Topic T1', found[0]['message'])

    def test_only_attendance_at_a_completed_training_counts(self):
        topic = self.topic()
        self.attended([topic], TrainingStatus.COMPLETED, 'INVITED')
        self.attended([topic], TrainingStatus.ONGOING)
        self.attended([self.topic('OTHER')], TrainingStatus.COMPLETED)
        self.assertEqual(len(self.warnings(topic, staff_user_ids=[self.user.id])), 1)
        self.attended([topic], TrainingStatus.COMPLETED)
        self.assertEqual(self.warnings(topic, staff_user_ids=[self.user.id]), [])

    def test_trainer_profile_is_checked_through_its_mis_user(self):
        topic = self.topic()

        def trainer(**data):
            return self.ok(TrainerProfileService(self.user).create({'full_name': 'Trainer', **data}))
        linked, unlinked = trainer(staff_user_id=self.user.id), trainer()
        external = trainer(trainer_type='EXTERNAL')
        self.assertIn('no completed training', self.warnings(topic, trainer_ids=[linked])[0]['message'])
        self.assertIn('cannot be checked', self.warnings(topic, trainer_ids=[unlinked])[0]['message'])
        self.assertEqual(self.warnings(topic, trainer_ids=[external]), [])

    def test_untrained_staff_can_still_be_scheduled(self):
        training_id = self.training(TrainingStatus.APPROVED, [self.topic()])
        self.ok(TrainingAssignmentService(self.user).create({'training_id': training_id, 'staff_user_id': self.user.id}))
        self.assertTrue(TrainingService(self.user).transition(training_id, 'schedule')['success'])

    # participants
    def test_linked_participant_is_added_once_per_list(self):
        training_id = self.training()
        row = {'training_id': training_id, 'full_name': 'Asha', 'internal_user_id': self.user.id}
        first = self.ok(TrainingParticipantService(self.user).create(dict(row)))
        self.refused(TrainingParticipantService(self.user).create(dict(row)), 'already on this list')
        typed = self.ok(TrainingParticipantService(self.user).create({'training_id': training_id, 'full_name': 'Asha'}))
        self.refused(TrainingParticipantService(self.user).update(
            {'id': typed, 'internal_user_id': self.user.id}), 'already on this list')
        self.ok(TrainingParticipantService(self.user).update({'id': first, 'attendance_status': 'ATTENDED'}))
        self.ok(TrainingParticipantService(self.user).update({'id': first, 'internal_user_id': None}))
        self.assertIsNone(TrainingParticipant.objects.get(id=first).internal_user_id)

    def test_staff_search_needs_two_letters(self):
        self.assertEqual(list(search_staff('a')), [])
        self.assertIn(self.user.id, [u.id for u in search_staff(self.user.username)])

    # question sets
    def test_optional_question_stays_optional(self):
        _, (question,) = self.question_set({'text': 'Any comment?', 'answer_type': 'TEXT', 'is_required': False})
        self.assertFalse(Question.objects.get(id=question).is_required)

    def test_question_rules(self):
        set_id, _ = self.question_set()
        base = {'question_set_id': set_id, 'text': 'Q'}
        service = QuestionService(self.user)
        self.refused(service.create({**base, 'answer_type': 'CHOICE', 'choices': ['One']}), 'at least two')
        self.refused(service.create({**base, 'answer_type': 'YES_NO', 'action_answer': 'MAYBE'}), 'not a possible answer')
        self.refused(service.create({**base, 'answer_type': 'TEXT', 'action_answer': 'x'}), 'text answer')

    def answer(self, training_id, set_id, answers, **data):
        return QuestionResponseService(self.user).create({
            'training_id': training_id, 'question_set_id': set_id,
            'answers': [{'question_id': q, 'value': v} for q, v in answers], **data})

    def test_answers_are_checked_and_flagged(self):
        set_id, (rating, safe, note) = self.question_set(
            {'text': 'Rate it', 'answer_type': 'RATING', 'action_answer': '2'},
            {'text': 'Was the venue safe?', 'answer_type': 'YES_NO', 'action_answer': 'NO'},
            {'text': 'Comment', 'answer_type': 'TEXT', 'is_required': False})
        training_id = self.training(TrainingStatus.COMPLETED)
        self.refused(self.answer(training_id, set_id, [(rating, '6'), (safe, 'YES')]), '1 to 5')
        self.refused(self.answer(training_id, set_id, [(rating, '4')]), 'Was the venue safe?')
        fine = self.ok(self.answer(training_id, set_id, [(rating, '4'), (safe, 'YES')]))
        bad = self.ok(self.answer(training_id, set_id, [(rating, '1'), (safe, 'YES'), (note, 'Too hot')]))
        self.assertFalse(QuestionResponse.objects.get(id=fine).needs_action)
        self.assertTrue(QuestionResponse.objects.get(id=bad).needs_action)
        self.assertEqual(QuestionAnswer.objects.filter(response_id=bad, needs_action=True).count(), 1)

    def test_answers_follow_the_training_status(self):
        set_id, (question,) = self.question_set({'text': 'Safe?', 'answer_type': 'YES_NO'})
        for status in (TrainingStatus.DRAFT, TrainingStatus.SCHEDULED, TrainingStatus.CLOSED):
            self.refused(self.answer(self.training(status), set_id, [(question, 'YES')]), 'cannot be answered')
        training_id = self.training(TrainingStatus.COMPLETED)
        response = self.ok(self.answer(training_id, set_id, [(question, 'YES')]))
        Training.objects.filter(id=training_id).update(status=TrainingStatus.CLOSED)
        self.refused(QuestionResponseService(self.user).delete({'id': response}), 'closed')

    def test_one_answer_sheet_per_participant(self):
        set_id, (question,) = self.question_set({'text': 'Safe?', 'answer_type': 'YES_NO'})
        training_id = self.training(TrainingStatus.COMPLETED)
        person = self.ok(TrainingParticipantService(self.user).create({'training_id': training_id, 'full_name': 'A'}))
        self.ok(self.answer(training_id, set_id, [(question, 'YES')], participant_id=person))
        self.refused(self.answer(training_id, set_id, [(question, 'NO')], participant_id=person), 'already recorded')
        other = self.training(TrainingStatus.COMPLETED)
        self.refused(self.answer(other, set_id, [(question, 'NO')], participant_id=person), 'not on this training')

    def test_answered_set_is_locked(self):
        set_id, (question,) = self.question_set({'text': 'Safe?', 'answer_type': 'YES_NO'})
        response = self.ok(self.answer(self.training(TrainingStatus.COMPLETED), set_id, [(question, 'YES')]))
        self.refused(QuestionService(self.user).update({'id': question, 'text': 'Other?'}), 'already has answers')
        self.refused(QuestionService(self.user).delete({'id': question}), 'already has answers')
        self.refused(QuestionSetService(self.user).delete({'id': set_id}), 'already has answers')
        self.refused(QuestionSetService(self.user).update({'id': set_id, 'set_type': 'BASELINE'}), 'type cannot change')
        self.ok(QuestionSetService(self.user).update({'id': set_id, 'is_active': False}))
        self.assertFalse(QuestionSet.objects.get(id=set_id).is_active)
        self.assertTrue(QuestionResponseService(self.user).delete({'id': response})['success'])

    def test_answers_cannot_be_reached_around_their_query(self):
        set_id, (question,) = self.question_set({'text': 'Safe?', 'answer_type': 'YES_NO'})
        response = self.ok(self.answer(self.training(TrainingStatus.COMPLETED), set_id, [(question, 'YES')]))
        plain = create_test_interactive_user(username='trplain', roles=[create_test_role([], name='No training rights').id])
        query = '{ node(id: "%s") { id } }' % to_global_id('QuestionResponseGQLType', response)
        by_question = '{ node(id: "%s") { ... on QuestionGQLType { answers { value } } } }' % to_global_id(
            'QuestionGQLType', question)
        for user, reached in ((self.user, True), (plain, False)):
            context = SimpleNamespace(user=user, META={}, headers={}, COOKIES={}, session={}, method='POST', path='/')
            self.assertEqual(bool(schema.execute(query, context=context).data['node']), reached)
            found = schema.execute(by_question, context=context)
            self.assertEqual(bool(found.data['node']['answers']), reached, found.errors)

    def test_menu_entry_is_added_once_at_the_end(self):
        add = import_module('training.migrations.0015_training_setup_menu').with_setup_entry
        config = {'menus': [{'id': 'TrainingMainMenu', 'submenus': [{'position': 1, 'id': 'training.trainings'}]}, {'id': 'X'}]}
        once = add(config)
        self.assertEqual(once['menus'][0]['submenus'][-1], {'position': 2, 'id': 'training.setup'})
        self.assertEqual(add(once), once)


class TrainingRightsTests(TestCase):
    QUERY = '{ trainingStaff(search: "ad") { id username } }'

    def client_user(self, name, *rights):
        role = Role.objects.create(name=name, is_system=0, is_blocked=False, audit_user_id=1)
        for right in rights:
            RoleRight.objects.create(role=role, right_id=right, audit_user_id=1)
        return LogInHelper().get_or_create_user_api(username=name, roles=[role.id])

    def run_query(self, user, query):
        import graphene
        from types import SimpleNamespace
        from training.schema import Mutation, Query
        schema = graphene.Schema(query=Query, mutation=Mutation)
        return schema.execute(query, context_value=SimpleNamespace(user=user, META={}, headers={}))

    def test_staff_search_works_without_the_user_list_right(self):
        allowed = self.run_query(self.client_user('tr_allowed', 210702), self.QUERY)
        self.assertIsNone(allowed.errors)
        self.assertTrue(self.run_query(self.client_user('tr_refused', 210101), self.QUERY).errors)

    def test_lists_need_their_own_right(self):
        user = self.client_user('tr_topics', 211501)
        self.assertIsNone(self.run_query(user, '{ trainingTopic { edges { node { code nameSw } } } }').errors)
        self.assertTrue(self.run_query(user, '{ questionSet { edges { node { code } } } }').errors)
        self.assertTrue(self.run_query(user, '{ questionResponse { edges { node { id } } } }').errors)
