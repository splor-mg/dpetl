"""
Tests for the datapackage module: output settings, written files and the
metadata of the transformed resources.
"""
import json
import pytest

from dpetl.transform import datapackage

DEFAULTS = {
    'path': 'data',
    'format': 'csv',
    'compression': 'gz',
    'extension': 'csv.gz',
    'encoding': 'utf-8',
    'delimiter': ',',
    'cli': None,
    'pre_process': True,
    'stdin': False,
}


# get_output_settings ----------------------------------------------------------
@pytest.mark.parametrize('dpetl_transform, expected', [
    ({}, {}),
    ({
        'path': 'out', 'format': 'csv', 'encoding': 'latin1', 'delimiter': ';',
        'cli': {'arguments': ['echo ok'], 'pre_process': False, 'stdin': True},
    }, {
        'path': 'out', 'compression': None, 'extension': 'csv', 'encoding': 'latin1', 'delimiter': ';',
        'cli': {'arguments': ['echo ok'], 'pre_process': False, 'stdin': True},
        'pre_process': False, 'stdin': True,
    }),
])
def test_get_output_settings(dpetl_package, dpetl_transform, expected):
    """dpetl_transform properties are used as given, and the missing ones get their defaults."""
    resource = dpetl_package.get_resource('basic')
    resource.custom['dpetl_transform'] = dpetl_transform

    assert datapackage.get_output_settings(resource) == {**DEFAULTS, **expected}


# write_files ------------------------------------------------------------------
@pytest.mark.parametrize('format', ['csv', 'xlsx'])
def test_write_files_formats(dpetl_package, package_dir, format):
    """write_files produces a file for each supported format."""
    resource = dpetl_package.get_resource('basic')

    datapackage.write_files(dpetl_package, resource, resource.to_petl(), 'out', format, format, 'utf-8', ',')

    assert (package_dir / f'out/basic.{format}').exists()


def test_write_files_unsupported_format(dpetl_package):
    """An unrecognized format raises ValueError instead of writing anything."""
    resource = dpetl_package.get_resource('basic')

    with pytest.raises(ValueError, match='Unsupported format'):
        datapackage.write_files(
            dpetl_package, resource, resource.to_petl(),
            'out', 'unsupported', 'unsupported', 'utf-8', ',',
        )


# update_metadata --------------------------------------------------------------
def test_update_metadata(dpetl_package, monkeypatch):
    """Without 'cli', the file properties are built from the given settings."""
    resource = dpetl_package.get_resource('basic')
    monkeypatch.setattr(resource, 'infer', lambda *a, **k: None)

    datapackage.update_metadata(resource, 'processed', 'csv', 'gz', 'csv.gz', 'utf-8', ',', cli=None)

    assert resource.path == 'processed/basic.csv.gz'
    assert (resource.format, resource.compression, resource.mediatype) == ('csv', 'gz', 'text/csv')


def test_update_metadata_builds_anonymize_constraints(dpetl_package, monkeypatch):
    """Anonymized fields get a pattern matching their values, and lose the dpetl properties."""
    resource = dpetl_package.get_resource('anonymized')
    monkeypatch.setattr(resource, 'infer', lambda *a, **k: None)

    datapackage.update_metadata(resource, 'processed', 'csv', None, 'csv', 'utf-8', ',', cli=None)

    field = resource.schema.get_field('col1')
    assert field.constraints == {'pattern': '^[0-9a-f]{16}$'}
    assert 'anonymize' not in field.custom


def test_update_metadata_with_cli(dpetl_package):
    """
    With 'cli', the resource describes the file written by the command
    (data/cli/cli_resource.csv): known fields are kept as they are and only
    new columns are inferred.
    """
    resource = dpetl_package.get_resource('cli_resource')

    datapackage.update_metadata(
        resource, 'data', 'csv', None, 'csv', 'utf-8', ',', cli={'path': 'data/cli'},
    )

    assert (resource.path, resource.format) == ('data/cli/cli_resource.csv', 'csv')
    assert [(field.name, field.type, field.title) for field in resource.schema.fields] == [
        ('col1', 'string', 'Column 1'),
        ('col2', 'integer', None),
    ]


def test_update_metadata_with_cli_non_table_falls_back_to_format(dpetl_package):
    """
    When the file written by the command isn't recognized as tabular, it's read
    with the configured format.
    """
    resource = dpetl_package.get_resource('cli_resource')

    datapackage.update_metadata(
        resource, 'data', 'csv', None, 'csv', 'utf-8', ',', cli={'path': 'data/cli_log'},
    )

    assert (resource.path, resource.format) == ('data/cli_log/cli_resource.log', 'csv')


# build_datapackage ------------------------------------------------------------
def test_build_datapackage(dpetl_package, package_dir):
    """build_datapackage writes a JSON file with the same stem as the descriptor, with updated_at."""
    dpetl_package.metadata_descriptor_path = str(package_dir / 'other.yaml')

    datapackage.build_datapackage(dpetl_package)

    descriptor = json.loads((package_dir / 'other.json').read_text())
    assert descriptor['name'] == 'test_datapackage'
    assert 'updated_at' in descriptor
