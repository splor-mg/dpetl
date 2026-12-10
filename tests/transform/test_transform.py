"""
Tests for the transform module: transforming every resource of a package.
"""
import json
import pytest

from dpetl.transform import transform


@pytest.fixture(autouse=True)
def anonymize_secret_key(monkeypatch):
    """The 'anonymized' resource has an aes_siv field, which needs a secret key."""
    monkeypatch.setenv('ANONYMIZE_SECRET_KEY', '0123456789abcdef0123456789abcdef')


def track_steps(monkeypatch, valid=True):
    """Skips validation and replaces the writing steps with fakes that record their calls."""
    calls = []
    monkeypatch.setattr('dpetl.transform.transform.validate.validate_datapackage', lambda *a, **k: None)
    monkeypatch.setattr('dpetl.transform.transform.validate.check_resource', lambda *a, **k: valid)
    monkeypatch.setattr('dpetl.transform.transform.validate.validate_resources', lambda *a, **k: None)
    for step in ['write_files', 'update_metadata', 'build_datapackage']:
        monkeypatch.setattr(
            f'dpetl.transform.transform.datapackage.{step}',
            lambda *a, step=step, **k: calls.append(step),
        )
    return calls


def test_transform_package(dpetl_package, scoped_package, package_dir):
    """
    Every property of the fields is applied (target, replace, join with a
    descriptor and compute), and each resource is saved to data/<resource>.csv
    and described in datapackage.json.
    """
    package = scoped_package(dpetl_package, 'renamed', 'replaced', 'orders', 'computed')
    package.metadata_descriptor_path = str(package_dir / 'datapackage.yaml')

    transform.transform_package(package)

    descriptor = json.loads((package_dir / 'datapackage.json').read_text())
    resources = {resource['name']: resource for resource in descriptor['resources']}
    assert [resource['path'] for resource in resources.values()] == [
        'data/renamed.csv', 'data/replaced.csv', 'data/orders.csv', 'data/computed.csv',
    ]
    assert (package_dir / 'data/renamed.csv').read_text().splitlines()[0] == 'new_col1'
    assert (package_dir / 'data/replaced.csv').read_text().splitlines() == [
        'code,status,tag',
        '1112,started,a_b',
        '23,NOT STARTED,c',
    ]
    assert (package_dir / 'data/orders.csv').read_text().splitlines() == [
        'year,store_id,store_code,store_name,amount',
        '2024,2,MAL,Mall,10',
        '2023,1,OLD,Old Downtown,20',
        '2024,1,DTN,Downtown,30',
    ]
    assert [field.get('title') for field in resources['orders']['schema']['fields']] == [
        None, None, 'Store code', 'Store name', None,
    ]
    assert (package_dir / 'data/computed.csv').read_text().splitlines()[:2] == [
        'category_id,item_id,sku,category_int,amount',
        '91,3,9103,91,10',
    ]


def test_transform_package_skips_disabled_resource(dpetl_package, scoped_package, monkeypatch):
    """A resource with `dpetl_transform: false` is left as it is."""
    calls = track_steps(monkeypatch)

    transform.transform_package(scoped_package(dpetl_package, 'stores'))

    assert calls == ['build_datapackage']


def test_transform_package_stops_on_invalid_resource(dpetl_package, scoped_package, monkeypatch):
    """The loop stops right after the first resource that fails validation."""
    calls = track_steps(monkeypatch, valid=False)

    transform.transform_package(scoped_package(dpetl_package, 'basic', 'renamed'))

    assert calls == ['write_files', 'update_metadata', 'build_datapackage']


def test_transform_package_runs_cli(dpetl_package, scoped_package, monkeypatch):
    """When dpetl_transform.cli is set, its commands run for that resource."""
    track_steps(monkeypatch)
    calls = []
    monkeypatch.setattr(
        'dpetl.transform.transform.command.check_cli_commands',
        lambda resource, table, **k: calls.append(resource.name),
    )

    transform.transform_package(scoped_package(dpetl_package, 'basic', 'cli_resource'))

    assert calls == ['cli_resource']
