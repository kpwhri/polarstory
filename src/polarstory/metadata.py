"""Polars-native, schema-only column documentation stored in Parquet footers."""
from __future__ import annotations

import json
import warnings
from collections.abc import Mapping, Sequence
from typing import TypeAlias

import polars as pl

from polarstory.columns import ColumnSelection, select_columns
from polarstory.metadata_editor import Metadata
from polarstory.source import DataInput, DataSource, as_source
from polarstory.variables import Variable

DEFAULT_METADATA_KEY = 'columns'
MetadataInput: TypeAlias = str | Sequence[str] | Mapping[str, Mapping[str, object]] | Metadata | None
ColumnMetadata: TypeAlias = dict[str, dict[str, object]]
_FIELDS = ('label', 'description', 'kind', 'sensitive', 'value_labels', 'unit', 'source', 'group')


def _populated(value: object) -> bool:
    return value is not None and (not isinstance(value, (str, dict, list, tuple)) or bool(value))


def metadata_fields(metadata: MetadataInput) -> list[str] | None:
    """Return the optional ordered display selection; strings are footer keys."""
    if isinstance(metadata, Sequence) and not isinstance(metadata, str):
        if not all(isinstance(name, str) for name in metadata):
            raise TypeError('metadata field names must be strings')
        return list(dict.fromkeys(metadata))
    return None


def _sensitive(value: object) -> bool:
    # A nonempty, non-Boolean designation is ambiguous: suppress conservatively.
    return value is True or (type(value) is not bool and _populated(value))


def _warn(message: str) -> None:
    warnings.warn(message, UserWarning, stacklevel=3)


def _normalize(raw: object, *, origin: str) -> ColumnMetadata:
    """Read the mapping structure without imposing types on its attributes."""
    if not isinstance(raw, Mapping):
        _warn(f'{origin}: ignoring column metadata that is not an object')
        return {}
    output = {}
    for name, attrs in raw.items():
        if not isinstance(name, str) or not isinstance(attrs, Mapping):
            _warn(f'{origin}: ignoring column metadata entry {name!r} (expected an object)')
            continue
        # Direct Python mappings follow the same JSON key convention as footers.
        # Do not validate or coerce the contents of individual metadata fields.
        output[name] = json.loads(json.dumps(dict(attrs), ensure_ascii=False, default=str))
    return output


def read_column_metadata(data: DataInput | DataSource, *,
                         metadata: MetadataInput = DEFAULT_METADATA_KEY) -> ColumnMetadata:
    """Read the raw mapping, including fields hidden from dictionary display.

    A field sequence selects the default footer key; it does not filter this
    raw reader. Missing keys are normal. Unreadable structures warn and skip.
    Conflicts retain the first populated value in sorted path order, except
    that sensitivity is conservative across all partitions.
    """
    if metadata is None:
        return {}
    source = as_source(data)
    if metadata_fields(metadata) is not None:
        metadata = DEFAULT_METADATA_KEY
    if isinstance(metadata, Metadata):
        merged = _normalize(metadata.to_columns(), origin='column metadata')
    elif isinstance(metadata, Mapping):
        merged = _normalize(metadata, origin='column metadata')
    elif isinstance(metadata, str) and metadata:
        merged = {}
        for path in sorted(source.paths, key=str):
            try:
                raw = pl.read_parquet_metadata(path).get(metadata)
                if raw is None:
                    continue
                parsed = json.loads(raw)
            except (OSError, TypeError, ValueError, pl.exceptions.PolarsError, AttributeError) as exc:
                _warn(f'Unable to read Parquet metadata key {metadata!r} in {path}: {exc}')
                continue
            incoming = _normalize(parsed, origin=str(path))
            for name, attrs in incoming.items():
                current = merged.setdefault(name, {})
                for key, value in attrs.items():
                    if key not in current or not _populated(current[key]):
                        current[key] = value
                    elif _populated(value) and (current[key] != value or
                                                type(current[key]) is not type(value)):
                        _warn(f'Conflicting column metadata: {name}.{key} in {path}; '
                              'using first populated value unless sensitivity requires suppression')
                        if key == 'sensitive' and _sensitive(value) and not _sensitive(current[key]):
                            current[key] = value
    else:
        raise TypeError('metadata must be a footer key, field sequence, column mapping, or None')
    known = set(source.schema.names())
    return {name: attrs for name, attrs in merged.items() if name in known}


def semantic_variables(metadata: ColumnMetadata, schema: pl.Schema) -> dict[str, Variable]:
    """Use compatible display hints; stored kind is descriptive, not a rule."""
    result = {}
    for name, attrs in metadata.items():
        raw_labels = attrs.get('value_labels')
        labels = ({str(code): label for code, label in raw_labels.items()
                   if isinstance(label, str)} if isinstance(raw_labels, dict) else {})
        if schema[name] == pl.Boolean:
            for json_code, python_code in (('true', 'True'), ('false', 'False')):
                if json_code in labels:
                    labels.setdefault(python_code, labels.pop(json_code))
        label, description = attrs.get('label'), attrs.get('description')
        result[name] = Variable(
            label=label if isinstance(label, str) else None,
            description=description if isinstance(description, str) else None,
            sensitive=_sensitive(attrs.get('sensitive')),
            value_labels=labels,
        )
    return result


def merge_dictionary_metadata(raw: ColumnMetadata,
                              overrides: Mapping[str, Mapping[str, object]]) -> ColumnMetadata:
    """Apply only explicit semantic overrides, preserving arbitrary attributes."""
    output = {name: dict(attrs) for name, attrs in raw.items()}
    for name, attrs in overrides.items():
        for key, value in attrs.items():
            # Only recognized dictionary fields receive explicit overrides.
            if key not in _FIELDS:
                continue
            if name in output or _populated(value):
                output.setdefault(name, {})[key] = value
    return output


def has_column_metadata(metadata: ColumnMetadata, names: Sequence[str],
                        fields: Sequence[str] | None = None) -> bool:
    return any(_populated(value) for name in names
               for key, value in metadata.get(name, {}).items()
               if fields is None or key in fields)


def _display(value: object, *, field: str) -> str | None:
    if not _populated(value):
        return None
    if isinstance(value, str):
        return value
    if field == 'value_labels' and isinstance(value, dict):
        return '; '.join(f'{code} = {label}' for code, label in value.items())
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return json.dumps(value, ensure_ascii=False, default=str)


def dictionary_df(schema: pl.Schema, names: Sequence[str], metadata: ColumnMetadata,
                  *, include_sensitive: bool = False,
                  fields: Sequence[str] | None = None) -> pl.DataFrame:
    """One row per selected column, only populated metadata fields as columns."""
    names = list(names)
    populated = {key for name in names for key, value in metadata.get(name, {}).items()
                 if _populated(value)}
    if fields is None:
        ordered = [key for key in _FIELDS if key in populated]
        ordered.extend(sorted(populated - set(_FIELDS)))
    else:
        ordered = [key for key in dict.fromkeys(fields) if key in populated]
    # Keep the actual schema columns authoritative even for custom name collisions.
    used = {'column', 'dtype'}
    headers = {}
    for key in ordered:
        header = key
        while header in used:
            header = 'metadata.' + header
        used.add(header)
        headers[key] = header
    records = []
    for name in names:
        attrs = metadata.get(name, {})
        row = {'column': name, 'dtype': str(schema[name])}
        for key in ordered:
            if key == 'value_labels' and _sensitive(attrs.get('sensitive')) and not include_sensitive:
                row[headers[key]] = ('[suppressed]' if _populated(attrs.get(key)) else None)
            else:
                row[headers[key]] = _display(attrs.get(key), field=key)
        records.append(row)
    return pl.DataFrame(records, schema={key: pl.String for key in ('column', 'dtype', *headers.values())})


def data_dictionary(data: DataInput | DataSource, *,
                    metadata: MetadataInput = DEFAULT_METADATA_KEY,
                    columns: ColumnSelection | None = None,
                    include_sensitive: bool = False) -> pl.DataFrame:
    """Describe a dataset's columns without collecting any observations.

    The result is a flat, CSV-friendly Polars DataFrame. All selected columns
    appear, even if undocumented; metadata attributes appear only if populated.
    """
    source = as_source(data)
    raw = read_column_metadata(source, metadata=metadata)
    names = select_columns(source, columns)
    return dictionary_df(source.schema, names, raw, include_sensitive=include_sensitive,
                         fields=metadata_fields(metadata))
