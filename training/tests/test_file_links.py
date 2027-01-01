from types import SimpleNamespace
from uuid import uuid4

from django.test import SimpleTestCase

from training.gql_queries import TrainingEvidenceGQLType, TrainingMaterialGQLType


class FileLinkTest(SimpleTestCase):
    """The phone app asks for fileUrl; without the field its whole training download fails."""

    def test_link_is_the_checked_download_not_the_storage_path(self):
        for gql_type, folder in ((TrainingMaterialGQLType, 'materials'), (TrainingEvidenceGQLType, 'evidence')):
            self.assertIn('file_url', gql_type._meta.fields)
            record = SimpleNamespace(id=uuid4(), file='training/x.pdf')
            self.assertTrue(gql_type.resolve_file_url(record, None).endswith(f'training/{folder}/{record.id}/download/'))

    def test_no_file_no_link(self):
        self.assertIsNone(TrainingMaterialGQLType.resolve_file_url(SimpleNamespace(id=uuid4(), file=None), None))
