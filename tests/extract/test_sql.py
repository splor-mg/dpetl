"""
Tests for the sql module: saving the result of a database query.
"""
import csv
import sys
import logging
import sqlite3
import pytest
import openpyxl

from dpetl.extract import sql

ROWS = [['id', 'name'], ['1', 'zoë'], ['2', 'b']]


@pytest.fixture
def database(package_dir, monkeypatch):
    """SQLite database built from sql/database.sql, set in DATABASE_URL."""
    path = package_dir / 'database.sqlite'
    with sqlite3.connect(path) as connection:
        connection.executescript((package_dir / 'sql/database.sql').read_text(encoding='utf-8'))
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{path}')


@pytest.fixture
def resource(dpetl_package):
    """The 'customers' resource, which saves the 'customers' table to data_raw/customers.csv."""
    return dpetl_package.get_resource('customers')


def read_csv(path, encoding='utf-8', delimiter=','):
    with open(path, encoding=encoding, newline='') as file:
        return list(csv.reader(file, delimiter=delimiter))


def test_extract_sql_missing_sqlalchemy(resource, monkeypatch, caplog):
    """extract_sql logs an error when sqlalchemy is not installed."""
    monkeypatch.setitem(sys.modules, 'sqlalchemy', None)

    sql.extract_sql(resource)

    assert 'SQL extraction requires the sql extra' in caplog.text


def test_extract_sql_missing_url(resource, package_dir, monkeypatch, caplog):
    """extract_sql logs an error when DATABASE_URL is missing."""
    monkeypatch.delenv('DATABASE_URL', raising=False)

    sql.extract_sql(resource)

    assert 'Missing environment variable "DATABASE_URL"' in caplog.text
    assert not (package_dir / resource.path).exists()


def test_extract_sql_missing_query(resource, database, package_dir, caplog):
    """extract_sql logs an error when there is no query to run."""
    resource.custom['dpetl_extract'] = {'mode': 'sql', 'query_file': 'sql/missing.sql'}

    sql.extract_sql(resource)

    assert 'Missing query for resource customers' in caplog.text
    assert not (package_dir / resource.path).exists()


@pytest.mark.parametrize('config', [
    {'query': 'SELECT * FROM customers'},
    {'table': 'customers'},
    {'query_file': 'sql/custom.sql'},
])
def test_extract_sql_query_sources(resource, database, package_dir, config):
    """
    The query comes from query, table or query_file. The default query_file,
    sql/<resource>.sql, is used by the other tests.
    """
    resource.custom['dpetl_extract'] = {'mode': 'sql', **config}

    sql.extract_sql(resource)

    assert read_csv(package_dir / resource.path) == ROWS


def test_extract_sql_csv_options(resource, database, package_dir, caplog):
    """CSV files are saved with the configured encoding and delimiter."""
    caplog.set_level(logging.INFO)
    resource.custom['dpetl_extract'].update(encoding='latin-1', delimiter=';')

    sql.extract_sql(resource)

    assert read_csv(package_dir / resource.path, 'latin-1', ';') == ROWS
    assert 'Saved' in caplog.text


def test_extract_sql_xlsx(resource, database, package_dir):
    """A path ending with .xlsx is saved as an Excel file."""
    resource.path = 'data_raw/customers.xlsx'

    sql.extract_sql(resource)

    sheet = openpyxl.load_workbook(package_dir / resource.path).active
    assert list(sheet.values) == [('id', 'name'), (1, 'zoë'), (2, 'b')]
