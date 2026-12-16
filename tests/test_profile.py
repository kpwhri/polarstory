import polars as pl
import polars.selectors as cs
import pytest

import polarstory as ps


def test_profile_columns(df):
    result = ps.profile(df, columns=cs.starts_with('ins_'))
    assert result.columns == ('ins_medicaid',)
    assert result.variable('ins_medicaid').kind == 'categorical'


def test_profile_no_charts_quick(df):
    result = ps.profile(df, mode='quick')
    assert all(item.kind != 'chart' for item in result.items())


def test_profile_output(df, tmp_path):
    path = ps.profile(df, max_columns=2).write_html(tmp_path / 'profile.html')
    html = path.read_text()
    assert '<!doctype html>' in html
    assert '<svg' in html
    assert 'enctype' in html
    assert '<script' not in html


def test_profile_limited_columns(df):
    result = ps.profile(df, exclude=['age'], max_columns=2)
    assert result.columns == ('enctype', 'ins_medicaid')
    with pytest.raises(ValueError):
        result.variable('age')


def test_full_mode_is_available(df):
    p = ps.profile(df, mode='full')
    assert p.mode == 'full'
    assert p.missingness_patterns().kind == 'table'


def test_profile_refresh(df):
    result = ps.profile(df, mode='quick')
    result.variable('enctype')
    assert result.refresh()._variables == {}


def test_empty_dataset():
    empty = pl.DataFrame(schema={'age': pl.Float64, 'enctype': pl.String})
    p = ps.profile(empty)
    assert p.overview['rows'].item() == 0
    assert p.variable('age').table['finite_count'].item() == 0
    assert '<!doctype html>' in p.to_html()


def test_profile_rejects_invalid_batch_size(df):
    with pytest.raises(ValueError, match='batch_size'):
        ps.ProfileOptions(batch_size=0)


def test_profile_accepts_metadata_object():
    df = pl.DataFrame({'id': [1, 2, 3]})
    md = ps.Metadata().add('id', label='A new ID')

    direct = ps.profile(df, metadata=md)
    mapping = ps.profile(df, metadata=md.to_columns())

    assert direct.column_metadata == mapping.column_metadata
    assert direct.metadata['id'].label == 'A new ID'
    assert direct.has_data_dictionary
    assert 'Data Dictionary' in direct.to_html()


def test_profile_ignores_unknown_metadata_columns():
    df = pl.DataFrame({'id': [1, 2, 3]})
    md = ps.Metadata().add('missing_id', label='Unknown')

    p = ps.profile(df, metadata=md)

    assert p.column_metadata == {}
    assert p.metadata == {}
    assert not p.has_data_dictionary
