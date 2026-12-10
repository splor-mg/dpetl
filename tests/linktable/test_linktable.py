"""
Tests for the linktable module: building fact tables and a linktable, from
one or several data packages, as a new data package. The usual cases use the
'sales' and 'purchases' packages of tests/fixtures/linktable.
"""
import json
import shutil
import pytest
import pandas as pd
from pathlib import Path
from frictionless import Package, Resource

from dpetl.linktable import linktable

FIXTURES = Path(__file__).parent.parent / 'fixtures' / 'linktable'


@pytest.fixture(autouse=True)
def workdir(tmp_path, monkeypatch):
    """Runs every test from tmp_path, where datapackages/<name> is written."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def copy_package(tmp_path, name, folder=None, **custom):
    """
    Copy a transformed package of tests/fixtures/linktable to tmp_path and load
    it, replacing the given custom properties (None removes them). 'folder'
    allows copying it to a folder with another name.
    """
    target = tmp_path / (folder or name)
    shutil.copytree(FIXTURES / name, target)
    package = Package(target / 'datapackage.json')
    for key, value in custom.items():
        package.custom.pop(key, None)
        if value is not None:
            package.custom[key] = value
    return package


def make_package(tmp_path, name, resources, dpetl_linktable=None, folder=None):
    """
    For the cases that need other data: write a transformed-like datapackage.json
    (plus its CSV files, with inferred schemas as update_metadata does) and load
    it. 'folder' allows two packages with the same name (e.g. the same package
    in different years).
    """
    folder = tmp_path / (folder or name)
    (folder / 'data').mkdir(parents=True)

    descriptor = {'name': name, 'resources': []}
    for resource_name, csv in resources.items():
        (folder / 'data' / f'{resource_name}.csv').write_text(csv)
        resource = Resource(path=f'data/{resource_name}.csv', basepath=str(folder))
        resource.infer()
        descriptor['resources'].append(resource.to_dict())

    if dpetl_linktable is not None:
        descriptor['dpetl_linktable'] = dpetl_linktable
    descriptor['dpetl_load'] = {'owner': 'someone', 'repo': name}

    path = folder / 'datapackage.json'
    path.write_text(json.dumps(descriptor))
    return Package(path)


def single(package):
    """The descriptor kwarg of a single -d pointing to the package."""
    return [package.metadata_descriptor_path]


def read_output(tmp_path, name):
    """Return the generated descriptor and the contents of its data files."""
    folder = tmp_path / 'datapackages' / name
    descriptor = json.loads((folder / 'datapackage.json').read_text())
    files = {
        path.name: pd.read_csv(path, dtype=str)
        for path in sorted((folder / 'data').iterdir())
    }
    return descriptor, files


# Across data packages ---------------------------------------------------------
def test_linktable_packages_builds_fact_tables_and_linktable(tmp_path):
    """Each listed resource becomes a fact table, and shared dimensions become a single column."""
    packages = [copy_package(tmp_path, 'sales'), copy_package(tmp_path, 'purchases')]

    linktable.linktable_packages(packages, name='company')

    descriptor, files = read_output(tmp_path, 'company')
    assert descriptor['name'] == 'company'
    assert sorted(files) == [
        'fact_purchases_invoices.csv.gz',
        'fact_sales_orders.csv.gz',
        'linktable.csv.gz',
    ]

    fact = files['fact_sales_orders.csv.gz']
    assert list(fact.columns) == ['key_sales_orders', 'amt_ordered']
    assert fact['key_sales_orders'].tolist() == ['2024|A', '2024|B']

    table = files['linktable.csv.gz']
    assert set(table.columns) == {
        'key_sales_orders', 'key_purchases_invoices', 'year', 'store', 'supplier',
    }
    assert len(table) == 3


def test_linktable_packages_keys_match_with_unshared_integer_dimension(tmp_path):
    """An integer dimension missing from other resources keeps its format in the
    linktable keys (no 4239.0), so they match the fact table keys."""
    sales = make_package(
        tmp_path, 'sales',
        {'orders': 'year,product_code,active,amt_ordered\n2026,4239,true,100\n2026,4240,false,200\n'},
        dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['orders']},
    )
    purchases = make_package(
        tmp_path, 'purchases',
        {'invoices': 'year,supplier,amt_invoiced\n2026,ACME,10\n'},
        dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['invoices']},
    )

    linktable.linktable_packages([sales, purchases], name='company')

    _, files = read_output(tmp_path, 'company')
    fact_keys = files['fact_sales_orders.csv.gz']['key_sales_orders'].tolist()
    assert fact_keys == ['2026|4239|True', '2026|4240|False']

    table = files['linktable.csv.gz']
    assert set(fact_keys) <= set(table['key_sales_orders'])
    assert table['product_code'].dropna().tolist() == ['4239', '4240']


def test_linktable_packages_with_several_descriptors_is_across_packages(tmp_path):
    """Several -d also build the linktable across packages, so --name is required."""
    packages = [copy_package(tmp_path, 'sales'), copy_package(tmp_path, 'purchases')]
    descriptor = [package.metadata_descriptor_path for package in packages]

    with pytest.raises(SystemExit):
        linktable.linktable_packages(packages, descriptor=descriptor)

    linktable.linktable_packages(packages, name='company', descriptor=descriptor)

    _, files = read_output(tmp_path, 'company')
    assert 'fact_sales_orders.csv.gz' in files


def test_linktable_packages_requires_name_across_packages(tmp_path, caplog):
    """Without -d, a missing --name stops the process before writing anything."""
    package = copy_package(tmp_path, 'sales')

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package])

    assert 'Missing "--name"' in caplog.text
    assert not (tmp_path / 'datapackages').exists()


def test_linktable_packages_requires_pandas(tmp_path, without_packages, caplog):
    """Without pandas, linktable asks for the linktable extra."""
    module = without_packages(linktable, 'pandas')
    package = copy_package(tmp_path, 'sales')

    with pytest.raises(SystemExit):
        module.linktable_packages([package], descriptor=single(package))

    assert 'requires the linktable extra' in caplog.text


# Single data package ----------------------------------------------------------
def test_linktable_packages_single_package(tmp_path):
    """
    A single -d builds <package>_linktable, a valid package with fact tables
    named after the resources.
    """
    package = copy_package(tmp_path, 'sales')

    linktable.linktable_packages([package], descriptor=single(package))

    descriptor, files = read_output(tmp_path, 'sales_linktable')
    assert descriptor['name'] == 'sales_linktable'
    assert [r['path'] for r in descriptor['resources']] == [
        'data/fact_orders.csv.gz',
        'data/linktable.csv.gz',
    ]
    assert list(files['fact_orders.csv.gz'].columns) == ['key_orders', 'amt_ordered']
    assert list(files['linktable.csv.gz'].columns) == ['key_orders', 'year', 'store']
    output = Package(tmp_path / 'datapackages' / 'sales_linktable' / 'datapackage.json')
    assert output.validate().valid
    assert 'updated_at' in output.custom


# Output package ---------------------------------------------------------------
def test_linktable_packages_keeps_previous_metadata(tmp_path):
    """Regenerating the package keeps the user metadata (e.g. dpetl_load) and replaces the resources."""
    package = copy_package(tmp_path, 'sales')
    folder = tmp_path / 'datapackages' / 'sales_linktable'
    folder.mkdir(parents=True)
    (folder / 'datapackage.json').write_text(json.dumps({
        'name': 'sales_linktable',
        'title': 'Sales',
        'dpetl_load': {'owner': 'splor', 'repo': 'sales-linktable'},
        'resources': [{'name': 'old', 'path': 'data/old.csv'}],
    }))

    linktable.linktable_packages([package], descriptor=single(package))

    descriptor, _ = read_output(tmp_path, 'sales_linktable')
    assert descriptor['title'] == 'Sales'
    assert descriptor['dpetl_load'] == {'owner': 'splor', 'repo': 'sales-linktable'}
    assert [r['name'] for r in descriptor['resources']] == ['fact_orders', 'linktable']


def test_linktable_packages_removes_stale_fact_tables(tmp_path):
    """A resource left out of resource_list leaves no fact table behind."""
    package = copy_package(tmp_path, 'sales')
    data = tmp_path / 'datapackages' / 'sales_linktable' / 'data'
    data.mkdir(parents=True)
    (data / 'fact_removed.csv.gz').write_text('x')

    linktable.linktable_packages([package], descriptor=single(package))

    assert sorted(path.name for path in data.iterdir()) == [
        'fact_orders.csv.gz', 'linktable.csv.gz',
    ]


def test_linktable_packages_describes_comma_delimiter(tmp_path):
    """A fact table with only its key column is still described as comma-delimited,
    even though the keys contain '|' (which delimiter sniffing would pick)."""
    rows = ''.join(
        f'2002,{1000 + i},"PRODUCT, VERSION {i}"\n' if i % 3 else f'2002,{1000 + i},PRODUCT {i}\n'
        for i in range(50)
    )
    package = make_package(
        tmp_path, 'catalog',
        {'products': 'year,code,name\n' + rows},
        dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['products']},
    )

    linktable.linktable_packages([package], name='company')

    output = Package(tmp_path / 'datapackages' / 'company' / 'datapackage.json')
    for resource in output.resources:
        assert resource.dialect.get_control('csv').delimiter == ','

    fact = output.get_resource('fact_catalog_products')
    assert [field.name for field in fact.schema.fields] == ['key_catalog_products']
    assert len(fact.read_rows()) == 50


# Output name and folder -------------------------------------------------------
@pytest.mark.parametrize('name', ['Company', 'a/b'])
def test_linktable_packages_fails_on_invalid_name(tmp_path, caplog, name):
    """The name must be a valid data package name."""
    package = copy_package(tmp_path, 'sales')

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], name=name)

    assert 'Invalid linktable name' in caplog.text


def test_linktable_packages_refuses_source_package_folder(tmp_path, caplog):
    """A name pointing to a source package folder stops the process, leaving its files untouched."""
    package = copy_package(tmp_path, 'sales', folder='datapackages/sales')
    before = (tmp_path / 'datapackages' / 'sales' / 'datapackage.json').read_text()

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], name='sales', descriptor=single(package))

    assert 'holds a source data package' in caplog.text
    assert (tmp_path / 'datapackages' / 'sales' / 'datapackage.json').read_text() == before


def test_linktable_packages_regenerates_among_other_packages(tmp_path):
    """Without -d, datapackages/* also holds the generated package: it is skipped
    (no dpetl_linktable) and can be regenerated."""
    sales = copy_package(tmp_path, 'sales', folder='datapackages/sales')
    linktable.linktable_packages([sales], name='company')
    generated = Package(tmp_path / 'datapackages' / 'company' / 'datapackage.json')

    linktable.linktable_packages([sales, generated], name='company')

    descriptor, _ = read_output(tmp_path, 'company')
    assert [r['name'] for r in descriptor['resources']] == ['fact_sales_orders', 'linktable']


# Resources with the same name ------------------------------------------------
def test_linktable_packages_keeps_same_resource_of_different_packages_apart(tmp_path):
    """The same resource name in different packages becomes two fact tables, prefixed by package."""
    packages = [
        make_package(
            tmp_path, name,
            {'orders': 'year,amt_value\n2024,100\n'},
            dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['orders']},
        )
        for name in ('sales', 'purchases')
    ]

    linktable.linktable_packages(packages, name='company')

    _, files = read_output(tmp_path, 'company')
    assert sorted(files) == [
        'fact_purchases_orders.csv.gz',
        'fact_sales_orders.csv.gz',
        'linktable.csv.gz',
    ]


def test_linktable_packages_stacks_same_package_in_different_years(tmp_path):
    """The same package and resource (e.g. different years) are stacked into one fact table."""
    packages = [
        make_package(
            tmp_path, 'sales_data',
            {'orders': f'year,store,amt_ordered\n{year},A,{value}\n'},
            dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['orders']},
            folder=f'sales_data_{year}',
        )
        for year, value in ((2024, 100), (2025, 200))
    ]

    linktable.linktable_packages(packages, name='yearly')

    _, files = read_output(tmp_path, 'yearly')
    fact = files['fact_sales_data_orders.csv.gz']
    assert fact.to_dict('list') == {
        'key_sales_data_orders': ['2024|A', '2025|A'],
        'amt_ordered': ['100', '200'],
    }

    table = files['linktable.csv.gz']
    assert table['key_sales_data_orders'].tolist() == ['2024|A', '2025|A']


def test_linktable_packages_fails_on_stacking_different_fields(tmp_path, caplog):
    """Stacked resources must share the same dimensions and facts."""
    packages = [
        make_package(
            tmp_path, 'sales_data',
            {'orders': csv},
            dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['orders']},
            folder=f'sales_data_{year}',
        )
        for year, csv in (
            (2024, 'year,store,amt_ordered\n2024,A,100\n'),
            (2025, 'year,stores,amt_ordered\n2025,A,200\n'),
        )
    ]

    with pytest.raises(SystemExit):
        linktable.linktable_packages(packages, name='yearly')

    assert 'Resource orders has different fields in packages named sales_data.' in caplog.text
    assert not (tmp_path / 'datapackages' / 'yearly').exists()


def test_linktable_packages_fails_without_schema(tmp_path, caplog):
    """A resource without schema fields (e.g. transform not run) stops the process."""
    folder = tmp_path / 'sales'
    (folder / 'data').mkdir(parents=True)
    (folder / 'data' / 'orders.csv').write_text('year,amt_ordered\n2024,100\n')
    (folder / 'datapackage.json').write_text(json.dumps({
        'name': 'sales',
        'resources': [{'name': 'orders', 'path': 'data/orders.csv'}],
        'dpetl_linktable': {'facts': ['amt_*'], 'resource_list': ['orders']},
    }))

    with pytest.raises(SystemExit):
        linktable.linktable_packages([Package(folder / 'datapackage.json')], name='company')

    assert 'Resource orders of package sales has no schema fields.' in caplog.text
    assert not (tmp_path / 'datapackages').exists()


# Facts configuration ----------------------------------------------------------
def build_single(tmp_path, csv, dpetl_linktable):
    """Build the linktable of a single 'sales' package and return its files."""
    package = make_package(tmp_path, 'sales', {'orders': csv}, dpetl_linktable=dpetl_linktable)
    linktable.linktable_packages([package], descriptor=single(package))
    _, files = read_output(tmp_path, 'sales_linktable')
    return files


@pytest.mark.parametrize('dpetl_linktable, columns', [
    ({'facts': 'qty_*', 'resource_list': ['orders']}, ['key_orders', 'qty_items']),
    ({'facts': ['qty_*'], 'resource_list': [{'name': 'orders', 'facts': ['amt_*', 'total']}]},
     ['key_orders', 'amt_paid', 'total']),
])
def test_linktable_packages_facts(tmp_path, dpetl_linktable, columns):
    """
    Facts are set for the package (a single pattern may be a string) and can be
    overridden per resource.
    """
    files = build_single(
        tmp_path, 'year,amt_paid,qty_items,total\n2024,100,3,7\n', dpetl_linktable,
    )

    assert list(files['fact_orders.csv.gz'].columns) == columns


def test_linktable_packages_requires_package_facts(tmp_path, caplog):
    """Package facts are required, even when every resource sets its own."""
    package = make_package(
        tmp_path, 'sales',
        {'orders': 'year,amt_paid\n2024,100\n'},
        dpetl_linktable={'resource_list': ['orders']},
    )

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], descriptor=single(package))

    assert 'Missing required field "facts" in "dpetl_linktable" for package sales.' in caplog.text
    assert not (tmp_path / 'datapackages').exists()


def test_linktable_packages_fails_on_unknown_fact(tmp_path, caplog):
    """A fact given by name (no wildcard) that is not a field stops the process."""
    package = make_package(
        tmp_path, 'sales',
        {'orders': 'year,amt_paid\n2024,100\n'},
        dpetl_linktable={'facts': ['amt_*'], 'resource_list': [{'name': 'orders', 'facts': ['amt_*', 'totl']}]},
    )

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], descriptor=single(package))

    assert 'Facts not found in resource orders of package sales: totl.' in caplog.text
    assert not (tmp_path / 'datapackages').exists()


@pytest.mark.parametrize('csv, missing', [
    ('year,store\n2024,A\n', 'facts'),
    ('amt_paid\n100\n', 'dimensions'),
])
def test_linktable_packages_warns_without_facts_or_dimensions(tmp_path, caplog, csv, missing):
    """A resource without facts or without dimensions is built, with a warning."""
    build_single(tmp_path, csv, {'facts': ['amt_*'], 'resource_list': ['orders']})

    assert f'Resource orders of package sales has no {missing}.' in caplog.text


@pytest.mark.parametrize('dpetl_linktable', [
    {'facts': 10, 'resource_list': ['orders']},
    {'facts': ['amt_*'], 'resource_list': [{'name': 'orders', 'facts': {'amt': True}}]},
    {'facts': ['amt_*'], 'resource_list': [{'facts': ['amt_*']}]},
])
def test_linktable_packages_fails_on_invalid_facts_config(tmp_path, dpetl_linktable):
    """Invalid facts or resource_list items stop the process."""
    package = make_package(
        tmp_path, 'sales',
        {'orders': 'year,amt_paid\n2024,100\n'},
        dpetl_linktable=dpetl_linktable,
    )

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], descriptor=single(package))

    assert not (tmp_path / 'datapackages').exists()


def test_linktable_packages_fails_on_stacking_different_facts(tmp_path, caplog):
    """The same resource with different facts in each package cannot be stacked."""
    packages = [
        make_package(
            tmp_path, 'sales_data',
            {'orders': f'year,total\n{year},100\n'},
            dpetl_linktable={'facts': facts, 'resource_list': ['orders']},
            folder=f'sales_data_{year}',
        )
        for year, facts in ((2024, ['total']), (2025, ['amt_*']))
    ]

    with pytest.raises(SystemExit):
        linktable.linktable_packages(packages, name='yearly')

    assert 'Stacked fact tables need the same dimensions and facts.' in caplog.text


# Package selection ------------------------------------------------------------
@pytest.mark.parametrize('dpetl_linktable', [None, {'enabled': False}])
def test_linktable_packages_skips_disabled_packages(tmp_path, dpetl_linktable):
    """Packages without dpetl_linktable (or with it disabled) are skipped and nothing is written."""
    package = copy_package(tmp_path, 'sales', dpetl_linktable=dpetl_linktable)

    linktable.linktable_packages([package], name='company')

    assert not (tmp_path / 'datapackages').exists()


# Configuration errors ---------------------------------------------------------
def test_linktable_packages_requires_resource_list(tmp_path):
    """An enabled package without resource_list stops the process."""
    package = copy_package(tmp_path, 'sales', dpetl_linktable=True)

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], name='company')

    assert not (tmp_path / 'datapackages').exists()


def test_linktable_packages_fails_on_unknown_resource(tmp_path, caplog):
    """A resource_list entry that does not exist in the package stops the process."""
    package = copy_package(
        tmp_path, 'sales',
        dpetl_linktable={'facts': ['amt_*'], 'resource_list': ['orders', 'missing']},
    )

    with pytest.raises(SystemExit):
        linktable.linktable_packages([package], name='company')

    assert 'Resources not found in package sales: missing.' in caplog.text
    assert not (tmp_path / 'datapackages').exists()
