"""
Tests for the command module: running the cli commands of a resource in transform.
"""
import os
import json
import pytest
import subprocess
from frictionless import Resource

from dpetl.transform import command


@pytest.fixture
def resource(dpetl_package):
    """The 'cli_resource' resource, whose cli runs `echo ok`."""
    return dpetl_package.get_resource('cli_resource')


@pytest.fixture
def run(monkeypatch):
    """Replaces subprocess.run, recording the command, its input and its env."""
    calls = []

    def fake_run(cmd, input=None, env=None, check=True, **kwargs):
        calls.append({'cmd': cmd, 'input': input, 'env': env})

    monkeypatch.setattr(subprocess, 'run', fake_run)
    return calls


def test_build_stdin_data(dpetl_package):
    """The table is serialized as CSV only when stdin is on and there is a table."""
    table = dpetl_package.get_resource('computed').to_petl()

    data = command.build_stdin_data(table, True, 'utf-8', ';')

    assert data == b'category_id;item_id;amount\r\n91;3;10\r\n1;12;20\r\n'
    assert command.build_stdin_data(table, False, 'utf-8', ';') is None
    assert command.build_stdin_data(None, True, 'utf-8', ';') is None


def test_check_cli_commands_missing_arguments(resource, run, caplog):
    """No dpetl_transform.cli.arguments logs an error and runs nothing."""
    del resource.custom['dpetl_transform']['cli']['arguments']

    command.check_cli_commands(resource, None, False, 'utf-8', ',')

    assert 'Missing required dpetl_transform.cli.arguments' in caplog.text
    assert run == []


def test_check_cli_commands(resource, run):
    """Every argument runs in order, receiving the table in stdin when it is on."""
    resource.custom['dpetl_transform']['cli']['arguments'].append('echo done')
    data = b'col1\r\nvalue1\r\nvalue2\r\n'

    command.check_cli_commands(resource, resource.to_petl(), True, 'utf-8', ',')

    assert [(call['cmd'], call['input']) for call in run] == [
        (['echo', 'ok'], data),
        (['echo', 'done'], data),
    ]


@pytest.mark.parametrize('exception, expected_log', [
    (subprocess.CalledProcessError(1, 'echo'), 'CLI command failed for resource cli_resource'),
    (FileNotFoundError("No such file: 'echo'"), 'CLI command not found for resource cli_resource'),
])
def test_run_cli_command(resource, monkeypatch, caplog, exception, expected_log):
    """A failing or missing command is logged instead of raised."""
    def fake_run(cmd, **kwargs):
        if exception:
            raise exception
    monkeypatch.setattr(subprocess, 'run', fake_run)

    command.run_cli_command('echo ok', resource, None)

    assert expected_log in caplog.text


@pytest.mark.parametrize('in_package', [True, False])
def test_run_cli_command_omits_env_without_custom(resource, run, in_package):
    """
    Without a custom block, or for a resource outside a package, env is
    omitted so the command inherits the parent environment.
    """
    if in_package:
        resource.package.custom['dpetl_transform'] = {'custom': {}}
    else:
        resource = Resource.from_descriptor({'name': 'standalone', 'path': 'standalone.csv'})

    command.run_cli_command('echo ok', resource, None)

    assert run[0]['env'] is None


@pytest.mark.parametrize('custom', [
    [{'sources': [{'id': 'reports'}]}, {'flows': [{'id': 'purchases'}]}, 'ignored'],
    {'sources': [{'id': 'reports'}], 'flows': [{'id': 'purchases'}]},
])
def test_run_cli_command_injects_custom(resource, run, custom):
    """
    Each key of the custom block (a mapping or a list of one-key maps) becomes
    an environment variable of the command only, with its value as JSON.
    """
    resource.package.custom['dpetl_transform'] = {'custom': custom}

    command.run_cli_command('echo ok', resource, None)

    env = run[0]['env']
    assert json.loads(env['sources']) == [{'id': 'reports'}]
    assert json.loads(env['flows']) == [{'id': 'purchases'}]
    assert 'dpetl_load' not in env
    assert 'sources' not in os.environ
