"""AutoFactory #488: exercise the actual read-only workflow script with fixtures."""
import base64
import copy
from pathlib import Path
import re
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
CALLER = ROOT / '.github/workflows/dependabot-lane.yml'


class DependabotLaneCallerTests(unittest.TestCase):
    def setUp(self):
        self.workflow = CALLER.read_text(encoding='utf-8')
        code = self.workflow.split("          python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0]
        self.namespace = {'__name__': 'offline_fixture'}
        exec(compile(textwrap.dedent(code), str(CALLER), 'exec'), self.namespace)
        self.repo = self.namespace['REPO']
        self.factory = self.namespace['FACTORY']
        self.main = 'a' * 40
        self.head = 'b' * 40
        self.tag = 'c' * 40
        bot = {'login': 'dependabot[bot]', 'id': 49699333, 'type': 'Bot'}
        repo = {'full_name': self.repo}
        run = dict(id=99, workflow_id=42, name='Validate', event='pull_request', status='completed',
                   conclusion='success', repository=repo, head_repository=repo, actor=bot,
                   head_sha=self.head, pull_requests=[{'number': 7, 'head': {'sha': self.head}}])
        self.event = {'action': 'completed', 'workflow_run': copy.deepcopy(run)}
        root = f'https://api.github.com/repos/{self.factory}'
        self.responses = {
            f'repos/{self.repo}/git/ref/heads/main': {'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': self.main}},
            f'repos/{self.repo}/contents/datos.yml?ref={self.main}': self.blob('{"phase":"construccion"}'),
            f'repos/{self.factory}/issues/767': {'number': 767, 'state': 'closed', 'url': root + '/issues/767',
                'repository_url': root, 'user': {'login': 'pl0n3r'},
                'body': '<!-- factory-unattended-kill-switch {"version":1,"state":"RUNNING","owner":"pl0n3r"} -->'},
            f'repos/{self.factory}/git/ref/tags/v1': {'ref': 'refs/tags/v1', 'object': {'type': 'commit', 'sha': self.tag}},
            f'repos/{self.factory}/rulesets/23958613': {'source': self.factory, 'target': 'tag', 'enforcement': 'active',
                'conditions': {'ref_name': {'include': ['refs/tags/v1'], 'exclude': []}},
                'rules': [{'type': x} for x in ('creation', 'update', 'deletion')]},
            f'repos/{self.factory}/contents/scripts/dependabot_lane.py?ref={self.tag}': self.blob(
                "POST_MERGE_CI = {'pl0n3r/autofactory': ('validate.yml', 'Validate', 'Validate / Pruebas y smoke Chrome')}"),
            f'repos/{self.repo}/actions/runs/99': copy.deepcopy(run),
            f'repos/{self.repo}/actions/workflows/validate.yml': {'id': 42, 'path': '.github/workflows/validate.yml', 'state': 'active'},
            f'repos/{self.repo}/pulls/7': {'number': 7, 'state': 'open', 'draft': False, 'user': bot,
                'head': {'repo': repo, 'sha': self.head}, 'base': {'repo': repo, 'ref': 'main'}},
        }
        for ancestor in self.namespace['ANCESTORS']:
            self.responses[f'repos/{self.factory}/compare/{ancestor}...{self.tag}'] = {
                'merge_base_commit': {'sha': ancestor}, 'behind_by': 0, 'status': 'ahead'}

    @staticmethod
    def blob(content):
        return {'type': 'file', 'encoding': 'base64', 'content': base64.b64encode(content.encode()).decode()}

    def check(self, responses=None, **changes):
        args = dict(get=(self.responses if responses is None else responses).__getitem__,
                    event_name='workflow_run', ref='refs/heads/main', repo=self.repo,
                    event_sha=self.main, event=self.event)
        return self.namespace['verify'](**dict(args, **changes))

    def test_verified_event_and_release_fail_closed(self):
        self.assertEqual(self.check(), (7, self.head, self.tag))
        for changes in ({'repo': 'outsider/AutoFactory'}, {'ref': 'refs/heads/dev'},
                        {'event_name': 'pull_request_target'}, {'event_sha': self.head}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.check(**changes)
        for key, value in (('event', 'push'), ('conclusion', 'failure'), ('head_sha', self.main),
                           ('pull_requests', []), ('pull_requests', self.event['workflow_run']['pull_requests'] * 2),
                           ('actor', {'login': 'dependabot[bot]', 'id': 1, 'type': 'Bot'}),
                           ('head_repository', {'full_name': 'outsider/AutoFactory'})):
            event = copy.deepcopy(self.event)
            event['workflow_run'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check(event=event)
        prefix = f'repos/{self.repo}'
        for path, key, value in (
            (f'{prefix}/actions/runs/99', 'workflow_id', 100),
            (f'{prefix}/actions/runs/99', 'head_sha', self.main),
            (f'{prefix}/pulls/7', 'draft', True),
            (f'{prefix}/pulls/7', 'head', {'repo': {'full_name': self.repo}, 'sha': self.main}),
            (f'{prefix}/contents/datos.yml?ref={self.main}', 'content', self.blob('{"phase":"live"}')['content']),
            (f'{prefix}/contents/datos.yml?ref={self.main}', 'content', self.blob('{"phase":"UNKNOWN"}')['content']),
            (f'repos/{self.factory}/rulesets/23958613', 'enforcement', 'disabled'),
            (f'repos/{self.factory}/issues/767', 'body', self.responses[f'repos/{self.factory}/issues/767']['body'].replace('RUNNING', 'PAUSED')),
        ):
            responses = copy.deepcopy(self.responses)
            responses[path][key] = value
            with self.subTest(path=path, key=key), self.assertRaises(ValueError):
                self.check(responses)
        for path in self.responses:
            responses = dict(self.responses)
            del responses[path]
            with self.subTest(missing=path), self.assertRaises(KeyError):
                self.check(responses)
        self.assertIn('authorized=false', self.workflow)
        self.assertNotIn('authorized=true', self.workflow)

    def test_scoped_permissions_and_sweep(self):
        self.assertEqual(self.check(event_name='schedule', event={}), (0, '', self.tag))
        with self.assertRaises(ValueError):
            self.check(event_name='schedule', ref='refs/heads/other', event={})
        self.assertIn("workflows: ['Validate']", self.workflow)
        self.assertIn("types: [completed]", self.workflow)
        self.assertIn("cron: '29 10 * * *'", self.workflow)
        self.assertNotIn('actions/checkout', self.workflow)
        self.assertNotIn('pull_request_target', self.workflow)
        self.assertIn("'--method', 'GET'", self.workflow)
        jobs = self.workflow.split('\njobs:\n', 1)[1]
        read, write, sweep = re.split(r'\n  (?:dependabot|dependabot-sweep):\n', jobs)
        self.assertIn('permissions:\n  contents: read\n', self.workflow)
        self.assertIn('permissions:\n      contents: read\n      actions: read\n      pull-requests: read\n', read)
        self.assertNotRegex(read, r'(?m)^\s+\w[\w-]*:\s*write(?:-all)?$')
        for job in (write, sweep):
            self.assertIn('needs: verificar_dependabot', job)
            self.assertIn("if: false && needs.verificar_dependabot.outputs.authorized == 'true'", job)
            self.assertIn('uses: pl0n3r/factory/.github/workflows/dependabot.yml@v1', job)
            self.assertIn('permissions:\n      contents: write\n      actions: write\n      checks: read\n      issues: write\n      pull-requests: write\n', job)
        self.assertIn("github.ref == 'refs/heads/main'", sweep)
        self.assertIn('operation: dependabot-sweep', sweep)
        validate = (ROOT / '.github/workflows/validate.yml').read_text(encoding='utf-8')
        self.assertIn('python3 -m unittest -v tests.test_dependabot_lane_caller', validate)


if __name__ == '__main__':
    unittest.main()
