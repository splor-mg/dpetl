"""
Tests for the api module: downloading the files of a resource from an API.
"""
import pytest
import requests
from types import SimpleNamespace

from dpetl.extract import api


@pytest.fixture
def requested(monkeypatch):
    """Answers every GET with a small file and records the requested URLs."""
    urls = []

    def get(url, **kwargs):
        urls.append(url)
        content = b'id,value\n1,2'
        return SimpleNamespace(
            headers={'content-length': str(len(content))},
            raise_for_status=lambda: None,
            iter_content=lambda chunk_size: iter([content]),
        )

    monkeypatch.setattr(requests, 'get', get)
    return urls


def test_check_multipart_files(dpetl_package, package_dir, requested):
    """The file name of the path and of each extrapath is added to the base URL."""
    resource = dpetl_package.get_resource('api_resource')
    resource.extrapaths = ['data_raw/api_data_2.csv']

    api.check_multipart_files(resource, no_validate=True)

    assert requested == [
        'https://api.example.com/data/api_data.csv',
        'https://api.example.com/data/api_data_2.csv',
    ]
    assert (package_dir / 'data_raw/api_data.csv').read_bytes() == b'id,value\n1,2'
    assert (package_dir / 'data_raw/api_data_2.csv').exists()


def test_extract_api_request_error(dpetl_package, package_dir, monkeypatch):
    """A failed request is raised instead of saving an empty file."""
    def get(*a, **k):
        raise requests.exceptions.RequestException('Failure')
    monkeypatch.setattr(requests, 'get', get)
    resource = dpetl_package.get_resource('api_resource')

    with pytest.raises(requests.exceptions.RequestException):
        api.extract_api(resource)

    assert not (package_dir / resource.path).exists()


def test_extract_api_save_error(dpetl_package, package_dir, requested):
    """An error saving the file is raised."""
    resource = dpetl_package.get_resource('api_resource')
    (package_dir / resource.path).mkdir(parents=True)

    with pytest.raises(IOError):
        api.extract_api(resource)
