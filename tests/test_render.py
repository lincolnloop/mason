import unittest

from artifacts import embed, render

from .fixtures import (
    CHANGE,
    FINDING,
    REVIEW,
    REVIEW_FINDING,
    REVIEW_RUN,
    RUN,
    SHA_A,
    make,
)


def review_of(*findings: dict, **changes) -> dict:
    return make(REVIEW, findings=list(findings), **changes)


SUGGESTION = make(
    REVIEW_FINDING,
    id='F2',
    fingerprint='app/naming',
    severity='nit',
    title='Name',
    location={'path': 'app/views.py', 'line': 13, 'side': 'RIGHT', 'in_diff': True},
    suggestion='    extra = False',
)
OUTSIDE = make(
    REVIEW_FINDING,
    id='F3',
    fingerprint='app/model-slug',
    severity='suggestion',
    title='Slug not unique',
    location={'path': 'app/models.py', 'line': 171, 'side': 'RIGHT', 'in_diff': False},
)


class DispositionTests(unittest.TestCase):
    def test_blocking(self) -> None:
        self.assertEqual(render.disposition(REVIEW), 'Changes requested')
        self.assertEqual(render.counts(REVIEW), '1 important')

    def test_non_blocking(self) -> None:
        review = review_of(SUGGESTION, OUTSIDE)
        self.assertEqual(render.disposition(review), 'No blocking findings')
        self.assertEqual(render.counts(review), '1 suggestion, 1 nit')

    def test_resolved_findings_do_not_count(self) -> None:
        review = review_of(make(REVIEW_FINDING, status='addressed'), followup_of=SHA_A)
        self.assertEqual(render.disposition(review), 'No findings')
        self.assertEqual(render.counts(review), 'none open')


class CommentTests(unittest.TestCase):
    def test_comment_groups_by_severity(self) -> None:
        review = review_of(SUGGESTION, REVIEW_FINDING, OUTSIDE)
        comment = render.review_comment(review, REVIEW_RUN)
        self.assertIn('**Changes requested** (1 important, 1 suggestion, 1 nit)', comment)
        self.assertLess(comment.index('### Important'), comment.index('### Suggestions'))
        self.assertLess(comment.index('### Suggestions'), comment.index('### Nits'))
        self.assertIn('**F3. Slug not unique** `app/models.py:171`', comment)
        self.assertIn('Suggested replacement:\n\n```\n    extra = False\n```', comment)
        self.assertEqual(embed.extract(comment), [])  # the review is read from the store

    def test_follow_up_lists_earlier_findings(self) -> None:
        review = review_of(
            make(REVIEW_FINDING, status='declined'),
            make(SUGGESTION, status='still_open'),
            followup_of=SHA_A,
        )
        comment = render.review_comment(review, REVIEW_RUN)
        self.assertIn('### Since the last review\n\n- **F1. Lookup**: declined', comment)
        self.assertIn('(still open from the last review)', comment)

    def test_notes(self) -> None:
        finding = make(REVIEW_FINDING, evidence='inferred', rule='correctness/x', location=None)
        comment = render.review_comment(review_of(finding), REVIEW_RUN)
        self.assertIn('**F1. Lookup** (inferred, not verified; rule `correctness/x`)', comment)

    def test_rendered_whatever_its_length(self) -> None:
        # GitHub's limit is the target's, checked when publishing (test_publishing).
        review = review_of(make(REVIEW_FINDING, body='x' * 70_000))
        self.assertGreater(len(render.review_comment(review, REVIEW_RUN)), 70_000)


class PayloadTests(unittest.TestCase):
    def test_no_inline_by_default(self) -> None:
        payload = render.review_payload(review_of(REVIEW_FINDING, SUGGESTION), REVIEW_RUN)
        self.assertEqual(payload['event'], 'COMMENT')
        self.assertEqual(payload['commit_id'], REVIEW['head_sha'])
        self.assertEqual(payload['comments'], [])

    def test_only_suggestions_inline(self) -> None:
        payload = render.review_payload(
            review_of(REVIEW_FINDING, SUGGESTION, OUTSIDE), REVIEW_RUN, 'suggestions'
        )
        self.assertEqual(len(payload['comments']), 1)
        comment = payload['comments'][0]
        self.assertEqual(
            (comment['path'], comment['line'], comment['side']), ('app/views.py', 13, 'RIGHT')
        )
        self.assertIn('```suggestion\n    extra = False\n```', comment['body'])
        self.assertIn('(suggestion posted inline)', payload['body'])

    def test_follow_up_posts_only_new_findings_inline(self) -> None:
        # A finding carried forward already has its inline comment from the earlier review.
        carried = make(REVIEW_FINDING, status='still_open')
        fresh = make(SUGGESTION, status='new')
        payload = render.review_payload(
            review_of(carried, fresh, followup_of=SHA_A), REVIEW_RUN, 'all'
        )
        self.assertEqual([c['line'] for c in payload['comments']], [13])
        self.assertIn('(still open from the last review)', payload['body'])

    def test_the_setting_is_kept_with_the_payload(self) -> None:
        payload = render.review_payload(review_of(REVIEW_FINDING), REVIEW_RUN, 'all')
        self.assertEqual(payload['inline'], 'all')

    def test_all_inline_skips_out_of_diff_and_closed(self) -> None:
        closed = make(SUGGESTION, id='F4', fingerprint='app/closed', status='withdrawn')
        review = review_of(REVIEW_FINDING, OUTSIDE, closed, followup_of=SHA_A)
        payload = render.review_payload(review, REVIEW_RUN, 'all')
        self.assertEqual([c['line'] for c in payload['comments']], [12])

    def test_range_is_carried(self) -> None:
        ranged = make(
            REVIEW_FINDING,
            location={
                'path': 'app/views.py',
                'start_line': 11,
                'start_side': 'RIGHT',
                'line': 13,
                'side': 'RIGHT',
                'in_diff': True,
            },
        )
        comment = render.review_payload(review_of(ranged), REVIEW_RUN, 'all')['comments'][0]
        self.assertEqual((comment['start_line'], comment['line']), (11, 13))


class ChangeBodyTests(unittest.TestCase):
    def test_refers_to_the_runs_issue_without_closing_it(self) -> None:
        url = 'https://github.com/example/project/issues/12'
        body = render.change_body(CHANGE, [FINDING], RUN, issue=url)
        self.assertIn(f'\nRefs {url}\n', body)
        self.assertNotIn('Refs', render.change_body(CHANGE, [FINDING], RUN))
        for bad in ('#12', 'https://github.com/example/project/pull/12', 'http://evil/issues/1'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'issue URL'):
                render.change_body(CHANGE, [FINDING], RUN, issue=bad)

    def test_body_sections(self) -> None:
        body = render.change_body(CHANGE, [FINDING], RUN)
        self.assertTrue(body.startswith('Closes 1 high alert by upgrading Pillow.'))
        self.assertIn(
            '- **Pillow 12.0.0 has a fixed vulnerability** (important; dependabot#7)', body
        )
        self.assertIn('| `make test` | pass |  |', body)
        # The signal is the test pack's, which says how it is checked (packs.ChangeTerms).
        self.assertIn('The example pack checks dependabot#7 1 day after merge', body)
        self.assertIn(
            'Opened by run `20261111-093000-dependency-upgrades`, started by systemd timer '
            '(unattended) at 2026-11-11T09:30:00Z, dependency-upgrades, mason aaaaaaaaaa.',
            body,
        )
        self.assertEqual(embed.extract(body), [])  # the change is read from the store
        self.assertNotIn('factory-1', body)  # the machine stays in the local record

    def test_check_left_to_ci(self) -> None:
        change = make(CHANGE, verified=[{'check': 'make test', 'result': 'ci'}])
        self.assertIn(
            '| `make test` | runs in CI on this PR |  |', render.change_body(change, [FINDING], RUN)
        )

    def test_the_skill_and_mason_versions_are_said(self) -> None:
        versions = {'skill_version': '3.0.0', 'mason_version': '0.2.0'}
        run = make(RUN, produced_by={**RUN['produced_by'], **versions})
        self.assertIn(
            'dependency-upgrades 3.0.0, mason 0.2.0 (aaaaaaaaaa)',
            render.change_body(CHANGE, [FINDING], run),
        )

    def test_uncommitted_automation_is_said(self) -> None:
        run = make(RUN, produced_by={**RUN['produced_by'], 'automation_sha': 'a' * 40 + '-dirty'})
        self.assertIn(
            'mason aaaaaaaaaa with uncommitted changes',
            render.change_body(CHANGE, [FINDING], run),
        )


class PeriodNameTests(unittest.TestCase):
    def test_as_people_say_it(self) -> None:
        for since, until, name in (
            ('2026-11-01T00:00:00Z', '2026-12-01T00:00:00Z', 'November 2026'),
            ('2026-12-01T00:00:00Z', '2027-01-01T00:00:00Z', 'December 2026'),
            ('2026-11-01T00:00:00Z', '2027-01-01T00:00:00Z', '1 November 2026 to 31 December 2026'),
            (
                '2026-11-17T00:00:00Z',
                '2026-12-01T00:00:00Z',
                '17 November 2026 to 30 November 2026',
            ),
            ('2026-11-17T00:00:00Z', '2026-11-18T00:00:00Z', '17 November 2026'),
            (
                '2026-11-17T00:00:00Z',
                '2026-11-30T12:00:00Z',
                '17 November 2026 to 30 November 2026',
            ),
        ):
            with self.subTest(since=since, until=until):
                self.assertEqual(render.period_name({'since': since, 'until': until}), name)


if __name__ == '__main__':
    unittest.main()
