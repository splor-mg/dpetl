import os
import logging
from dotenv import load_dotenv, find_dotenv

from dpetl.transform import anonymize, command, compute, datapackage, join, rename, replace
from dpetl.helpers import validate

logger = logging.getLogger('dpetl.transform')


def transform_package(package, **kwargs):
    """
    Transform and export all resources in a datapackage.
    """
    # Validate the datapackage before processing
    validate.validate_datapackage(package, **kwargs)

    # Load the anonymization secret key if present
    load_dotenv(find_dotenv(usecwd=True))
    secret_key = os.environ.get('ANONYMIZE_SECRET_KEY')

    rows = []
    errors = []

    for resource in package.resources:
        if resource.custom.get('dpetl_transform') is False:
            logger.info('Skipping transform for resource %s.', resource.name)
            continue

        logger.debug(
            'Transforming resource %s.',
            resource.name,
        )

        # Define output settings
        settings = datapackage.get_output_settings(resource)

        # Apply transformation functions to a field
        report = {}
        table = resource.to_petl() if settings['pre_process'] else None
        if table is not None:
            # Rename fields based on target names
            table = rename.rename_fields(resource.schema, table)

            # Replace parts of the values
            table = replace.replace_fields(resource.schema, table)

            # Add columns from other files
            table = join.join_fields(resource.schema, table, report)

            # Add columns computed from other fields
            table = compute.compute_fields(resource.schema, table)

            # Anonymize fields
            table = anonymize.anonymize_fields(resource.schema, table, secret_key)

            # Export the transformed data
            if not settings['stdin']:
                datapackage.write_files(package, resource, table, **settings)

        # Run an external transformation script
        if settings['cli']:
            command.check_cli_commands(resource, table, **settings, **kwargs)

        # Log join problems, filled while the data was written
        join.log_report(report)

        # Update resource metadata after transformation
        datapackage.update_metadata(resource, **settings)

        # Validate the processed resource
        if not validate.check_resource(resource, rows, errors, **kwargs):
            break

    # Display validation results
    validate.validate_resources(rows, errors, **kwargs)

    # Build and save the updated datapackage descriptor
    datapackage.build_datapackage(package)
