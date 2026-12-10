"""
Tests for the replace module. The replace rules themselves are checked by the
transform test, with the 'replaced' resource of the shared datapackage.
"""
from dpetl.transform import replace


def test_apply_replace_keeps_non_strings(dpetl_package):
    """Values that are not strings, such as missing or computed values, are kept."""
    field = dpetl_package.get_resource('replaced').schema.get_field('code')

    result = replace.apply_replace(field, [['code'], [None], [12]])

    assert list(result) == [('code',), (None,), (12,)]
