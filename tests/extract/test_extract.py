"""
Tests for the extract module. Dispatching each resource to the extractor of
its mode is checked by the extract test of test_cli.py.
"""
import pytest

from dpetl.extract import extract

EXTRACTORS = {
    'email': 'dpetl.extract.email.email_connection',
    'api': 'dpetl.extract.api.check_multipart_files',
    'cli': 'dpetl.extract.command.check_cli_commands',
    'sql': 'dpetl.extract.sql.extract_sql',
    'sharepoint': 'dpetl.extract.sharepoint.extract_sharepoint',
}


def track_extractors(monkeypatch):
    """Replaces every extractor with a fake that records the extracted resources."""
    calls = []
    for mode, path in EXTRACTORS.items():
        monkeypatch.setattr(
            path,
            lambda resource, mode=mode, **k: calls.append((mode, resource.name)),
        )
    return calls


def test_extract_package_missing_mode(dpetl_package, scoped_package, monkeypatch, caplog):
    """A resource without dpetl_extract.mode stops the extraction."""
    calls = track_extractors(monkeypatch)
    package = scoped_package(dpetl_package, 'customers', 'products')
    package.get_resource('customers').custom['dpetl_extract'] = {}

    extract.extract_package(package, no_validate=True)

    assert 'Missing required dpetl_extract.mode' in caplog.text
    assert calls == []


@pytest.mark.parametrize('valid, sleeps', [
    (True, [2]),
    (False, []),
])
def test_extract_package_delay_and_validation(dpetl_package, scoped_package, monkeypatch, valid, sleeps):
    """
    time.sleep(delay) only runs after a resource that passes validation; the
    loop breaks immediately (before sleeping) once validation fails.
    """
    track_extractors(monkeypatch)
    calls = []
    monkeypatch.setattr('dpetl.extract.extract.time.sleep', calls.append)
    monkeypatch.setattr('dpetl.extract.extract.validate.check_resource', lambda *a, **k: valid)
    monkeypatch.setattr('dpetl.extract.extract.validate.validate_resources', lambda *a, **k: None)

    extract.extract_package(scoped_package(dpetl_package, 'products'), delay=2)

    assert calls == sleeps
