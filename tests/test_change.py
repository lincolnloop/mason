import unittest

from artifacts import change

from .fixtures import CHANGE, make


class ChangeTests(unittest.TestCase):
    def test_valid(self) -> None:
        self.assertEqual(change.validate(CHANGE), [])

    def test_failing_check_is_rejected(self) -> None:
        errors = change.validate(make(CHANGE, verified=[{'check': 'make test', 'result': 'fail'}]))
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith('$.verified[0].result: is fail'))

    def test_skipped_check_needs_a_reason(self) -> None:
        errors = change.validate(
            make(CHANGE, verified=[{'check': 'npm run build', 'result': 'skipped'}])
        )
        self.assertTrue(
            any(
                e.startswith('$.verified[0].note: is required when result is skipped')
                for e in errors
            )
        )
        ok = make(
            CHANGE,
            verified=[{'check': 'npm run build', 'result': 'skipped', 'note': 'no node here'}],
        )
        self.assertEqual(change.validate(ok), [])

    def test_check_left_to_ci(self) -> None:
        verified = [{'check': 'make test', 'result': 'ci'}]
        self.assertEqual(change.validate(make(CHANGE, verified=verified)), [])

    def test_something_must_be_said_about_verification(self) -> None:
        errors = change.validate(make(CHANGE, verified=[], not_verified=[]))
        self.assertTrue(any('both empty' in e for e in errors))

    def test_machine_checked_signal_needs_refs(self) -> None:
        signal = {**CHANGE['success_signal'], 'refs': []}
        errors = change.validate(make(CHANGE, success_signal=signal))
        self.assertIn(
            '$.success_signal.refs: must name what to check when kind is dependabot.alerts_closed',
            errors,
        )

    def test_manual_signal_without_refs(self) -> None:
        signal = {
            'kind': 'manual',
            'refs': [],
            'check_after_days': 0,
            'description': 'Someone confirms the image upload still works',
        }
        self.assertEqual(change.validate(make(CHANGE, success_signal=signal)), [])

    def test_signal_window_is_bounded(self) -> None:
        signal = {**CHANGE['success_signal'], 'check_after_days': 365}
        self.assertIn(
            '$.success_signal.check_after_days: must be at most 90, got 365',
            change.validate(make(CHANGE, success_signal=signal)),
        )

    def test_findings_are_unique_and_present(self) -> None:
        self.assertIn(
            '$.findings: must have at least 1 item(s)', change.validate(make(CHANGE, findings=[]))
        )
        errors = change.validate(make(CHANGE, findings=['a', 'a']))
        self.assertTrue(any('duplicates' in e for e in errors))


class PackTermsTests(unittest.TestCase):
    """A pack's part of a change: the dependabot pack's tables and the packs' signals."""

    def test_an_upgrade_change(self) -> None:
        ok = make(
            CHANGE,
            dependabot={
                'unassessed': [{'number': 9, 'package': 'qs', 'severity': 'low'}],
                'alerts': {
                    'open_before': {'critical': 0, 'high': 1, 'medium': 0, 'low': 0},
                    'closed': [{'number': 7, 'package': 'pillow', 'severity': 'high'}],
                    'already_fixed': [],
                    'undecided': [],
                },
            },
        )
        self.assertEqual(change.validate(ok), [])

    def test_a_malformed_dependabot_block(self) -> None:
        for value, message in (
            ('tables', '$.dependabot: must be an object'),
            ({}, '$.dependabot: is empty'),
            ({'packages': []}, '$.dependabot.packages: is not a known field'),
            ({'dependencies': []}, '$.dependabot.dependencies: must have at least 1'),
            ({'unassessed': [{'number': 0}]}, '$.dependabot.unassessed[0]'),
            (
                {'alerts': {'open_before': {'critical': 0, 'high': 0, 'medium': 0, 'low': 0},
                            'closed': [{'number': 7, 'package': 'p', 'severity': 'high'}],
                            'already_fixed': [], 'undecided': []}},
                '$.dependabot.alerts.closed: closes 1 high alerts, but only 0 were open',
            ),
        ):  # fmt: skip
            with self.subTest(value=value):
                errors = change.validate(make(CHANGE, dependabot=value))
                self.assertTrue(any(e.startswith(message) for e in errors), errors)

    def test_signals(self) -> None:
        for kind in ('manual', 'dependabot.alerts_closed', 'sentry.errors_quiet'):
            signal = {**CHANGE['success_signal'], 'kind': kind}
            with self.subTest(kind=kind):
                self.assertEqual(change.validate(make(CHANGE, success_signal=signal)), [])
        for kind in ('alerts_closed', 'sentry_quiet', 'todos.gone'):
            signal = {**CHANGE['success_signal'], 'kind': kind}
            with self.subTest(kind=kind):
                errors = change.validate(make(CHANGE, success_signal=signal))
                self.assertTrue(errors[0].startswith('$.success_signal.kind: must be one of'))

    def test_a_pack_renders_its_signal(self) -> None:
        from artifacts import render

        from .fixtures import FINDING, RUN

        body = render.change_body(CHANGE, [FINDING], RUN)
        self.assertIn('gh api repos/example/project/dependabot/alerts/$n', body)
        manual = {**CHANGE['success_signal'], 'kind': 'manual', 'refs': []}
        body = render.change_body(make(CHANGE, success_signal=manual), [FINDING], RUN)
        self.assertIn(
            'Check by hand 1 day after merge; nothing checks this automatically yet', body
        )
        self.assertNotIn('gh api', body)


if __name__ == '__main__':
    unittest.main()
