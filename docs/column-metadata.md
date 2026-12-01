# Column Metadata and Data Dictionaries

Polarstory recognizes an optional `columns` key in a parquet file's key-value
metadata. The value is a json object keyed by the exact physical column names.

```python
import json

import polars as pl

columns = {
    'age': {
        'label': 'Age at cohort entry',
        'unit': 'years',
        'kind': 'continuous',
        'definition': 'Age on the index date',
        'source': 'Enrollment',
        'group': 'Demographics',
    },
    'diabetes': {
        'label': 'Diabetes diagnosis',
        'description': 'Diagnosis recorded before cohort entry',
        'value_labels': {0: 'No', 1: 'Yes'},
    },
    'patient_id': {'label': 'Patient identifier', 'sensitive': True},
    'score': {'value_labels': 'Higher scores indicate greater severity'},
}
df = pl.DataFrame({
    'age': [42, 53],
    'diabetes': [0, 1],
    'patient_id': ['a', 'b'], 'score': [3, 7]
})
df.write_parquet('cohort.parquet', metadata={'columns': json.dumps(columns)})
```

The physical parquet metadata map accepts string values; serialize the nested
object with `json.dumps`.

| Attribute      | Meaning                                                                         |
|----------------|---------------------------------------------------------------------------------|
| `label`        | Short human-readable label                                                      |
| `description`  | Optional longer explanation                                                     |
| `kind`         | Free-form descriptive classification, e.g. `continuous`, `categorical`, `zebra` |
| `sensitive`    | Boolean; apply existing profile value suppression                               |
| `value_labels` | Object mapping codes to strings, or free-text documentation                     |
| `unit`         | Unit of measurement (string)                                                    |
| `source`       | Source or provenance (string)                                                   |
| `group`        | Logical grouping (string)                                                       |

All fields are optional, and the listed types are suggestions, not a validation schema. json-compatible values are
displayed even if they do not match these suggestions. Additional json fields (such as `definition`,
`valid_range`, or `derived`) are preserved and displayed verbatim by key.

```python
import polarstory as ps

# schema and metadata only, with no observation scan
ps.data_dictionary('cohort.parquet').write_csv('dictionary.csv')
raw = ps.read_column_metadata('cohort.parquet')

p = ps.profile('cohort.parquet')
p.write_html('cohort.html')
p.data_dictionary
p.item('@data_dictionary')

# optional key override or disable discovery
ps.profile('cohort.parquet', metadata='my_columns')
ps.profile('cohort.parquet', metadata=None)
ps.data_dictionary('cohort.parquet', metadata=None)

# ordered list of dictionary fields from the default columns footer
ps.profile('cohort.parquet', metadata=['label', 'kind', 'definition'])
ps.data_dictionary('cohort.parquet', metadata=['unit', 'label'])

# direct mappings also work for in-memory dataframes
ps.data_dictionary(df, metadata=columns)

report = ps.Report('Cohort documentation')
report.add_data_dictionary('cohort.parquet')
report.add_data_dictionary(p)  # uses existing selection and options
report.write_html('documentation.html')
```

CLI commands
`profile`, `inspect`, and `diagnose` support `--metadata-key KEY` and
`--metadata-fields FIELD [FIELD ...]`, and `--no-metadata`. A `polarstory.toml` file can configure these actions:

```toml
[profile]
metadata_key = "columns"
read_metadata = true
# Optional: controls the dictionary fields in right-click reports
metadata_fields = ["label", "kind", "definition", "unit"]
```

### Notes

- Reports, including right-click reports, include a data dictionary when metadata is available. Empty metadata fields
  are omitted.
- `kind` is descriptive and does not change profiling behavior. A `value_labels` dictionary labels frequency values; a
  string provides documentation only.
- A field list selects dictionary fields, not the metadata used by the profiler. Omit `metadata_fields` when using a
  custom `metadata_key`.
- Sensitive value labels are hidden unless `include_sensitive=True`. Disabling metadata also disables embedded
  sensitivity settings. Do not store confidential values in metadata.
- Conflicting metadata across parquet files produces a warning and uses the first populated value, prioritizing
  sensitivity settings.
- Metadata may be lost when rewriting a parquet file; explicitly carry it forward when needed.

## Create or Edit Metadata

Use `ps.Metadata()` to build metadata for a new parquet file:

```python
md = (
    ps.Metadata()
    .add('age', label='Age', unit='years')
    .add('diabetes', value_labels={0: 'No', 1: 'Yes'})
)
df.write_parquet('cohort.parquet', metadata=md.to_dict())
```

To add or update metadata in an existing parquet file:

```python
(
    ps.Metadata('cohort.parquet')
    .add('age', label='Age at entry', description='Age on the index date')
    .add('score', unit='points')
    .write()
)
```

| Method                         | Purpose                                  |
|--------------------------------|------------------------------------------|
| `.add('age', label='Age')`     | Add or update attributes for a column    |
| `.update(columns)`             | Add or update multiple columns           |
| `.remove('age', 'unit')`       | Remove an attribute                      |
| `.remove('age')`               | Remove all metadata for a column         |
| `.to_polars()`                 | Return metadata for `df.write_parquet()` |
| `.to_columns()`                | Return the nested column dictionary      |
| `.write()`                     | Save changes to the original file        |
| `.write('documented.parquet')` | Save to a new file                       |

- Existing attributes are preserved unless overwritten or removed. Updating a `value_labels` mapping replaces it
  entirely.
- Use `ps.Metadata(path, key='my_columns')` for a custom metadata key.
- Writing to an existing destination other than the source requires `overwrite=True`.

### In-place editing

By default, `write(inplace=False)` copies the file and replaces it atomically,
requiring temporary disk space approximately equal to the file size.
`inplace=True` updates only the footer, without copying or decoding data.

```python
ps.Metadata('cohort.parquet').add('age', label='Age').write(inplace=True)
```

!!! warning "In-place metadata updates"
    In-place updates are not atomic! An interrupted write, system failure,
    or concurrent file access may corrupt the parquet file.

    - Maintain a backup before using `inplace=True`.
    - Ensure exclusive access to the file during the update.
    - Use the default `inplace=False` for safer, atomic file replacement.
