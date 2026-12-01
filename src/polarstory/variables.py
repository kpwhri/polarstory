"""Optional semantic descriptions used by reports, independent of polars dtypes."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from polarstory.columns import ColumnSelection, select_columns
from polarstory.source import DataInput, DataSource, as_source

VariableKind = Literal['auto', 'categorical', 'numeric', 'temporal', 'text', 'identifier', 'ignore']


@dataclass(frozen=True)
class Variable:
    label: str | None = None
    kind: VariableKind = 'auto'
    description: str | None = None
    sensitive: bool = False
    order: tuple[str, ...] = ()
    value_labels: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in ('auto', 'categorical', 'numeric', 'temporal', 'text', 'identifier', 'ignore'):
            raise ValueError(f'Unknown semantic kind: {self.kind}')


class _Unset:
    pass


_UNSET = _Unset()


class Variables:
    """Column metadata; selectors are expanded against a specific source schema."""

    def __init__(self) -> None:
        self._rules: list[tuple[ColumnSelection, dict[str, object]]] = []

    def set(
            self,
            columns: ColumnSelection,
            *,
            label: str | None | _Unset = _UNSET,
            kind: VariableKind | _Unset = _UNSET,
            description: str | None | _Unset = _UNSET,
            sensitive: bool | _Unset = _UNSET,
            order: list[str] | tuple[str, ...] | _Unset = _UNSET,
            value_labels: dict[str, str] | None | _Unset = _UNSET,
    ) -> Variables:
        """Add a reusable semantic-metadata rule for selected variables.
        
        Args:
            columns: Column name, sequence, or polars selector.
            label: Human-readable name for a single resolved column.
            kind: Optional semantic-type override.
            description: Description from the dataset dictionary.
            sensitive: Whether automatic reports should suppress values.
            order: Preferred category order.
            value_labels: Mapping of source codes to display labels.
        
        Returns:
            This Variables object, allowing chained configuration.
        
        """
        supplied = {key: value for key, value in {
            'label': label, 'kind': kind, 'description': description,
            'sensitive': sensitive, 'order': order, 'value_labels': value_labels,
        }.items() if value is not _UNSET}
        if 'order' in supplied:
            supplied['order'] = tuple(supplied['order'])
        if 'value_labels' in supplied:
            supplied['value_labels'] = dict(supplied['value_labels'] or {})
        # Validate kind immediately, as before.
        Variable(**supplied)
        self._rules.append((columns, supplied))
        return self

    def resolve_overrides(self, data: DataInput | DataSource) -> dict[str, dict[str, object]]:
        """Resolve only supplied fields; the last rule for each column wins."""
        source = as_source(data)
        resolved = {}
        for selection, attrs in self._rules:
            names = select_columns(source, selection)
            if attrs.get('label') is not None and len(names) != 1:
                raise ValueError('A custom label requires selection of exactly one column')
            resolved.update({name: dict(attrs) for name in names})
        return resolved

    def resolve(self, data: DataInput | DataSource) -> dict[str, Variable]:
        """Resolve configured metadata rules against an input schema.
        
        Args:
            data: polars source or supported parquet input.
        
        Returns:
            Mapping from column names to Variable metadata.
        
        """
        return {name: Variable(**attrs)
                for name, attrs in self.resolve_overrides(data).items()}
