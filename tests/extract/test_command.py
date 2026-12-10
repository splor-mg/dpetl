"""
Tests for the command module: running the shell commands of a resource.
"""
import pytest
import logging
import subprocess

from dpetl.extract import command


def test_check_cli_commands_missing_arguments(dpetl_package, caplog):
    """check_cli_commands logs an error when arguments are missing."""
    resource = dpetl_package.get_resource('listing')
    del resource.custom['dpetl_extract']['arguments']

    command.check_cli_commands(resource)

    assert 'Missing required dpetl_extract.arguments' in caplog.text


def test_check_cli_commands_runs_each_argument(dpetl_package, monkeypatch, caplog):
    """check_cli_commands runs every configured argument, in order."""
    caplog.set_level(logging.DEBUG)
    commands = []
    monkeypatch.setattr(subprocess, 'run', lambda cmd, **k: commands.append(cmd))

    command.check_cli_commands(dpetl_package.get_resource('listing'))

    assert commands == [['echo', 'hello'], ['ls', '-l']]
    assert 'CLI command failed' not in caplog.text


@pytest.mark.parametrize('exception, expected_log', [
    (subprocess.CalledProcessError(1, 'false'), 'CLI command failed for resource listing:'),
    (FileNotFoundError("No such file: 'nonexistent'"), "CLI command not found for resource listing: No such file: 'nonexistent'"),
])
def test_run_cli_command_errors(dpetl_package, monkeypatch, caplog, exception, expected_log):
    """run_cli_command logs a failed or missing command instead of letting it propagate."""
    def fake_run(cmd, check=True):
        raise exception
    monkeypatch.setattr(subprocess, 'run', fake_run)

    command.run_cli_command('cmd', dpetl_package.get_resource('listing'))

    assert expected_log in caplog.text
