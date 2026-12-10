"""
Tests for the load module: publishing a package to GitHub or Postgres.
"""
import json
import pytest
from pathlib import Path

from dpetl.load import lfs, load


def mock_github(monkeypatch, repo_exists=True, deletions=None):
    """Mocks every github.* boundary call load_package makes, tracking which ran."""
    calls = []
    monkeypatch.setenv('GH_TOKEN', 'fake')
    monkeypatch.setattr('dpetl.load.load._get_token', lambda *a: 'fake_token')
    monkeypatch.setattr('dpetl.load.load.validate.validate_datapackage', lambda *a, **k: calls.append('validate'))
    monkeypatch.setattr('dpetl.load.load.github.repo_exists', lambda *a, **k: calls.append('repo_exists') or repo_exists)
    monkeypatch.setattr('dpetl.load.load.github.create_repo', lambda *a, **k: calls.append('create_repo'))
    monkeypatch.setattr('dpetl.load.load.github.get_deletions', lambda *a, **k: calls.append('get_deletions') or (deletions or set()))
    monkeypatch.setattr('dpetl.load.load.github.commit_remote', lambda *a, **k: calls.append('commit_remote'))
    monkeypatch.setattr('dpetl.load.load.github.commit_local', lambda *a, **k: calls.append('commit_local'))
    monkeypatch.setattr('dpetl.load.load.github.commit_clone', lambda *a, **k: calls.append('commit_clone'))
    return calls


# load_package -----------------------------------------------------------------
def test_load_package_repo_creation(monkeypatch, dpetl_package, scoped_package):
    """When the repo doesn't exist yet, it's created before committing."""
    calls = mock_github(monkeypatch, repo_exists=False)
    package = scoped_package(dpetl_package, 'basic')

    load.load_package(package)

    assert calls == ['repo_exists', 'create_repo', 'validate', 'get_deletions', 'commit_remote']


def test_load_package_strips_dpetl_properties(monkeypatch, dpetl_package, scoped_package):
    """dpetl_* settings (including dpetl_linktable) are not published in datapackage.json."""
    mock_github(monkeypatch)
    committed = {}
    monkeypatch.setattr(
        'dpetl.load.load.github.commit_remote',
        lambda token, files, *a, **k: committed.update(files)
    )
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_linktable'] = {'resource_list': ['basic']}

    load.load_package(package)

    descriptor = json.loads(committed['datapackage.json'])
    assert not [key for key in descriptor if key.startswith('dpetl_')]
    assert not [
        key for resource in descriptor['resources']
        for key in resource if key.startswith('dpetl_')
    ]


def test_load_package_to_postgres(monkeypatch, dpetl_package, scoped_package):
    """With target postgres, data goes to the database and only the descriptor is committed."""
    mock_github(monkeypatch)
    committed = {}
    monkeypatch.setattr(
        'dpetl.load.load.github.commit_remote',
        lambda token, files, *a, **k: committed.update(files)
    )
    loaded = []
    table = {
        'name': 'basic',
        'path': 'postgresql://host:5432/db',
        'dialect': {'sql': {'table': 'basic', 'namespace': 'customers'}},
    }
    monkeypatch.setattr(
        'dpetl.load.load.postgres.load_tables',
        lambda package, schema: loaded.append((package.resource_names, schema)) or [table]
    )
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_load'].update({'target': 'postgres', 'schema': 'customers'})

    load.load_package(package)

    assert loaded == [(['basic'], 'customers')]
    assert list(committed) == ['datapackage.json']

    descriptor = json.loads(committed['datapackage.json'])
    assert descriptor['resources'] == [table]
    assert not [key for key in descriptor if key.startswith('dpetl_')]


def test_load_package_with_lfs(monkeypatch, dpetl_package, scoped_package):
    """With lfs, matching data files are uploaded and committed as pointers."""
    mock_github(monkeypatch)
    committed = {}
    monkeypatch.setattr(
        'dpetl.load.load.github.commit_remote',
        lambda token, files, *a, **k: committed.update(files)
    )
    uploads = []
    monkeypatch.setattr(lfs, 'get_gitattributes', lambda *a, **k: '')
    monkeypatch.setattr(lfs, 'upload', lambda objects, endpoint, auth: uploads.append((list(objects), endpoint)))
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_load']['lfs'] = {'threshold': 0}
    [path] = [resource.path for resource in package.resources]
    content = (Path(package.basepath) / path).read_bytes()

    load.load_package(package)

    assert uploads == [([path], 'https://github.com/test_owner/test_repo.git/info/lfs')]
    assert committed[path] == lfs.pointer(content)[2]
    assert f'{path} filter=lfs'.encode() in committed['.gitattributes']
    assert 'lfs' not in json.loads(committed['datapackage.json']).get('dpetl_load', {})


def test_load_package_local_commit(monkeypatch, dpetl_package, scoped_package):
    """When 'repo' isn't set, files are committed locally instead of to GitHub."""
    calls = mock_github(monkeypatch)
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_load'] = {'owner': 'test'}

    load.load_package(package)

    assert 'validate' in calls
    assert 'commit_local' in calls


def test_load_package_git_mode(monkeypatch, dpetl_package, scoped_package):
    """With mode 'git', files are pushed through a clone instead of the GitHub API."""
    calls = mock_github(monkeypatch)
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_load']['mode'] = 'git'

    load.load_package(package)

    assert 'commit_clone' in calls
    assert 'commit_remote' not in calls


@pytest.mark.parametrize('dpetl_load, checked', [
    ({'owner': 'test', 'repo': 'repo'}, True),
    ({'owner': 'test', 'repo': 'repo', 'mode': 'git'}, False),
])
def test_load_package_size_check_skipped_in_git_mode(
    monkeypatch, dpetl_package, scoped_package, dpetl_load, checked,
):
    """Git mode sends large files with git lfs itself, so the 100 MB check is skipped."""
    calls = mock_github(monkeypatch)
    monkeypatch.setattr('dpetl.load.load.lfs.check_size', lambda *a: calls.append('check_size'))
    package = scoped_package(dpetl_package, 'basic')
    package.custom['dpetl_load'] = dpetl_load

    load.load_package(package)

    assert ('check_size' in calls) is checked


def test_load_package_skips_disabled_resource(monkeypatch, dpetl_package, scoped_package):
    """A resource with `dpetl_load: false` is not sent and leaves the descriptor."""
    mock_github(monkeypatch)
    sent = {}
    monkeypatch.setattr(
        'dpetl.load.load.github.commit_remote',
        lambda token, files, *a, **k: sent.update(files),
    )
    package = scoped_package(dpetl_package, 'basic', 'renamed')
    package.get_resource('renamed').custom['dpetl_load'] = False

    load.load_package(package)

    assert [resource.name for resource in package.resources] == ['basic']
    assert set(sent) == {package.get_resource('basic').path, 'datapackage.json'}


@pytest.mark.parametrize('dpetl_load, missing_field', [
    (None, 'GH_TOKEN'),
    ({'owner': 'test', 'repo': 'repo', 'mode': 'invalid'}, 'mode'),
])
def test_load_package_validation_errors(monkeypatch, dpetl_package, dpetl_load, missing_field):
    """Missing/invalid dpetl_load configuration exits instead of proceeding."""
    if missing_field == 'GH_TOKEN':
        monkeypatch.delenv('GH_TOKEN', raising=False)
        del dpetl_package.custom['dpetl_load']
    else:
        monkeypatch.setenv('GH_TOKEN', 'fake')
        dpetl_package.custom['dpetl_load'] = dpetl_load

    with pytest.raises(SystemExit):
        load.load_package(dpetl_package)


# get_target_settings ----------------------------------------------------------
@pytest.mark.parametrize('dpetl_load, expected', [
    ({}, {'target': 'github', 'schema': 'test_datapackage'}),
    ({'target': 'postgres', 'schema': 'sales_data'}, {'target': 'postgres', 'schema': 'sales_data'}),
])
def test_get_target_settings(dpetl_package, dpetl_load, expected):
    """target defaults to github and schema defaults to the package name."""
    dpetl_package.custom['dpetl_load'] = dpetl_load

    assert load.get_target_settings(dpetl_package) == expected


def test_get_target_settings_invalid_target(dpetl_package, caplog):
    """An unknown target exits instead of loading somewhere unexpected."""
    dpetl_package.custom['dpetl_load'] = {'target': 'mysql'}

    with pytest.raises(SystemExit):
        load.get_target_settings(dpetl_package)

    assert 'Field "target" in "dpetl_load" must be one of: github, postgres.' in caplog.text


# _get_token -------------------------------------------------------------------
@pytest.mark.parametrize('env, token', [
    ({'GH_APP_ID': '123', 'GH_APP_PRIVATE_KEY': 'key', 'GH_TOKEN': 'token'}, 'app_token'),
    ({'GH_TOKEN': 'token'}, 'token'),
    ({}, None),
])
def test_get_token(monkeypatch, env, token):
    """A GitHub App takes priority over GH_TOKEN, and no credentials at all exits."""
    for name in ['GH_APP_ID', 'GH_APP_PRIVATE_KEY', 'GH_TOKEN']:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('dpetl.load.github.get_installation_token', lambda *a, **k: 'app_token')

    if token:
        assert load._get_token('owner') == token
    else:
        with pytest.raises(SystemExit):
            load._get_token('owner')
