"""What mason reads back from GitHub about a workflow's pull requests (`collect.py`), with `gh`
stood in for: the pull requests a workflow opened, and what its open ones already address."""

import json
import unittest
from unittest import mock

from artifacts import api, collect, embed, posts

REPO = 'owner/app'
RUN_ID = '20261111-093000-example-report'


def finding(id: str, fingerprint: str) -> dict:
    return {'schema': 'finding/2', 'id': id, 'fingerprint': fingerprint}


def change(*ids: str) -> dict:
    return {'schema': 'change/2', 'findings': list(ids)}


def listing(prs: list[dict]):
    return mock.patch.object(collect, 'gh', lambda *args: json.dumps(prs))


class WorkflowPrTests(unittest.TestCase):
    def test_by_branch_or_by_the_result_it_was_published_from(self) -> None:
        line = posts.reference('example-report', 'pr-1', RUN_ID)
        listed = [
            {'headRefName': 'example-report-20261111-093000', 'body': 'x', 'comments': []},
            {'headRefName': 'renamed-by-hand', 'body': f'Report\n\n{line}', 'comments': []},
            {'headRefName': 'someone-else', 'body': 'Unrelated', 'comments': []},
            {'headRefName': 'example-reporter-1', 'body': 'a longer name', 'comments': []},
        ]
        with listing(listed):
            found = collect.workflow_prs(REPO, 'example-report')
        self.assertEqual(
            [pr['headRefName'] for pr in found], [p['headRefName'] for p in listed[:2]]
        )
        self.assertTrue(
            all('artifacts' in pr and pr['workflow'] == 'example-report' for pr in found)
        )
        self.assertIs(api.workflow_prs, collect.workflow_prs)

    def test_several_workflows_at_once(self) -> None:
        listed = [
            {'headRefName': 'example-report-1', 'body': '', 'comments': []},
            {'headRefName': 'example-investigation-1', 'body': None, 'comments': None},
        ]
        with listing(listed):
            found = collect.workflow_prs(REPO, ('example-report', 'example-investigation'))
        self.assertEqual(
            [pr['workflow'] for pr in found], ['example-report', 'example-investigation']
        )

    def test_none(self) -> None:
        with listing([]):
            self.assertEqual(collect.workflow_prs(REPO, 'example-report'), [])

    def test_what_open_prs_address(self) -> None:
        addressed = finding('a', 'deps/pip/addressed')
        left_out = finding('b', 'deps/pip/left-out')
        open_body = '\n'.join(embed.embed(x) for x in (change('a'), addressed, left_out))
        merged_body = embed.embed(change('c')) + embed.embed(finding('c', 'deps/pip/merged'))
        listed = [
            {'headRefName': 'example-report-1', 'state': 'OPEN', 'body': open_body, 'comments': []},
            {'headRefName': 'example-report-0', 'state': 'MERGED', 'body': merged_body,
             'comments': []},
        ]  # fmt: skip
        with listing(listed):
            found = collect.in_open_prs(REPO, 'example-report')
        self.assertEqual(found, {'deps/pip/addressed'})  # not the one left out, nor merged


if __name__ == '__main__':
    unittest.main()
