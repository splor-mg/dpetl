"""
Tests for the postgres module. The ones marked with needs_database run only
when PG_TEST_URL points to a database that can be written to; each of them
uses its own schema, dropped at the end.
"""
import os
import sys
import gzip
import json
import uuid
import pytest
from frictionless import Package, Resource

from dpetl.load import postgres

PG_TEST_URL = os.environ.get('PG_TEST_URL')

needs_database = pytest.mark.skipif(not PG_TEST_URL, reason='PG_TEST_URL is not set')


# get_url / get_public_url / connect ------------------------------------------
def test_get_url(monkeypatch):
    """PG_URL is read from the environment."""
    monkeypatch.setenv('PG_URL', 'postgresql://user:pwd@host:5432/db')

    assert postgres.get_url() == 'postgresql://user:pwd@host:5432/db'


def test_get_url_missing(monkeypatch, caplog):
    """Without PG_URL the process exits instead of trying a default database."""
    monkeypatch.delenv('PG_URL', raising=False)

    with pytest.raises(SystemExit):
        postgres.get_url()

    assert 'Missing required environment variable: PG_URL.' in caplog.text


def test_get_public_url_removes_credentials():
    """User, password and query options never reach the published descriptor."""
    url = 'postgresql://user:pwd@host:5432/db?sslmode=require'

    assert postgres.get_public_url(url) == 'postgresql://host:5432/db'


def test_connect_missing_psycopg(monkeypatch):
    """ImportError is raised if psycopg is not installed."""
    monkeypatch.setitem(sys.modules, 'psycopg', None)

    with pytest.raises(ImportError, match='Postgres loading requires additional dependencies'):
        postgres.connect('postgresql://host/db')


# describe_table / copy_resource -----------------------------------------------
def test_describe_table_points_to_postgres_table():
    """The descriptor keeps name/schema but swaps the file location for the table."""
    resource = Resource.from_descriptor({
        'name': 'orders',
        'path': 'data/orders.csv.gz',
        'format': 'csv',
        'compression': 'gz',
        'encoding': 'utf-8',
        'schema': {'fields': [{'name': 'year', 'type': 'integer'}]},
        'hash': 'sha256:abc',
        'bytes': 10,
        'fields': 1,
        'rows': 2,
    })

    descriptor = postgres.describe_table(
        resource, 'postgresql://user:pwd@host:5432/db', 'sales_data'
    )

    assert descriptor['path'] == 'postgresql://host:5432/db'
    assert descriptor['dialect'] == {'sql': {'table': 'orders', 'namespace': 'sales_data'}}
    assert descriptor['schema'] == {'fields': [{'name': 'year', 'type': 'integer'}]}
    assert (descriptor['fields'], descriptor['rows']) == (1, 2)
    assert not {'compression', 'encoding', 'hash', 'bytes'} & descriptor.keys()

    # Frictionless reads it back as a SQL resource
    table = Resource.from_descriptor(descriptor)
    assert (table.scheme, table.format) == ('postgresql', 'sql')


def test_copy_resource_rejects_unsupported_format(dpetl_package, caplog):
    """Only delimited text files can be streamed with COPY."""
    with pytest.raises(SystemExit):
        postgres.copy_resource(None, 'schema', dpetl_package.get_resource('spreadsheet'), dpetl_package.basepath)

    assert 'Resource spreadsheet has format xlsx.' in caplog.text


# Against a real database ------------------------------------------------------
@pytest.fixture
def schema(monkeypatch):
    """A unique schema for the test, removed afterwards."""
    psycopg = pytest.importorskip('psycopg')
    monkeypatch.setenv('PG_URL', PG_TEST_URL)
    name = f'dpetl_test_{uuid.uuid4().hex[:8]}'

    yield name

    with psycopg.connect(PG_TEST_URL) as connection:
        connection.execute(f'DROP SCHEMA IF EXISTS {name} CASCADE')


def query(sql):
    import psycopg

    with psycopg.connect(PG_TEST_URL) as connection:
        return connection.execute(sql).fetchall()


def query_execute(sql):
    import psycopg

    with psycopg.connect(PG_TEST_URL) as connection:
        connection.execute(sql)


def make_package(tmp_path, resources):
    """Write each resource as a gzip CSV and build a transformed-like package."""
    (tmp_path / 'data').mkdir(parents=True, exist_ok=True)
    package = Package(basepath=str(tmp_path))

    for name, (csv, fields, delimiter) in resources.items():
        path = f'data/{name}.csv.gz'
        with gzip.open(tmp_path / path, 'wt', encoding='utf-8') as file:
            file.write(csv)

        descriptor = {
            'name': name,
            'path': path,
            'format': 'csv',
            'compression': 'gz',
            'encoding': 'utf-8',
            'schema': {'fields': fields},
        }
        if delimiter != ',':
            descriptor['dialect'] = {'csv': {'delimiter': delimiter}}
        package.add_resource(Resource.from_descriptor(descriptor))

    return package


FIELDS = [
    {'name': 'year', 'type': 'integer'},
    {'name': 'store', 'type': 'string'},
    {'name': 'amt_ordered', 'type': 'number'},
    {'name': 'data', 'type': 'date'},
]


@needs_database
def test_load_tables_creates_typed_tables(tmp_path, schema):
    """Each resource becomes a table with Postgres types, including NULLs and custom delimiters."""
    package = make_package(tmp_path, {
        'orders': (
            'year;store;amt_ordered;data\n'
            '2024;A;100.5;2024-01-31\n'
            '2025;;;\n',
            FIELDS, ';',
        ),
    })

    descriptors = postgres.load_tables(package, schema)

    columns = query(
        "SELECT column_name, data_type FROM information_schema.columns "
        f"WHERE table_schema = '{schema}' AND table_name = 'orders' ORDER BY ordinal_position"
    )
    assert columns == [
        ('year', 'bigint'), ('store', 'text'), ('amt_ordered', 'numeric'), ('data', 'date'),
    ]

    rows = query(f'SELECT year, store, amt_ordered::text, data::text FROM {schema}.orders ORDER BY year')
    assert rows == [(2024, 'A', '100.5', '2024-01-31'), (2025, None, None, None)]

    assert descriptors[0]['dialect'] == {'sql': {'table': 'orders', 'namespace': schema}}


@needs_database
def test_load_tables_replaces_previous_data(tmp_path, schema):
    """Loading again replaces the table instead of appending rows."""
    first = make_package(tmp_path / 'first', {
        'orders': ('year,store,amt_ordered,data\n2024,A,1,2024-01-01\n', FIELDS, ','),
    })
    second = make_package(tmp_path / 'second', {
        'orders': ('year,store,amt_ordered,data\n2025,B,2,2025-01-01\n', FIELDS, ','),
    })

    postgres.load_tables(first, schema)
    postgres.load_tables(second, schema)

    assert query(f'SELECT year, store FROM {schema}.orders') == [(2025, 'B')]


@needs_database
def test_load_tables_is_atomic(tmp_path, schema):
    """If one resource fails, no table of the package changes."""
    good = make_package(tmp_path / 'good', {
        'orders': ('year,store,amt_ordered,data\n2024,A,1,2024-01-01\n', FIELDS, ','),
    })
    postgres.load_tables(good, schema)

    broken = make_package(tmp_path / 'broken', {
        'orders': ('year,store,amt_ordered,data\n2025,B,2,2025-01-01\n', FIELDS, ','),
        'quota': ('year,store,amt_ordered,data\nnot-a-year,B,2,2025-01-01\n', FIELDS, ','),
    })

    import psycopg
    with pytest.raises(psycopg.errors.InvalidTextRepresentation):
        postgres.load_tables(broken, schema)

    assert query(f'SELECT year, store FROM {schema}.orders') == [(2024, 'A')]
    assert query(
        f"SELECT count(*) FROM information_schema.tables WHERE table_schema = '{schema}' AND table_name = 'quota'"
    ) == [(0,)]


@needs_database
def test_load_tables_drops_removed_resources_but_keeps_views(tmp_path, schema):
    """Tables of resources removed from the package are dropped; views are left alone."""
    row = 'year,store,amt_ordered,data\n2024,A,1,2024-01-01\n'
    before = make_package(tmp_path / 'before', {
        'orders': (row, FIELDS, ','),
        'quota': (row, FIELDS, ','),
    })
    postgres.load_tables(before, schema)
    query_execute(f'CREATE VIEW {schema}.summary AS SELECT 1 AS one')

    after = make_package(tmp_path / 'after', {'orders': (row, FIELDS, ',')})
    postgres.load_tables(after, schema)

    objects = query(
        f"SELECT table_name, table_type FROM information_schema.tables WHERE table_schema = '{schema}' ORDER BY 1"
    )
    assert objects == [('orders', 'BASE TABLE'), ('summary', 'VIEW')]


@needs_database
def test_load_package_to_postgres(tmp_path, schema, monkeypatch):
    """End to end: data lands in Postgres and the committed descriptor points to the tables."""
    from dpetl.load import load

    package = make_package(tmp_path, {
        'orders': ('year,store,amt_ordered,data\n2024,A,1,2024-01-01\n', FIELDS, ','),
    })
    package.name = 'sales_data'
    package.custom['dpetl_load'] = {'owner': 'owner', 'repo': 'repo', 'target': 'postgres', 'schema': schema}

    committed = {}
    monkeypatch.setattr('dpetl.load.load._get_token', lambda *a: 'token')
    monkeypatch.setattr('dpetl.load.load.github.repo_exists', lambda *a, **k: True)
    monkeypatch.setattr('dpetl.load.load.github.get_deletions', lambda *a, **k: set())
    monkeypatch.setattr(
        'dpetl.load.load.github.commit_remote',
        lambda token, files, *a, **k: committed.update(files)
    )

    load.load_package(package)

    assert query(f'SELECT year, store FROM {schema}.orders') == [(2024, 'A')]

    descriptor = Package.from_descriptor(json.loads(committed['datapackage.json']))
    resource = descriptor.get_resource('orders')
    assert (resource.scheme, resource.format) == ('postgresql', 'sql')
    assert '@' not in resource.path
