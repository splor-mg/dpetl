"""
Tests for the anonymize module: field masking, hashing, and schema constraints.
Most cases use the fields of the 'anonymized' resource of the shared datapackage.
"""
import pytest
import petl as etl

from dpetl.transform import anonymize

SECRET_KEY = '0123456789abcdef0123456789abcdef'


@pytest.fixture
def resource(dpetl_package):
    """The 'anonymized' resource, with one anonymize method per column."""
    return dpetl_package.get_resource('anonymized')


@pytest.mark.parametrize('mask, value, expected', [
    ('[###.###.###-##]', '12345678909', '123.456.789-09'),
    ('[***.###.###-**]', '12345678909', '***.456.789-**'),
    ('[###-####|#####-###]', '12345678', '12345-678'),
    ('[###-####|#####-###]', '12', '12'),
    ('[#*****]', 'Alice', 'A****'),
    ('[RESTRICTED]', 'Alice', 'RESTRICTED'),
])
def test_apply_mask(mask, value, expected):
    """
    # keeps a digit (or a character, in masks without literals), * hides it
    and other characters are literals. Among variants, the one with as many
    digits as the value is used; with none, the value is kept. A mask with
    only literals replaces the whole value.
    """
    assert anonymize._apply_mask(mask, value) == expected


def test_anonymize_fields(resource):
    """
    Each column is anonymized by its method: sha256 (col1), aes_siv (col2), a
    mask (col3), annotation labels by digit count (col4) and a filter that only
    anonymizes the rows where flag == "x" (col5).
    """
    result = anonymize.anonymize_fields(resource.schema, resource.to_petl(), SECRET_KEY)

    columns = {name: list(etl.values(result, name)) for name in etl.header(result)}
    assert columns['col1'] == ['3c9683017f9e4bf3', '0537d481f73a7573', '89dc6ae7f06a9f46']
    assert [len(value) for value in columns['col2']] == [32, 32, 32]
    assert columns['col3'] == ['123-456', '000-000', '111-111']
    assert columns['col4'] == ['short:6b86b273ff34fce1', 'long:6b51d431df5d7f14', 'a665a45920422f9d']
    assert columns['col5'] == ['8a143e0b35bd8297', 'fval2', '2421dd870f9a383d']


def test_apply_anonymization_aes_siv_without_secret_key(resource, caplog):
    """aes_siv exits when ANONYMIZE_SECRET_KEY is missing."""
    with pytest.raises(SystemExit):
        anonymize.apply_anonymization(resource.schema.get_field('col2'), resource.to_petl(), None)

    assert 'Missing required environment variable' in caplog.text


def test_apply_anonymization_aes_siv_without_extra(resource, without_packages, caplog):
    """aes_siv exits asking for the aes-siv extra when cryptography is not installed."""
    module = without_packages(anonymize, 'cryptography.hazmat.primitives.ciphers.aead')

    with pytest.raises(SystemExit):
        module.apply_anonymization(resource.schema.get_field('col2'), resource.to_petl(), SECRET_KEY)

    assert 'requires the aes-siv extra' in caplog.text


def test_apply_anonymization_invalid_method(resource, caplog):
    """An unrecognized method exits instead of silently passing values through."""
    field = resource.schema.get_field('col1')
    field.custom['anonymize']['method'] = 'invalid'

    with pytest.raises(SystemExit):
        anonymize.apply_anonymization(field, resource.to_petl(), None)

    assert 'Unknown anonymize method' in caplog.text


def test_apply_anonymization_filter_exception(resource):
    """A filter expression that raises keeps the original value."""
    field = resource.schema.get_field('col5')
    field.custom['anonymize']['filter'] = '1/0'

    result = anonymize.apply_anonymization(field, resource.to_petl(), None)

    assert list(etl.values(result, 'col5')) == ['fval1', 'fval2', 'fval3']


def test_apply_anonymization_missing_values(resource):
    """Missing values are kept instead of being anonymized."""
    field = resource.schema.get_field('col1')
    field.missing_values = ['NA', '']
    table = etl.wrap([['col1'], ['value1'], ['NA'], ['']])

    result = anonymize.apply_anonymization(field, table, None)

    assert list(etl.values(result, 'col1')) == ['3c9683017f9e4bf3', 'NA', '']


def test_build_constraints(resource):
    """
    The pattern describes the anonymized values. With a filter and no original
    pattern (col5), there is no constraint, as rows keep their original values.
    """
    constraints = {
        field.name: anonymize.build_constraints(field)
        for field in resource.schema.fields
    }

    assert constraints == {
        'col1': {'pattern': '^[0-9a-f]{16}$'},
        'col2': {'pattern': '^[0-9a-f]{32}$'},
        'col3': {'pattern': r'^\d{3}\-\d{3}$'},
        'col4': {'pattern': '^(short:[0-9a-f]{16}|long:[0-9a-f]{16})$'},
        'flag': {},
        'col5': {},
    }


@pytest.mark.parametrize('anonymize_config, constraints, expected', [
    ({'method': '[***-###|*****|N/A]'}, {}, {'pattern': r'^(\*\*\*\-\d{3}|[^*].*|N/A)$'}),
    ({'method': 'sha256', 'filter': 'x'}, {'pattern': '^[0-9]{3}$'},
     {'pattern': '^([0-9]{3}|[0-9a-f]{16})$'}),
    ({}, {'minLength': 5}, {'minLength': 5}),
])
def test_build_constraints_cases(resource, anonymize_config, constraints, expected):
    """
    Mask variants (with literals, without literals and only literals), a filter
    combined with the original pattern, and no method (constraints are kept).
    """
    field = resource.schema.get_field('col1')
    field.custom['anonymize'] = anonymize_config
    field.constraints = constraints

    assert anonymize.build_constraints(field) == expected
