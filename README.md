# dpetl — Data package ETL

[![Release](https://img.shields.io/pypi/v/dpetl.svg)](https://pypi.python.org/pypi/dpetl)
![Coverage](coverage.svg)

The `dpetl` is a command-line interface (CLI) tool designed to run the three ETL phases (Extract, Transform, Load).

It is designed to work alongside the [Data Package standard specification](https://datapackage.org/).

## Installation

It requires Python 3.13 or more.

```bash
# Install
pip install dpetl
poetry add dpetl

# Optional dependencies
pip install "dpetl[sql,excel]"
poetry add "dpetl[sql,excel]"

# All of them
poetry install --all-extras
```

Available extras: `aes-siv`, `email`, `excel`, `github-app`, `linktable`, `postgres` and `sql`. See the [documentation](https://splor-mg.github.io/dpetl/#optional-dependencies) for what each one is for.

## Usage

Use `dpetl --help` to inspect the CLI.

```bash
dpetl extract     # download the data (modes: api, email, cli, sql, sharepoint)
dpetl transform   # rename fields, anonymize values and export the files
dpetl load        # publish the data to a GitHub repository (or Postgres)
dpetl linktable   # build fact tables and a linktable as a new data package
```

## How it works

The CLI reads the Data Package descriptor:

- `datapackage.yaml` when running `extract` or `transform`

- `datapackage.json` when running `load` or `linktable`

Then it runs each phase on its resources, following the `dpetl_extract`, `dpetl_transform`, `dpetl_load` and `dpetl_linktable` properties declared in it.

Run the commands in order: `extract` → `transform` → `linktable` (optional) → `load`. `transform` writes the `datapackage.json` read by `load` and `linktable`, and `linktable` saves a new data package in `datapackages/<name>/` that `load` publishes with the others.

If you have more than one data package, place each one in its own subdirectory of `datapackages/`.

## Documentation

Full documentation, with a page for each phase, the descriptor details and the API reference, at <https://splor-mg.github.io/dpetl/>.
