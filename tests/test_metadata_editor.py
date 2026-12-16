import json

import polars as pl
import pytest
from polarstory.parquet_footer import read_footer, _split

import polarstory as ps


def footer_parts(path):
    with path.open('rb') as f:
        offset, footer = read_footer(f)
        f.seek(0)
        prefix = f.read(offset)
    fields, entries = _split(footer)
    return prefix, {fid: (typ, raw) for fid, typ, raw in fields if fid != 5}, {key: raw for key, _, raw in entries}


def test_editor_round_trip(tmp_path):
    path = tmp_path / 'input.parquet'
    df = pl.DataFrame({'age': [1, 2, None], 'flag': [True, False, None]})
    df.write_parquet(path, row_group_size=1,
                     metadata={'unrelated': 'keep', 'columns': json.dumps({'age': {'unit': 'years'}})})
    prefix, fields, entries = footer_parts(path)
    original = path.read_bytes()
    editor = ps.Metadata(path).add('age', label='Age', kind='zebra').add('flag',
                                                                         value_labels={True: 'Yes', False: 'No'})
    assert path.read_bytes() == original
    assert editor.to_columns()['age'] == {'unit': 'years', 'label': 'Age', 'kind': 'zebra'}
    assert editor.write() == path
    assert pl.read_parquet(path).equals(df)
    assert pl.read_parquet_metadata(path)['unrelated'] == 'keep'
    assert ps.read_column_metadata(path)['age']['kind'] == 'zebra'
    new_prefix, new_fields, new_entries = footer_parts(path)
    assert new_prefix == prefix
    assert new_fields == fields
    assert {k: v for k, v in new_entries.items() if k != b'columns'} == {k: v for k, v in entries.items() if
                                                                         k != b'columns'}
    editor.remove('age', 'label').write()
    assert 'label' not in ps.read_column_metadata(path)['age']


def test_new_key_and_copy(tmp_path):
    path = tmp_path / 'input.parquet'
    out = tmp_path / 'output.parquet'
    df = pl.DataFrame({'x': [1, 2]})
    df.write_parquet(path)
    original = path.read_bytes()
    editor = ps.Metadata(path, key='custom').update({'x': {'definition': 'x'}})
    editor.write(out)
    assert path.read_bytes() == original
    assert pl.read_parquet(out).equals(df)
    assert json.loads(pl.read_parquet_metadata(out)['custom']) == {'x': {'definition': 'x'}}
    with pytest.raises(FileExistsError):
        editor.write(out)
    editor.remove('x').write(out, overwrite=True)
    assert 'custom' not in pl.read_parquet_metadata(out)


def test_stale_and_malformed(tmp_path):
    path = tmp_path / 'input.parquet'
    df = pl.DataFrame({'x': [1]})
    df.write_parquet(path)
    editor = ps.Metadata(path).add('x', label='x')
    ps.Metadata(path).add('x', label='changed').write()
    with pytest.raises(RuntimeError, match='changed'):
        editor.write()
    df.write_parquet(path, metadata={'columns': 'not json'})
    original = path.read_bytes()
    with pytest.raises(ValueError):
        ps.Metadata(path)
    assert path.read_bytes() == original


def test_failed_publication_preserves_original(tmp_path, monkeypatch):
    path = tmp_path / 'input.parquet'
    pl.DataFrame({'x': [1]}).write_parquet(path)
    original = path.read_bytes()
    editor = ps.Metadata(path).add('x', label='x')

    def fail(*args):
        raise OSError('publication failed')

    monkeypatch.setattr('polarstory.metadata_editor.os.replace', fail)
    with pytest.raises(OSError, match='publication failed'):
        editor.write()
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_builder(tmp_path):
    editor = ps.Metadata().add('age', label='Age', kind='zebra').add('flag', value_labels={0: 'No', 1: 'Yes'})
    expected = {'age': {'label': 'Age', 'kind': 'zebra'},
                'flag': {'value_labels': {'0': 'No', '1': 'Yes'}}}
    assert set(editor.to_polars()) == {'columns'}
    assert json.loads(editor.to_polars()['columns']) == expected
    copy = editor.to_columns()
    copy['age']['label'] = 'changed'
    assert editor.to_columns()['age']['label'] == 'Age'
    path = tmp_path / 'builder.parquet'
    df = pl.DataFrame({'age': [1], 'flag': [0]})
    df.write_parquet(path, metadata=editor.to_polars())
    assert pl.read_parquet(path).equals(df)
    assert ps.read_column_metadata(path) == expected
    assert ps.Metadata(key='custom').to_polars() == {'custom': '{}'}

    custom_path = tmp_path / 'custom.parquet'
    custom_editor = ps.Metadata(key='custom').add('age', label='Age')
    df.write_parquet(custom_path, metadata=custom_editor.to_polars())
    assert pl.read_parquet_metadata(custom_path)['custom'] == '{"age":{"label":"Age"}}'
    with pytest.raises(ValueError, match='No source'):
        editor.write(path)


def test_to_polars_with_existing_metadata(tmp_path):
    source = tmp_path / 'source.parquet'
    output = tmp_path / 'output.parquet'
    df = pl.DataFrame({'age': [1, 2], 'height': [160, 175]})
    original_columns = {'age': {'unit': 'years'}, 'height': {'unit': 'cm'}}
    df.write_parquet(source, metadata={'unrelated': 'keep', 'columns': json.dumps(original_columns)})
    original = source.read_bytes()

    editor = ps.Metadata(source).add('age', label='Age').add('height', label='Height')
    expected = {'age': {'unit': 'years', 'label': 'Age'},
                'height': {'unit': 'cm', 'label': 'Height'}}
    df.write_parquet(output, metadata=editor.to_polars())

    assert pl.read_parquet(output).equals(df)
    assert ps.read_column_metadata(output) == expected
    assert source.read_bytes() == original
    assert ps.read_column_metadata(source) == original_columns


def test_inplace_growth_and_shrink(tmp_path):
    path = tmp_path / 'input.parquet'
    df = pl.DataFrame({'x': [1, 2, None]})
    df.write_parquet(path, metadata={'unrelated': 'keep'})
    prefix, fields, entries = footer_parts(path)
    inode = path.stat().st_ino
    editor = ps.Metadata(path).add('x', label='long' * 1000)
    with pytest.raises(ValueError, match='original source'):
        editor.write(tmp_path / 'other.parquet', inplace=True)
    editor.write(inplace=True)
    big = path.stat().st_size
    assert ps.read_column_metadata(path)['x']['label'] == 'long' * 1000
    editor.add('x', label='short').write(inplace=True)
    assert path.stat().st_size < big
    assert path.stat().st_ino == inode
    assert pl.read_parquet(path).equals(df)
    assert ps.read_column_metadata(path)['x']['label'] == 'short'
    new_prefix, new_fields, new_entries = footer_parts(path)
    assert (prefix, fields) == (new_prefix, new_fields)
    assert {k: v for k, v in new_entries.items() if k != b'columns'} == entries
    assert list(tmp_path.iterdir()) == [path]


def test_inplace_recoverable_failure(tmp_path, monkeypatch):
    path = tmp_path / 'input.parquet'
    pl.DataFrame({'x': [1]}).write_parquet(path)
    original = path.read_bytes()
    editor = ps.Metadata(path).add('x', label='x')
    import os
    fsync = os.fsync
    calls = 0

    def fail_once(fd):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError('simulated sync failure')
        fsync(fd)

    monkeypatch.setattr('polarstory.metadata_editor.os.fsync', fail_once)
    with pytest.raises(OSError, match='simulated'):
        editor.write(inplace=True)
    assert path.read_bytes() == original
    editor.write(inplace=True)
    assert ps.read_column_metadata(path)['x']['label'] == 'x'


def test_inplace_stat_fstat_ctime_mismatch(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace

    path = tmp_path / 'input.parquet'
    df = pl.DataFrame({'x': [1, 2]})
    df.write_parquet(path)
    editor = ps.Metadata(path).add('x', label='x')
    fstat = os.fstat

    def different_ctime(fd):
        info = fstat(fd)
        return SimpleNamespace(
            st_dev=info.st_dev, st_ino=info.st_ino, st_size=info.st_size,
            st_mtime_ns=info.st_mtime_ns, st_ctime_ns=info.st_ctime_ns + 1000,
        )

    with monkeypatch.context() as m:
        m.setattr('polarstory.metadata_editor.os.fstat', different_ctime)
        editor.write(inplace=True)
    assert pl.read_parquet(path).equals(df)
    assert ps.read_column_metadata(path)['x']['label'] == 'x'


def test_inplace_rejects_stale_editor(tmp_path):
    path = tmp_path / 'input.parquet'
    df = pl.DataFrame({'x': [1, 2]})
    df.write_parquet(path)
    stale = ps.Metadata(path).add('x', label='stale')
    ps.Metadata(path).add('x', label='new').write(inplace=True)
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match='changed'):
        stale.write(inplace=True)
    assert path.read_bytes() == original
    assert pl.read_parquet(path).equals(df)
