"""
Tests for the sharepoint module: downloading a file through Microsoft Graph.
"""
import pytest
import requests
from types import SimpleNamespace

from dpetl.extract import sharepoint


class FakeResponse(SimpleNamespace):
    def raise_for_status(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeSession:
    """Answers Graph requests and records the requested URLs."""
    def __init__(self):
        self.headers = {}
        self.urls = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return FakeResponse(
            json=lambda: {
                'id': 'site-id',
                'value': [{'name': 'Documents', 'id': 'drive-id'}],
            },
            iter_content=lambda chunk_size: iter([b'content']),
        )


@pytest.fixture
def graph(monkeypatch):
    """Fake Microsoft Graph with credentials set in the environment."""
    for name in ['TENANT_ID', 'CLIENT_ID', 'CLIENT_SECRET']:
        monkeypatch.setenv(name, 'x')
    session = FakeSession()
    monkeypatch.setattr(requests, 'Session', lambda: session)
    monkeypatch.setattr(
        requests,
        'post',
        lambda url, **k: FakeResponse(json=lambda: {'access_token': 'token'}),
    )
    return session


@pytest.fixture
def resource(dpetl_package):
    """The 'spreadsheet' resource, downloaded from a SharePoint site."""
    return dpetl_package.get_resource('spreadsheet')


def test_extract_sharepoint_missing_credentials(resource, package_dir, monkeypatch, caplog):
    """extract_sharepoint logs an error when the credentials are missing."""
    for name in ['TENANT_ID', 'CLIENT_ID', 'CLIENT_SECRET']:
        monkeypatch.delenv(name, raising=False)

    sharepoint.extract_sharepoint(resource)

    assert 'TENANT_ID, CLIENT_ID or CLIENT_SECRET' in caplog.text


def test_extract_sharepoint_missing_config(resource, graph, caplog):
    """extract_sharepoint logs an error when site or item is missing."""
    del resource.custom['dpetl_extract']['item']

    sharepoint.extract_sharepoint(resource)

    assert 'Missing dpetl_extract.site or dpetl_extract.item' in caplog.text


@pytest.mark.parametrize('config, urls', [
    (
        {},
        [
            'https://graph.microsoft.com/v1.0/sites/host:/sites/a',
            'https://graph.microsoft.com/v1.0/sites/site-id/drive'
            '/root:/General/%40x/a%20b.xlsx:/content',
        ],
    ),
    (
        {'site': 'https://host', 'drive': 'Documents', 'item': 'a.xlsx'},
        [
            'https://graph.microsoft.com/v1.0/sites/host',
            'https://graph.microsoft.com/v1.0/sites/site-id/drives',
            'https://graph.microsoft.com/v1.0/drives/drive-id'
            '/root:/a.xlsx:/content',
        ],
    ),
])
def test_extract_sharepoint(resource, graph, package_dir, config, urls):
    """extract_sharepoint downloads the item and saves it to resource.path."""
    resource.custom['dpetl_extract'].update(config)

    sharepoint.extract_sharepoint(resource)

    assert graph.urls == urls
    assert graph.headers['Authorization'] == 'Bearer token'
    assert (package_dir / resource.path).read_bytes() == b'content'


def test_extract_sharepoint_drive_not_found(resource, graph, package_dir, caplog):
    """extract_sharepoint logs an error when the drive does not exist."""
    resource.custom['dpetl_extract']['drive'] = 'Other'

    sharepoint.extract_sharepoint(resource)

    assert 'Drive Other not found for resource spreadsheet' in caplog.text
    assert not (package_dir / resource.path).exists()
