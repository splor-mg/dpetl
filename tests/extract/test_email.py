"""
Tests for the email module: searching e-mails and saving their attachments.
"""
import sys
import datetime
import pytest
from types import SimpleNamespace

from dpetl.extract import email


def attachment(filename='file.csv', payload=b'content'):
    return SimpleNamespace(filename=filename, payload=payload)


def message(*attachments):
    return SimpleNamespace(
        subject='report',
        from_='sender',
        date='2026-07-16',
        attachments=list(attachments),
    )


class MockMailBox:
    """
    Mock for imap_tools.MailBox: fetch returns the given messages and records
    the search criteria (imap_tools.AND is patched to return them as a dict).
    """
    def __init__(self, messages):
        self.messages = messages
        self.criteria = []
        self.folder = SimpleNamespace(set=lambda folder: None)

    def __call__(self, *args, **kwargs):
        return self

    def login(self, user, pwd):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def fetch(self, criteria, limit, reverse):
        self.criteria.append(criteria)
        return self.messages


@pytest.fixture
def mailbox(monkeypatch):
    """A mailbox with one e-mail and one attachment, set as imap_tools.MailBox."""
    mailbox = MockMailBox([message(attachment())])
    monkeypatch.setattr('imap_tools.MailBox', mailbox)
    monkeypatch.setattr('imap_tools.AND', lambda **criteria: criteria)
    return mailbox


# email_connection -------------------------------------------------------------
def test_email_connection_missing_env(dpetl_package, monkeypatch, caplog):
    """SystemExit is raised when required environment variables are missing."""
    for name in ['EMAIL_USER', 'EMAIL_PWD', 'EMAIL_IMAP']:
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(SystemExit):
        email.email_connection(dpetl_package.get_resource('products'))

    assert 'Missing one of the required e-mail environment variables' in caplog.text


def test_email_connection_missing_imap_tools(dpetl_package, monkeypatch, caplog):
    """email_connection logs an error when imap-tools is not installed."""
    monkeypatch.setitem(sys.modules, 'imap_tools', None)

    email.email_connection(dpetl_package.get_resource('products'))

    assert 'E-mail extraction requires the email extra' in caplog.text


def test_email_connection_saves_attachment(dpetl_package, package_dir, mailbox, monkeypatch):
    """The attachment is saved to the resource's path and to each extrapath."""
    for name in ['EMAIL_USER', 'EMAIL_PWD', 'EMAIL_IMAP']:
        monkeypatch.setenv(name, 'x')
    monkeypatch.setattr('dpetl.extract.email.configure_proxy_from_env', lambda: None)

    email.email_connection(dpetl_package.get_resource('products'))

    for path in ['data_raw/products_previous.csv', 'data_raw/products_current.csv']:
        assert (package_dir / path).read_bytes() == b'content'


# extract_email ----------------------------------------------------------------
@pytest.mark.parametrize('name, subject, add_package_name, expected', [
    ('products', 'products', False, 'products_previous'),
    ('report', None, False, 'report'),
    ('report', None, True, 'test_datapackage_report'),
    ('report', 'other', True, 'other'),
])
def test_extract_email_subject(dpetl_package, mailbox, name, subject, add_package_name, expected):
    """
    The subject defaults to the file name, prefixed by the package name with
    --add-package-name. A subject set in criteria is kept, except for multipart
    resources, which search each file by its own name.
    """
    resource = dpetl_package.get_resource(name)
    if subject:
        resource.custom['dpetl_extract']['criteria']['subject'] = subject

    email.extract_email(mailbox, resource, add_package_name=add_package_name)

    assert mailbox.criteria[0]['subject'] == expected


def test_extract_email_today(dpetl_package, mailbox):
    """--today-email only searches e-mails received today."""
    email.extract_email(mailbox, dpetl_package.get_resource('report'), today_email=True)

    assert mailbox.criteria[0]['date_gte'] == datetime.date.today()


@pytest.mark.parametrize('messages, warning, saved', [
    ([], 'No e-mail found matching criteria', False),
    ([message()], 'with no attachments', False),
    ([message(attachment()), message()], 'More than one e-mail found', True),
])
def test_extract_email_warnings(dpetl_package, package_dir, messages, warning, saved, caplog):
    """No e-mail or no attachment saves nothing; with several e-mails, the most recent one is used."""
    resource = dpetl_package.get_resource('report')

    email.extract_email(MockMailBox(messages), resource)

    assert warning in caplog.text
    assert (package_dir / resource.path).exists() is saved


def test_extract_email_saves_every_attachment(dpetl_package, package_dir, caplog):
    """Extra attachments are saved next to the first one, numbered."""
    resource = dpetl_package.get_resource('report')
    mailbox = MockMailBox([message(attachment(payload=b'a'), attachment(payload=b'b'))])

    email.extract_email(mailbox, resource)

    assert (package_dir / 'data_raw/report.csv').read_bytes() == b'a'
    assert (package_dir / 'data_raw/report_1.csv').read_bytes() == b'b'
    assert 'Found multiple attachments' in caplog.text


def test_extract_email_unexpected_error(dpetl_package, caplog):
    """An unexpected error is logged instead of stopping the extraction."""
    mailbox = MockMailBox([])
    mailbox.fetch = lambda *a, **k: 1 / 0

    email.extract_email(mailbox, dpetl_package.get_resource('report'))

    assert 'Unexpected error during e-mail extraction.' in caplog.text
