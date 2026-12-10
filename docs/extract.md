# Extract

Runs the ETL extraction phase. Downloads data from external sources (API, email, database, SharePoint) and saves them locally as configured in the datapackage.

```bash
# Run extract using the default datapackage.yaml descriptor
dpetl extract

# Extract emails received today only
dpetl extract --today-email   # or -t

# Include package name in email subject search pattern
dpetl extract --add-package-name   # or -a

# Add a delay between resource extractions (in seconds)
dpetl extract --delay 5   # or -d 5
```

Each resource in the descriptor must declare an extraction `mode` (`email`, `api`, `cli`, `sql` or `sharepoint`) inside its `dpetl_extract` property (see [Example](#example)). If a resource is missing this property, the whole package extraction stops immediately.

In most cases, the extracted data is saved to `resource.path` (exceptions are noted below).

> **Tip:** Set `dpetl_extract: false` on a package or resource to skip it.

## API Extractor

Reads the request settings from the resource's `sources` property:

- `method`: required (e.g. `get`, `post`).

- `path`: required. Treated as a **base URL**, not the full file URL.

    dpetl appends the file name from `resource.path` to it (e.g. `https://api.example.com` + `data/invoices.csv` → `https://api.example.com/invoices.csv`).

- `timeout`: optional, in seconds (defaults to 30).

- `params`, `headers`, `stream`: optional, passed directly to the request.

Once the URL is built, dpetl makes the request.

If the resource declares `extrapaths` (multiple files for the same resource), the same steps run once per path, reusing the same base URL.

## Email Extractor

Requires the `email` extra (see [Installation](index.md#optional-dependencies)). Connects to your IMAP server using environment variables (`EMAIL_USER`, `EMAIL_PWD`, `EMAIL_IMAP`), applying proxy settings (`HTTP_PROXY`/`HTTPS_PROXY`) if set.

It then searches for the **most recent** e-mail matching `criteria`:

- `subject`: if you don't set it in the datapackage (`criteria.subject`), it defaults to the resource name (or `{package_name}_{resource_name}` with `--add-package-name`).

- `date_gte`: if you don't set it in the datapackage (`criteria.date_gte`), it defaults to the most recent e-mail (no date filter). Passing `--today-email` sets it to today's date.

- any other filter supported by [imap-tools](https://pypi.org/project/imap-tools/#user-content--email-attributes) (sender, folder, etc.) can also be set.

Once a matching e-mail is found, its first attachment is saved. If there is more than one attachment, the extra ones are saved next to it, named `{name}_1{ext}`, `{name}_2{ext}`, and so on.

If the resource declares `extrapaths` (multiple files for the same resource), the same search-and-save logic runs once per path.

## CLI Extractor

Executes local command-line commands to generate or fetch data for the resource.

Configure with `mode: cli` and a list of `arguments` under `dpetl_extract`:

- `arguments`: required. A list of shell commands to run sequentially.

Each command is executed in order. If a command fails, the error is logged and execution continues with the next command.

The dpetl does not save anything in this mode. The commands must write the file to `resource.path` themselves.

## SQL Extractor

Connects to your database using the environment variable `DATABASE_URL`, which holds a [SQLAlchemy URL](https://docs.sqlalchemy.org/en/20/core/engines.html#database-urls) (e.g. `postgresql://user:pwd@host/db`). Requires the `sql` extra (see [Installation](index.md#optional-dependencies)) and the driver of your database.

It then runs the query set in `dpetl_extract`, using the first one it finds:

- `query`: optional. The SQL query to run.

- `table`: optional. Runs `SELECT * FROM <table>`.

- `query_file`: optional (defaults to `sql/<resource name>.sql`). File with the query, relative to the descriptor.

Available formats for the result: `csv` and `xlsx` (requires the `excel` extra).

- `encoding`: optional (defaults to `utf-8`).

- `delimiter`: optional (defaults to `,`).

## SharePoint Extractor

Downloads a file from SharePoint (or OneDrive for Business) using [Microsoft Graph](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content), the Microsoft API for accessing their services.

Authentication is done as an app, not as a user. Register an app in Microsoft Entra ID (formerly Azure AD) and set the environment variables `TENANT_ID`, `CLIENT_ID` and `CLIENT_SECRET` with its credentials. An administrator must grant the app the application permission `Sites.Read.All` (or `Sites.Selected` with access to the site), otherwise the download fails.

It reads the file location from `dpetl_extract`:

- `site`: required. Site URL (e.g. `https://contoso.sharepoint.com/sites/team`).

- `drive`: optional (defaults to the site's default library). Name of the document library, as shown in SharePoint (e.g. `Documents`).

- `item`: required. File path inside the library (e.g. `General/report.xlsx`).

## Example

Resources use `dpetl_extract` to declare how each file is downloaded. See the [complete example](example.md).

```yaml
resources:
{% include "extract.yaml" %}
```

See the [API reference](api/extract.md).
