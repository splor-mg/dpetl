"""
Tests for the github module: authentication, repository settings and the
three ways of committing (GitHub API, local repository and clone).
"""
import sys
import base64
import pytest
import requests
import subprocess
from pathlib import Path
from types import SimpleNamespace

from dpetl.load import github, lfs


def mock_response(status_code, json_data=None, raises=False):
    """A minimal stand-in for a requests.Response."""
    def raise_for_status():
        if raises:
            raise requests.exceptions.HTTPError()
    return SimpleNamespace(status_code=status_code, json=lambda: json_data, raise_for_status=raise_for_status)


# get_installation_token -------------------------------------------------------
def test_get_installation_token_missing_dependencies(monkeypatch):
    """ImportError is raised if PyJWT is not installed."""
    monkeypatch.setitem(sys.modules, 'jwt', None)

    with pytest.raises(ImportError, match='GitHub App authentication requires additional dependencies'):
        github.get_installation_token('123', 'key', 'owner')


@pytest.mark.parametrize('installation_id, expected_calls', [
    ('456', [('POST', 'https://api.github.com/app/installations/456/access_tokens')]),
    (None, [
        ('GET', 'https://api.github.com/orgs/owner/installation'),
        ('POST', 'https://api.github.com/app/installations/789/access_tokens'),
    ]),
])
def test_get_installation_token(monkeypatch, installation_id, expected_calls):
    """Without installation_id, it's discovered via GET before requesting the token."""
    import jwt
    monkeypatch.setattr(jwt, 'encode', lambda *a, **k: 'fake_jwt')
    calls = []
    monkeypatch.setattr(github.session, 'get', lambda url, headers: calls.append(('GET', url)) or mock_response(200, {'id': 789}))
    monkeypatch.setattr(github.session, 'post', lambda url, headers: calls.append(('POST', url)) or mock_response(201, {'token': 'fake_token'}))

    token = github.get_installation_token('123', 'key', 'owner', installation_id)

    assert token == 'fake_token'
    assert calls == expected_calls


# get_repo_settings ------------------------------------------------------------
@pytest.mark.parametrize('dpetl_load', [
    {'repo': 'repo'},   # missing owner
    {'owner': 'test', 'repo': 'repo', 'level': 'invalid'},
    {'owner': 'test', 'repo': 'repo', 'visibility': 'invalid'},
    {'owner': 'test', 'repo': 'repo', 'mode': 'invalid'},
])
def test_get_repo_settings_invalid(dpetl_package, dpetl_load):
    """Missing owner, or an invalid level/visibility/mode, exits instead of proceeding."""
    dpetl_package.custom['dpetl_load'] = dpetl_load

    with pytest.raises(SystemExit):
        github.get_repo_settings(dpetl_package)


# repo_exists / create_repo ----------------------------------------------------
@pytest.mark.parametrize(('status_code', 'expected'), [
    (200, True),
    (404, False),
])
def test_repo_exists(monkeypatch, status_code, expected):
    """repo_exists reflects the HTTP status code."""
    monkeypatch.setattr(github.session, 'get', lambda *a, **k: SimpleNamespace(status_code=status_code))

    assert github.repo_exists('token', 'owner', 'repo') is expected


@pytest.mark.parametrize('level, expected_url', [
    ('user', 'https://api.github.com/user/repos'),
    ('orgs', 'https://api.github.com/orgs/owner/repos'),
])
def test_create_repo(monkeypatch, level, expected_url):
    """create_repo sends the right payload to the right endpoint for each level."""
    captured = {}

    class MockResponse:
        status_code = 201
        ok = True

        def raise_for_status(self):
            pass

        def json(self):
            return {}

    def mock_post(url, json, headers):
        captured['url'] = url
        captured['payload'] = json
        return MockResponse()

    monkeypatch.setattr(github.session, 'post', mock_post)

    github.create_repo('token', 'owner', 'repo', level, 'private')

    assert captured['url'] == expected_url
    assert captured['payload']['name'] == 'repo'
    assert captured['payload']['private'] is True


def test_create_repo_api_error(monkeypatch, caplog):
    """An API error is logged and re-raised, not swallowed."""
    class MockResponse:
        status_code = 422
        ok = False

        def json(self):
            return {'message': 'Validation failed'}

        def raise_for_status(self):
            raise requests.exceptions.HTTPError()

    monkeypatch.setattr(github.session, 'post', lambda *a, **k: MockResponse())

    with pytest.raises(requests.exceptions.HTTPError):
        github.create_repo('token', 'owner', 'repo', 'user', 'private')

    assert "GitHub API error: {'message': 'Validation failed'}" in caplog.text


# get_remote_descriptor / get_local_descriptor / get_deletions -----------------
@pytest.mark.parametrize('response, expected', [
    (mock_response(404), None),
    (mock_response(200, {'content': base64.b64encode(b'{"resources": []}').decode()}), b'{"resources": []}'),
])
def test_get_remote_descriptor(monkeypatch, response, expected):
    """The descriptor content is decoded from the GitHub API, or None when there is none yet."""
    monkeypatch.setattr(github.session, 'get', lambda url, headers: response)

    assert github.get_remote_descriptor('owner', 'repo', 'token') == expected


@pytest.mark.parametrize('returncode, expected', [
    (0, b'{"resources": []}'),
    (128, None),
])
def test_get_local_descriptor(monkeypatch, returncode, expected):
    """'git show' gives the last committed descriptor, or None when there is no previous commit."""
    monkeypatch.setattr(subprocess, 'run', lambda cmd, capture_output=True:
                         SimpleNamespace(returncode=returncode, stdout=b'{"resources": []}'))

    assert github.get_local_descriptor() == expected


@pytest.mark.parametrize('descriptor, deletions', [
    (b'{"resources": [{"path": "old_file.csv"}, {"path": "current_file.csv"}]}', {'old_file.csv'}),
    (None, set()),
])
def test_get_deletions(monkeypatch, descriptor, deletions):
    """
    Resources of the previous descriptor that are not in the new files are
    deleted. Without a previous descriptor (the first load), nothing is.
    """
    monkeypatch.setattr(github, 'get_remote_descriptor', lambda *a, **k: descriptor)
    files = {'current_file.csv': b'', 'datapackage.json': b''}

    assert github.get_deletions('token', files, owner='owner', repo='repo') == deletions


# check_response ---------------------------------------------------------------
def test_check_response_without_json(caplog):
    """An error answer that is not JSON is logged with its text."""
    def json():
        raise ValueError()

    def raise_for_status():
        raise requests.exceptions.HTTPError()

    response = SimpleNamespace(ok=False, status_code=502, text='Bad Gateway', json=json, raise_for_status=raise_for_status)

    with pytest.raises(requests.exceptions.HTTPError):
        github.check_response(response, 'reading branch main')

    assert 'GitHub API error while reading branch main: 502 Bad Gateway' in caplog.text


# commit_remote ----------------------------------------------------------------
def mock_git_api(monkeypatch, tree_sha='base_tree_sha', check_tree_deletion=False, fail_on=None):
    """Mocks the GitHub git-data API sequence commit_remote walks through.
    'fail_on' makes requests to URLs containing it fail like a GitHub error."""
    patch_called = []

    def failed(url):
        return SimpleNamespace(
            ok=False, status_code=422, text='',
            json=lambda: {'message': 'GitHub refused it'},
            raise_for_status=lambda: (_ for _ in ()).throw(requests.exceptions.HTTPError(url)),
        )

    def mock_get(url, headers=None):
        if fail_on and fail_on in url:
            return failed(url)
        if url == 'https://api.github.com/repos/owner/repo':
            data = {'default_branch': 'main'}
        elif '/git/refs/heads/' in url:
            data = {'object': {'sha': 'head_sha'}}
        elif '/git/commits' in url:
            data = {'tree': {'sha': 'base_tree_sha'}}
        else:
            data = {}
        return SimpleNamespace(ok=True, status_code=200, json=lambda: data, raise_for_status=lambda: None)

    def mock_post(url, headers=None, json=None):
        if fail_on and fail_on in url:
            return failed(url)
        if '/git/trees' in url:
            if check_tree_deletion:
                assert any(item.get('sha') is None for item in json.get('tree', []))
            sha = tree_sha
        elif '/git/blobs' in url:
            sha = 'blob_sha'
        else:
            sha = 'new_commit_sha'
        return SimpleNamespace(ok=True, status_code=201, json=lambda: {'sha': sha}, raise_for_status=lambda: None)

    def mock_patch(url, headers=None, json=None):
        patch_called.append(True)
        if fail_on == 'patch':
            return failed(url)
        return SimpleNamespace(ok=True, status_code=200, raise_for_status=lambda: None)

    monkeypatch.setattr(github.session, 'get', mock_get)
    monkeypatch.setattr(github.session, 'post', mock_post)
    monkeypatch.setattr(github.session, 'patch', mock_patch)
    return patch_called


def test_commit_remote(monkeypatch):
    """commit_remote creates one blob per file and pushes a commit."""
    files = {'a.txt': b'x', 'b.csv': b'y'}
    patch_called = mock_git_api(monkeypatch, tree_sha='new_tree_sha')

    github.commit_remote('token', files, set(), owner='owner', repo='repo')

    assert patch_called == [True]


@pytest.mark.parametrize('fail_on, action', [
    ('/git/blobs', 'uploading big.csv (0.0 MB)'),
    ('patch', 'updating branch main'),
])
def test_commit_remote_reports_github_errors(monkeypatch, caplog, fail_on, action):
    """A refused request stops the commit and logs GitHub's message with the failed step."""
    mock_git_api(monkeypatch, tree_sha='new_tree_sha', fail_on=fail_on)

    with pytest.raises(requests.exceptions.HTTPError):
        github.commit_remote('token', {'big.csv': b'x'}, set(), owner='owner', repo='repo')

    assert f'GitHub API error while {action}: 422 GitHub refused it' in caplog.text
    assert 'Successfully committed' not in caplog.text


def test_commit_remote_with_deletions(monkeypatch):
    """Deleted files show up in the new tree with sha=None."""
    files = {'new_file.csv': b'x'}
    patch_called = mock_git_api(monkeypatch, tree_sha='new_tree_sha', check_tree_deletion=True)

    github.commit_remote('token', files, {'old_file.csv'}, owner='owner', repo='repo')

    assert patch_called == [True]


def test_commit_remote_no_changes(monkeypatch):
    """When the new tree matches the base tree, no commit is pushed."""
    files = {'a.txt': b'x'}
    patch_called = mock_git_api(monkeypatch, tree_sha='base_tree_sha')

    github.commit_remote('token', files, set(), owner='owner', repo='repo')

    assert patch_called == []


def test_session_retries_rate_limit_and_server_errors():
    """The shared session retries rate limits and server errors, including POST and PATCH."""
    retry = github.session.get_adapter('https://api.github.com').max_retries

    assert retry.total == 5
    assert retry.is_retry('POST', 403)
    assert retry.is_retry('PATCH', 502)
    assert not retry.is_retry('GET', 404)


# commit_local -----------------------------------------------------------------
@pytest.mark.parametrize(('files', 'has_changes', 'expected_commands'), [
    ({'f1.txt': b'x'}, True, 4),
    ({}, False, 2),
])
def test_commit_local(monkeypatch, files, has_changes, expected_commands):
    """commit_local stages, diffs, and only commits+pushes when there are changes."""
    commands = []

    def mock_run(cmd, check=False, capture_output=False, **kwargs):
        commands.append(cmd)
        returncode = 0
        if cmd == ['git', 'diff', '--cached', '--quiet']:
            returncode = 1 if has_changes else 0
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(subprocess, 'run', mock_run)
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, **k: 'abc1234\n')

    github.commit_local(files)

    assert len(commands) == expected_commands
    assert commands[0][0:3] == ['git', 'add', '-f']
    assert commands[1] == ['git', 'diff', '--cached', '--quiet']
    if has_changes:
        assert commands[2][0:3] == ['git', 'commit', '-m']
        assert commands[3] == ['git', 'push']


def test_commit_local_with_deletions(monkeypatch):
    """Deleted resources are removed from git before the new files are staged."""
    commands = []

    def mock_run(cmd, check=False, capture_output=False, **kwargs):
        commands.append(cmd)
        returncode = 1 if cmd == ['git', 'diff', '--cached', '--quiet'] else 0
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(subprocess, 'run', mock_run)
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, **k: 'abc1234\n')

    github.commit_local({'new_file.csv': b'x'}, {'old_file.csv'})

    assert ['git', 'rm', '-f', '--ignore-unmatch', 'old_file.csv'] in commands
    assert ['git', 'add', '-f', 'new_file.csv'] in commands
    assert any(cmd[0:3] == ['git', 'commit', '-m'] for cmd in commands)
    assert ['git', 'push'] in commands


def test_commit_local_with_lfs(monkeypatch, tmp_path):
    """LFS files are committed as pointers, keeping the data in the working tree."""
    def git(*args, cwd=tmp_path / 'work'):
        return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout

    git('init', '--bare', '-b', 'main', str(tmp_path / 'remote.git'), cwd=tmp_path)
    git('clone', str(tmp_path / 'remote.git'), 'work', cwd=tmp_path)
    git('config', 'user.email', 'test@example.com')
    git('config', 'user.name', 'test')

    work = tmp_path / 'work'
    (work / 'data').mkdir()
    (work / 'data' / 'big.csv.gz').write_bytes(b'big data')
    (work / 'datapackage.json').write_text('{}')
    monkeypatch.chdir(work)

    files = {
        'data/big.csv.gz': lfs.pointer(b'big data')[2],
        'datapackage.json': b'{}',
    }
    github.commit_local(files, lfs_paths=['data/big.csv.gz'])

    assert git('show', 'main:data/big.csv.gz', cwd=tmp_path / 'remote.git') == lfs.pointer(b'big data')[2].decode()
    assert (work / 'data' / 'big.csv.gz').read_bytes() == b'big data'


# commit_clone -----------------------------------------------------------------
def mock_clone(monkeypatch, commit_error=False, changes=True):
    """Mocks git and the GitHub API calls commit_clone makes, tracking them."""
    commands = []
    api = []

    def mock_run(cmd, **kwargs):
        commands.append(cmd)
        if cmd[0:2] == ['git', 'clone']:
            (Path(cmd[-1]) / '.git').mkdir()
            api.append(('clone_env', kwargs['env'].get('GIT_LFS_SKIP_SMUDGE'), None))
        returncode = 1 if changes and cmd == ['git', 'diff', '--cached', '--quiet'] else 0
        return SimpleNamespace(returncode=returncode)

    def mock_post(url, headers=None, json=None):
        api.append(('post', url, json))
        if commit_error:
            raise requests.exceptions.HTTPError()
        return SimpleNamespace(ok=True, json=lambda: {'sha': 'new_commit_sha'}, raise_for_status=lambda: None)

    monkeypatch.setattr(subprocess, 'run', mock_run)
    monkeypatch.setattr(subprocess, 'check_output', lambda cmd, **k: 'tree_sha\nhead_sha\nmain\n')
    monkeypatch.setattr(github.session, 'post', mock_post)
    monkeypatch.setattr(github.session, 'patch', lambda url, headers=None, json=None:
                        api.append(('patch', url, json)) or SimpleNamespace(ok=True, raise_for_status=lambda: None))
    monkeypatch.setattr(github.session, 'delete', lambda url, headers=None: api.append(('delete', url, None)))
    return commands, api


def test_commit_clone(monkeypatch):
    """Files are pushed to a temporary branch, committed with the API, and the branch is deleted."""
    commands, api = mock_clone(monkeypatch)

    github.commit_clone('secret', {'data/a.csv': b'x'}, {'old.csv'}, owner='owner', repo='repo')

    url = 'https://api.github.com/repos/owner/repo'
    assert commands[0][0:5] == ['git', 'clone', '--depth', '1', 'https://github.com/owner/repo.git']
    assert ['git', 'rm', '-f', '--ignore-unmatch', 'old.csv'] in commands
    assert ['git', 'push', '--force', 'origin', 'HEAD:refs/heads/dpetl-upload'] in commands
    assert not any('secret' in ' '.join(cmd) for cmd in commands)
    assert not any(cmd[0:2] == ['git', 'lfs'] for cmd in commands)
    assert api[0] == ('clone_env', '1', None)
    assert api[1][1] == f'{url}/git/commits'
    assert api[1][2]['tree'] == 'tree_sha' and api[1][2]['parents'] == ['head_sha']
    assert api[2] == ('patch', f'{url}/git/refs/heads/main', {'sha': 'new_commit_sha'})
    assert api[3] == ('delete', f'{url}/git/refs/heads/dpetl-upload', None)


def test_commit_clone_no_changes(monkeypatch, caplog):
    """Without changes in the clone, nothing is committed or pushed."""
    caplog.set_level('INFO')
    commands, api = mock_clone(monkeypatch, changes=False)

    github.commit_clone('secret', {'data/a.csv': b'x'}, set(), owner='owner', repo='repo')

    assert 'No changes to commit.' in caplog.text
    assert not any(cmd[0:2] == ['git', 'commit'] for cmd in commands)
    assert api == [('clone_env', '1', None)]


def test_commit_clone_sends_large_files_with_lfs(monkeypatch):
    """Files over 100 MB are tracked with Git LFS before being added."""
    commands, api = mock_clone(monkeypatch)
    large = b'x' * (100 * 1024 * 1024 + 1)

    github.commit_clone('secret', {'data/big.csv.gz': large, 'small.csv': b'x'}, set(), owner='owner', repo='repo')

    track = commands.index(['git', 'lfs', 'track', 'data/big.csv.gz'])
    assert ['git', 'lfs', 'install', '--local'] in commands
    assert commands.index(['git', 'add', '.gitattributes']) > track
    assert commands.index(['git', 'add', '-f', 'data/big.csv.gz', 'small.csv']) > track


def test_commit_clone_deletes_branch_on_error(monkeypatch):
    """The temporary branch is deleted even when the commit fails."""
    commands, api = mock_clone(monkeypatch, commit_error=True)

    with pytest.raises(requests.exceptions.HTTPError):
        github.commit_clone('secret', {'data/a.csv': b'x'}, set(), owner='owner', repo='repo')

    assert api[-1] == ('delete', 'https://api.github.com/repos/owner/repo/git/refs/heads/dpetl-upload', None)
