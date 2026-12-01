# Variable Metadata API

Document dataset columns and configure how they are profiled.

Use [column metadata](../../column-metadata.md) to create, read and edit documentation stored in parquet files. See the [metadata convention](../../column-metadata-convention.md) for recommended attributes.

Use [`Variables.set()`](variables-set.md) to configure analytical types, labels and other profiling settings.

| API | Description |
| --- | --- |
| [`Variables`](variables.md) | Column metadata; selectors are expanded against a specific source schema |
| [`Variable`](variable.md) | API definition and return type |
| [`Variables.set`](variables-set.md) | Add a reusable semantic-metadata rule for selected variables |
| [`Variables.resolve`](variables-resolve.md) | Resolve configured metadata rules against an input schema |

## Parquet Metadata

| API | Purpose |
| --- | --- |
| `ps.Metadata()` | Build metadata for a new parquet file |
| `ps.Metadata(path)` | Edit metadata in an existing file |
| `ps.read_column_metadata(path)` | Read the nested column dictionary |
| `ps.data_dictionary(path)` | Generate a dictionary as a polars dataframe |
| `Report.add_data_dictionary(path)` | Add a dictionary to a report |

See [Working with column metadata](../../column-metadata.md) for examples.
