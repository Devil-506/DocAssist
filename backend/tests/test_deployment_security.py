import io
import unittest
from app.security import validate_production, bounded_copy, UploadTooLarge

class DeploymentSecurity(unittest.TestCase):
    def validate(self, **changes):
        values = dict(password='a-strong-password', secret='z'*48, origins=['https://demo.example.org'], ttl=3600, live_db=False, live_url='', allowed_tables=[])
        values.update(changes)
        validate_production(**values)

    def test_valid_configuration(self): self.validate()
    def test_reject_defaults(self):
        for changes in ({'password':'changeme'}, {'secret':'dev-secret-change-in-production'}, {'secret':'a-strong-password'}, {'origins':['*']}, {'origins':['http://example.org']}, {'origins':['https://example.org/path']}, {'ttl':0}, {'live_db':True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): self.validate(**changes)
    def test_exact_limit(self):
        dest = io.BytesIO()
        self.assertEqual(bounded_copy(io.BytesIO(b'abc'), dest, 3), 3)
        self.assertEqual(dest.getvalue(), b'abc')
    def test_oversized(self):
        with self.assertRaises(UploadTooLarge): bounded_copy(io.BytesIO(b'abcd'), io.BytesIO(), 3)
