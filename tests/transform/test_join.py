"""
Tests for the join module: the edge cases of joining data_raw/stores.csv of the
shared datapackage. The usual join (with `by` and `descriptor`) is checked by
the transform test.
"""
import logging
import pytest
import petl as etl

from dpetl.transform import join


@pytest.fixture
def orders(dpetl_package, package_dir):
    """The 'orders' resource, whose store_id field joins data_raw/stores.csv."""
    return dpetl_package.get_resource('orders')


def join_field(resource, **config):
    """The store_id field of the resource, joining data_raw/stores.csv with the given config."""
    field = resource.schema.get_field('store_id')
    field.custom['join'] = {'path': 'data_raw/stores.csv', **config}
    return field


def test_apply_join_key_and_by_with_other_names(orders):
    """
    `key` names the matching column of the file when the field has another
    name, and `by` maps other fields of the resource to columns of the file.
    """
    field = join_field(orders, key='store_id', columns={'store_code': 'store_code'}, by={'order_year': 'year'})
    field.name = 'branch'

    result = join.apply_join(orders.schema, field, [['order_year', 'branch'], ['2023', '1']], {})

    assert list(etl.data(result)) == [('2023', '1', 'OLD')]


def test_apply_join_unmatched_rows(orders, caplog):
    """
    Rows without a match get empty values and are counted per key while the
    table is read, then logged. An empty value in the file is kept empty.
    """
    field = join_field(orders, columns={'store_code': 'store_code'})
    report = {}

    result = join.apply_join(orders.schema, field, [['store_id'], ['4'], ['9'], ['9'], ['8']], report)
    # The report is filled while the table is read, so it is read only once
    # (list() would read it twice, as it also asks petl for the table length)
    rows = [row for row in result][1:]
    with caplog.at_level(logging.DEBUG, logger='dpetl.transform.join'):
        join.log_report(report)

    assert rows == [('4', ''), ('9', None), ('9', None), ('8', None)]
    assert report == {('store_id', 'without match'): {('9',): 2, ('8',): 1}}
    assert "Join on field \"store_id\": 3 rows without match. Examples: [('9',), ('8',)]." in caplog.text


def test_apply_join_conflicting_values_keep_first_and_log(orders, caplog):
    """
    Different values for the same key (3) keep the first and are reported.
    Identical repeated rows (2) and keys no row uses (1) are not reported.
    """
    field = join_field(orders, columns={'store_code': 'store_code'})
    report = {}

    result = join.apply_join(orders.schema, field, [['store_id'], ['3'], ['2']], report)
    # The report is filled while the table is read, so it is read only once
    # (list() would read it twice, as it also asks petl for the table length)
    rows = [row for row in result][1:]
    with caplog.at_level(logging.DEBUG, logger='dpetl.transform.join'):
        join.log_report(report)

    assert rows == [('3', 'APT'), ('2', 'MAL')]
    assert report == {('store_id', 'with different values, kept the first'): {('3',): 1}}
    assert 'Join on field "store_id": 1 rows with different values, kept the first.' in caplog.text


def test_apply_join_missing_file_exits(orders, caplog):
    """A missing joined file stops the transform with a clear message."""
    field = join_field(orders, columns={'store_code': 'store_code'})
    field.custom['join']['path'] = 'data_raw/missing.csv'

    with pytest.raises(SystemExit):
        join.apply_join(orders.schema, field, [['store_id'], ['1']], {})

    assert 'not found' in caplog.text


def test_build_fields_creates_string_fields(orders):
    """Without a descriptor, the added columns become string fields, in the declared order."""
    field = join_field(orders, columns=['store_code', 'store_name'])

    built = join.build_fields(field)

    assert [(item.name, item.type) for item in built] == [('store_code', 'string'), ('store_name', 'string')]


def test_build_fields_without_property_is_empty(orders):
    """A field without the join property adds no fields."""
    assert join.build_fields(orders.schema.get_field('year')) == []
