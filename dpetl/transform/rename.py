import logging
import petl as etl

logger = logging.getLogger(__name__)


def rename_fields(schema, table):
    """
    Rename the fields that declare a `target` property to the target name.
    """
    for field in schema.fields:
        target = field.custom.get('target')
        if not target:
            continue

        logger.debug('Renaming field "%s" to "%s".', field.name, target)
        table = etl.rename(table, field.name, target)
        field.name = target

    return table
