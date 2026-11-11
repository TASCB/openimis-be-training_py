from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from core.test_helpers import LogInHelper

from training.tests.helpers import second_admin

from training.models import Training, TrainingStatus, TrainingMaterial
from training.services import TrainingService, TrainingMaterialService
from training.views import _upload_error


def _approval_request(training_id):
    from approval.models import ApprovalRequest
    return (ApprovalRequest.objects
            .filter(content_type=ContentType.objects.get_for_model(Training), object_id=str(training_id))
            .order_by('-requested_at').first())


class TrainingWorkflowGuardTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = LogInHelper().get_or_create_user_api()
        cls.service = TrainingService(cls.user)
        cls.approver = second_admin('tr_guard_approver')
        cls.approver_service = TrainingService(cls.approver)
        cls.start = timezone.now() + timedelta(days=30)
        cls.end = cls.start + timedelta(hours=6)

    def _create(self, **over):
        data = {'title': 'Guard test', 'start_datetime': self.start, 'end_datetime': self.end,
                'venue': 'Guard test venue'}
        data.update(over)
        res = self.service.create(data)
        self.assertTrue(res.get('success'), res)
        return res['data']['id']

    def _status(self, tid):
        return Training.objects.get(id=tid).status

    def test_create_ignores_status_and_code(self):
        tid = self._create(status=TrainingStatus.APPROVED, code='HACK01')
        training = Training.objects.get(id=tid)
        self.assertEqual(training.status, TrainingStatus.DRAFT)
        self.assertNotEqual(training.code, 'HACK01')

    def test_update_cannot_change_status(self):
        tid = self._create()
        res = self.service.update({'id': tid, 'status': TrainingStatus.CLOSED, 'venue': 'New venue'})
        self.assertTrue(res.get('success'), res)
        training = Training.objects.get(id=tid)
        self.assertEqual(training.status, TrainingStatus.DRAFT)
        self.assertEqual(training.venue, 'New venue')

    def test_update_refused_after_submit(self):
        tid = self._create()
        self.assertTrue(self.service.transition(tid, 'submit')['success'])
        res = self.service.update({'id': tid, 'venue': 'Changed later'})
        self.assertFalse(res.get('success'))
        self.assertEqual(Training.objects.get(id=tid).venue, 'Guard test venue')

    def test_reject_needs_a_reason(self):
        tid = self._create()
        self.service.transition(tid, 'submit')
        self.assertFalse(self.service.transition(tid, 'reject')['success'])
        self.assertEqual(self._status(tid), TrainingStatus.SUBMITTED)

    def test_submit_raises_an_approval_request_and_approve_decides_it(self):
        tid = self._create()
        self.assertTrue(self.service.transition(tid, 'submit')['success'])
        request = _approval_request(tid)
        self.assertIsNotNone(request)
        self.assertEqual(request.status, 'PENDING')
        self.assertEqual(request.summary.get('reference_code'), Training.objects.get(id=tid).code)

        self.assertTrue(self.approver_service.transition(tid, 'approve')['success'])
        request.refresh_from_db()
        self.assertEqual(request.status, 'APPROVED')
        self.assertEqual(self._status(tid), TrainingStatus.APPROVED)

    def test_reject_in_the_engine_keeps_the_reason(self):
        tid = self._create()
        self.service.transition(tid, 'submit')
        self.assertTrue(self.service.transition(tid, 'reject', reason='Add a second trainer')['success'])
        training = Training.objects.get(id=tid)
        self.assertEqual(training.status, TrainingStatus.REJECTED)
        self.assertEqual(training.json_ext.get('reject_reason'), 'Add a second trainer')
        self.assertEqual(_approval_request(tid).status, 'REJECTED')

        self.assertTrue(self.service.transition(tid, 'revise')['success'])
        self.assertTrue(self.service.transition(tid, 'submit')['success'])
        self.assertEqual(_approval_request(tid).status, 'PENDING')
        self.assertNotIn('reject_reason', Training.objects.get(id=tid).json_ext or {})

    def test_the_creator_cannot_approve_their_own_training(self):
        tid = self._create()
        self.service.transition(tid, 'submit')
        res = self.service.transition(tid, 'approve')
        self.assertFalse(res['success'])
        self.assertEqual(self._status(tid), TrainingStatus.SUBMITTED)
        self.assertEqual(_approval_request(tid).status, 'PENDING')

    def test_the_submitter_cannot_approve_on_the_approvals_page(self):
        from approval.services import ApprovalService
        tid = self._create()
        self.service.transition(tid, 'submit')
        request = _approval_request(tid)
        step = request.steps.get(order=1)
        res = ApprovalService(self.user).approve(str(request.id), str(step.id))
        self.assertFalse(res.get('success'))
        self.assertEqual(self._status(tid), TrainingStatus.SUBMITTED)

    def test_delete_only_in_draft_or_rejected(self):
        tid = self._create()
        self.service.transition(tid, 'submit')
        res = self.service.delete({'id': tid})
        self.assertFalse(res.get('success'))
        self.assertFalse(Training.objects.get(id=tid).is_deleted)

        self.approver_service.transition(tid, 'reject', reason='Wrong district')
        self.assertTrue(self.service.delete({'id': tid}).get('success'))
        self.assertTrue(Training.objects.get(id=tid).is_deleted)

    def test_decision_on_the_approvals_page_moves_the_training(self):
        from approval.services import ApprovalService
        tid = self._create()
        self.service.transition(tid, 'submit')
        request = _approval_request(tid)
        step = request.steps.get(order=1)
        res = ApprovalService(self.user).return_for_correction(str(request.id), str(step.id), comment='Fix dates')
        self.assertTrue(res.get('success'), res)
        training = Training.objects.get(id=tid)
        self.assertEqual(training.status, TrainingStatus.REJECTED)
        self.assertEqual(training.json_ext.get('reject_reason'), 'Fix dates')


class TrainingUploadTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = LogInHelper().get_or_create_user_api()

    def test_material_create_succeeds_with_a_file(self):
        start = timezone.now() + timedelta(days=40)
        tid = TrainingService(self.user).create({
            'title': 'Upload test', 'start_datetime': start, 'end_datetime': start + timedelta(hours=2),
        })['data']['id']
        upload = SimpleUploadedFile('agenda.pdf', b'%PDF-1.1 test', content_type='application/pdf')
        res = TrainingMaterialService(self.user).create({
            'training_id': tid, 'file': upload, 'file_name': 'agenda.pdf', 'file_type': 'application/pdf'})
        self.assertTrue(res.get('success'), res)
        material = TrainingMaterial.objects.get(id=res['data']['id'])
        self.assertTrue(material.file.name.endswith('.pdf'))
        material.file.delete(save=False)

    def test_upload_type_and_size_are_checked(self):
        self.assertIsNone(_upload_error(SimpleUploadedFile('report.PDF', b'x')))
        self.assertIsNotNone(_upload_error(SimpleUploadedFile('script.exe', b'x')))
        big = SimpleUploadedFile('big.pdf', b'x')
        big.size = 500 * 1024 * 1024
        self.assertIsNotNone(_upload_error(big))


class TrainingMutationCoverageTests(TestCase):
    def test_every_workflow_action_has_a_mutation(self):
        from training.schema import Mutation
        from training.services import STATUS_TRANSITIONS
        for action in STATUS_TRANSITIONS:
            self.assertIn(f'{action}_training', Mutation._meta.fields, action)


class TrainingDistrictScopeTests(TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from django.core.cache import cache
        from location.models import Location, UserDistrict
        cls.admin = LogInHelper().get_or_create_user_api()
        own, other = Location.objects.filter(type='D', validity_to__isnull=True).order_by('id')[:2]
        cls.district_user = LogInHelper().get_or_create_user_api(username='tr_district_user', roles=[])
        UserDistrict.objects.create(user=cls.district_user._u, location=own, audit_user_id=-1)
        cache.delete(f'user_locations_{cls.district_user._u.id}')
        start = timezone.now() + timedelta(days=50)
        service = TrainingService(cls.admin)

        def make(title, location):
            data = {'title': title, 'start_datetime': start, 'end_datetime': start + timedelta(hours=2)}
            if location:
                data['location_id'] = location.id
            return service.create(data)['data']['id']
        cls.own_id = make('In my district', own)
        cls.other_id = make('In another district', other)
        cls.unplaced_id = make('No location', None)

    def test_user_sees_own_district_and_unplaced_trainings(self):
        from training.services import visible_trainings
        ids = {str(i) for i in visible_trainings(self.district_user).values_list('id', flat=True)}
        self.assertIn(str(self.own_id), ids)
        self.assertIn(str(self.unplaced_id), ids)
        self.assertNotIn(str(self.other_id), ids)

    def test_admin_sees_every_district(self):
        from training.services import visible_trainings
        ids = {str(i) for i in visible_trainings(self.admin).values_list('id', flat=True)}
        self.assertTrue({str(self.own_id), str(self.other_id)} <= ids)

    def test_user_cannot_move_a_training_in_another_district(self):
        res = TrainingService(self.district_user).transition(self.other_id, 'submit')
        self.assertFalse(res['success'])
        self.assertEqual(Training.objects.get(id=self.other_id).status, TrainingStatus.DRAFT)

    def test_dashboard_counts_only_visible_trainings(self):
        from training.services import TrainingSummaryService
        mine = TrainingSummaryService(self.district_user).get_summary()['total_trainings']
        everyone = TrainingSummaryService(self.admin).get_summary()['total_trainings']
        self.assertLess(mine, everyone)
