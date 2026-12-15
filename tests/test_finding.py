import unittest

from artifacts import finding

from .fixtures import FINDING, make


def errors_for(artifact: dict) -> list[str]:
    return finding.validate(artifact)


class FindingTests(unittest.TestCase):
    def test_valid(self) -> None:
        self.assertEqual(errors_for(FINDING), [])

    def test_not_an_object(self) -> None:
        self.assertEqual(finding.validate([]), ['$: must be an object, got array'])

    def test_missing_field_is_reported_once(self) -> None:
        self.assertEqual(errors_for(make(FINDING, title=...)), ['$.title: is required'])
        self.assertEqual(errors_for(make(FINDING, source=...)), ['$.source: is required'])

    def test_missing_and_unknown_fields(self) -> None:
        errors = errors_for(make(FINDING, claim=..., summary='typo for claim'))
        self.assertIn('$.claim: is required', errors)
        self.assertTrue(any(e.startswith('$.summary: is not a known field') for e in errors))

    def test_wrong_schema_and_envelope(self) -> None:
        errors = errors_for(
            make(FINDING, schema='finding/9', project='no-slash', produced_by={'skill': 'x'})
        )
        self.assertIn("$.schema: must be 'finding/2', got 'finding/9'", errors)
        self.assertTrue(any(e.startswith('$.project: must match owner/repo') for e in errors))
        self.assertIn('$.produced_by.automation_sha: is required', errors)

    def test_dirty_automation_sha_is_allowed(self) -> None:
        artifact = make(
            FINDING,
            produced_by={'skill': 'dependency-upgrades', 'automation_sha': 'a' * 40 + '-dirty'},
        )
        self.assertEqual(errors_for(artifact), [])

    def test_fingerprint_needs_an_area(self) -> None:
        errors = errors_for(make(FINDING, fingerprint='no-area'))
        self.assertTrue(any(e.startswith('$.fingerprint: must match area/slug') for e in errors))

    def test_evidence_is_required_and_typed(self) -> None:
        self.assertIn(
            '$.evidence: must have at least 1 item(s)', errors_for(make(FINDING, evidence=[]))
        )
        errors = errors_for(
            make(FINDING, evidence=[{'ref': 'x', 'note': 'y', 'status': 'probably'}])
        )
        self.assertIn(
            "$.evidence[0].status: must be one of inferred, verified, got 'probably'", errors
        )

    def test_tracked_by_is_a_link_or_null(self) -> None:
        self.assertEqual(errors_for(make(FINDING, tracked_by=None)), [])
        self.assertEqual(errors_for(make(FINDING, tracked_by='https://example.com/1')), [])
        self.assertTrue(errors_for(make(FINDING, tracked_by=3)))

    def test_a_kind_or_key_of_no_installed_pack_is_refused(self) -> None:
        errors = errors_for(make(FINDING, kind='todos.fix', dependabot=...))
        self.assertTrue(any(e.startswith('$.kind: must be one of') for e in errors), errors)
        errors = errors_for(make(FINDING, todos={'file': 'a.py'}))
        self.assertTrue(any(e.startswith('$.todos: is not a known field') for e in errors), errors)

    def test_a_replaced_format_says_to_migrate(self) -> None:
        from artifacts import validate

        self.assertEqual(
            validate(make(FINDING, schema='finding/1')),
            ['$.schema: finding/1 is now finding/2: run `mason migrate` to rewrite the store'],
        )

    def test_reports_every_error(self) -> None:
        errors = errors_for(make(FINDING, kind='nope', severity='high', title=''))
        self.assertEqual(len(errors), 3)


if __name__ == '__main__':
    unittest.main()
