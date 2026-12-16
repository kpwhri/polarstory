# Changelog

Notable changes to `polarstory` are recorded here, following [Keep a Changelog](https://keepachangelog.com/)
and [Semantic Versioning](https://semver.org/).

The versions below outline the intended release series. Release dates and version links will be added when published.

## [Unreleased]

## [1.2.5] - 2026-12-15

### Added

- Better `metadata` testing, and ability to just pass in metadata object

## [1.2.4] - 2026-12-01

### Fixed

- Fix display issue on `Data Dictionary` where anywhere wrapping caused small columns
- Allow report to expand up to 95% of screen width

## [1.2.3] - 2026-11-30

### Added

- Support for accepting column metadata, especially labels, etc. in parquet files.
- Column metadata can be used to generate data dictionaries (added to reports, inspections, etc.)
- Added parquet metadata insertion (and helpers to add metadata to polars output)
- Metadata documentation

## [1.2.2] - 2026-11-24

### Added

- Support for great_tables via `add_great_table` + tests
- Documentation and examples for `add_great_table` and `add_html`
- Example python script and notebook (primarily for testing appearance across versions)

## [1.2.1] - 2026-11-17

### Added

- Don't open a window when right-click launching in Windows, attempt error handling if fails (e.g., non-parquet file)
- Theoretical integration with MacOS and linux + docs
- `Report.add_chart` accepts `plotnine` and `altair` plots

### Fixed

- Prevent Variable Explorer from interacting with VS Code themes

## [1.2.0] - 2026-11-16

### Added

- Right-click Windows integration for parquet files + tests
- Generated documentation with mkdocs

## [1.1.0] - 2026-11-16

### Added

- Integrate the VS Code polarstory extension into this repo (exclude from wheel)

## [1.0.0] - 2026-11-16

### Added

- polars dataset profiling, variable exploration, and descriptive statistics
- Standalone html reports with tables and charts
- Dataset comparison, data-quality diagnostics, and cli

[Unreleased]: https://github.com/kpwhri/polarstory/compare/v1.2.5...HEAD
[1.2.5]: https://github.com/kpwhri/polarstory/compare/v1.2.4...v1.2.5
[1.2.4]: https://github.com/kpwhri/polarstory/compare/v1.2.3...v1.2.4
[1.2.3]: https://github.com/kpwhri/polarstory/compare/v1.2.2...v1.2.3
[1.2.2]: https://github.com/kpwhri/polarstory/compare/v1.2.1...v1.2.2
[1.2.1]: https://github.com/kpwhri/polarstory/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/kpwhri/polarstory/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/kpwhri/polarstory/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/kpwhri/polarstory/releases/tag/v1.0.0