import logging
import os
import requests
from pathlib import Path
from urllib.parse import quote, urlparse
from dotenv import find_dotenv, load_dotenv

logger = logging.getLogger(__name__)

GRAPH_URL = 'https://graph.microsoft.com/v1.0'


def extract_sharepoint(resource, **kwargs):
    """
    Download a file from SharePoint and save it to `resource.path`.

    Uses Microsoft Graph with the app credentials read from the environment
    variables `TENANT_ID`, `CLIENT_ID` and `CLIENT_SECRET`. The file is
    `item` (path inside the document library) from the library named
    `drive` (defaults to the site's default library) of the site `site`.
    """
    config = resource.custom.get('dpetl_extract', {})

    load_dotenv(find_dotenv(usecwd=True))
    tenant_id = os.environ.get('TENANT_ID')
    client_id = os.environ.get('CLIENT_ID')
    client_secret = os.environ.get('CLIENT_SECRET')

    if not all([tenant_id, client_id, client_secret]):
        logger.error(
            'Missing one of the required environment variables: '
            'TENANT_ID, CLIENT_ID or CLIENT_SECRET.'
        )
        return

    if not config.get('site') or not config.get('item'):
        logger.error(
            'Missing dpetl_extract.site or dpetl_extract.item '
            'for resource %s.',
            resource.name,
        )
        return

    response = requests.post(
        f'https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token',
        data={
            'grant_type': 'client_credentials',
            'client_id': client_id,
            'client_secret': client_secret,
            'scope': 'https://graph.microsoft.com/.default',
        },
        timeout=30,
    )
    response.raise_for_status()

    session = requests.Session()
    session.headers['Authorization'] = (
        f'Bearer {response.json()["access_token"]}'
    )

    # https://host/sites/name -> host:/sites/name (or host for the root site)
    site_url = urlparse(config['site'])
    site_path = site_url.path.rstrip('/')
    site = f'{site_url.netloc}:{site_path}' if site_path else site_url.netloc

    response = session.get(f'{GRAPH_URL}/sites/{site}', timeout=30)
    response.raise_for_status()
    site_id = response.json()['id']

    if 'drive' in config:
        response = session.get(
            f'{GRAPH_URL}/sites/{site_id}/drives', timeout=30
        )
        response.raise_for_status()
        drives = {
            drive['name']: drive['id'] for drive in response.json()['value']
        }

        if config['drive'] not in drives:
            logger.error(
                'Drive %s not found for resource %s. Available drives: %s.',
                config['drive'],
                resource.name,
                ', '.join(drives),
            )
            return

        drive = f'drives/{drives[config["drive"]]}'
    else:
        drive = f'sites/{site_id}/drive'

    item = quote(config['item'].strip('/'))
    logger.debug(
        'Downloading %s for resource %s.', config['item'], resource.name
    )

    path = Path(resource.package._basepath) / resource.path
    path.parent.mkdir(parents=True, exist_ok=True)

    with session.get(
        f'{GRAPH_URL}/{drive}/root:/{item}:/content',
        stream=True,
        timeout=30,
    ) as response:
        response.raise_for_status()
        with open(path, 'wb') as f:
            for chunk in response.iter_content(8192):
                f.write(chunk)

    logger.info('Saved %s.', path)
