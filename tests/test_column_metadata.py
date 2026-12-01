import json

import polars as pl
import pytest

import polarstory as ps
from polarstory.cli import main
from polarstory.diagnose import diagnostic_report


@pytest.fixture
def labeled(tmp_path):
    df = pl.DataFrame({'age': [20, 40], 'status': ['0', '1'],
                       'code': [1, 0], 'secret': ['private-A', 'private-B'],
                       'plain': [1, 2]})
    attrs = {
        'age': {'label': 'Age at entry', 'unit': 'years', 'definition': 'At index date',
                'source': 'Enrollment', 'group': 'Demographics', 'description': ''},
        'status': {'label': 'Status', 'value_labels': {'0': 'No', '1': 'Yes'}},
        'code': {'value_labels': '0 = negative; 1 = positive'},
        'secret': {'sensitive': True, 'value_labels': {'private-A': 'private-B'}},
    }
    path = tmp_path / 'cohort.parquet'
    df.write_parquet(path, metadata={'columns': json.dumps(attrs)})
    return path, df, attrs


def test_dictionary_roundtrip_and_schema_only(labeled, monkeypatch):
    path, _, attrs = labeled

    # row scan should never be needed to produce the data dictionary
    def forbidden(*args, **kwargs):
        raise AssertionError('Unexpected LazyFrame.collect')

    monkeypatch.setattr(pl.LazyFrame, 'collect', forbidden)
    assert ps.read_column_metadata(path) == attrs
    table = ps.data_dictionary(path)
    assert table['column'].to_list() == ['age', 'status', 'code', 'secret', 'plain']
    assert table.columns == ['column', 'dtype', 'label', 'sensitive', 'value_labels',
                             'unit', 'source', 'group', 'definition']
    rows = {r['column']: r for r in table.to_dicts()}
    assert rows['age']['definition'] == 'At index date'
    assert rows['status']['value_labels'] == '0 = No; 1 = Yes'
    assert rows['code']['value_labels'] == '0 = negative; 1 = positive'
    assert rows['secret']['value_labels'] == '[suppressed]'
    assert rows['plain']['label'] is None
    assert ps.data_dictionary(path, columns=['age']).columns == [
        'column', 'dtype', 'label', 'unit', 'source', 'group', 'definition']


def test_default_reports_and_manual_report(labeled):
    path, _, _ = labeled
    p = ps.profile(path, mode='quick')
    assert p.metadata['age'].label == 'Age at entry'
    assert p.metadata['secret'].sensitive
    assert p.metadata['code'].value_labels == {}
    assert p.data_dictionary.equals(ps.data_dictionary(path))
    assert set(p.frequency('status').content['value'].to_list()) == {'No', 'Yes'}
    titles = [i.title for i in p.to_report().items]
    assert titles[:3] == ['Dataset Overview', 'Data Dictionary', 'Variable Inventory']
    assert [i.title for i in p.items()][:3] == titles[:3]
    assert 'private-A' not in p.to_html()
    assert 'Data Dictionary' in ps.inspect(path).to_html()
    assert diagnostic_report(p, 'numeric').items[1].title == 'Data Dictionary'
    r = ps.Report('Custom')
    assert r.add_data_dictionary(path).content.equals(p.data_dictionary)
    assert r.add_data_dictionary(p).title == 'Data Dictionary'


def test_no_metadata_and_override(labeled, tmp_path):
    path, df, attrs = labeled
    p = ps.profile(path, metadata=None, mode='quick')
    assert not p.has_data_dictionary
    assert not p.metadata
    assert ps.data_dictionary(path, metadata=None).columns == ['column', 'dtype']
    assert 'Data Dictionary' not in [i.title for i in p.items()]
    assert not p.refresh().has_data_dictionary
    bare = tmp_path / 'bare.parquet'
    df.write_parquet(bare)
    assert not ps.profile(bare).has_data_dictionary
    assert ps.inspect(bare).data_dictionary is None
    alternate = tmp_path / 'alt.parquet'
    df.write_parquet(alternate, metadata={'my_columns': json.dumps(attrs)})
    assert not ps.profile(alternate).has_data_dictionary
    assert ps.profile(alternate, metadata='my_columns').has_data_dictionary
    assert ps.data_dictionary(df, metadata=attrs).equals(ps.data_dictionary(path))
    v = ps.Variables().set('age', label='New label').set('secret', label='Secret label')
    p = ps.profile(path, variables=v, mode='quick')
    assert p.metadata['secret'].sensitive
    assert p.data_dictionary.filter(pl.col('column') == 'age')['unit'].item() == 'years'
    assert p.data_dictionary.filter(pl.col('column') == 'age')['label'].item() == 'New label'
    assert not ps.profile(bare, variables=v).has_data_dictionary


def test_recipe_roundtrip(labeled, tmp_path):
    path, _, _ = labeled
    p = ps.profile(path, variables=ps.Variables().set('age', label='Override'), mode='quick')
    dest = p.write_spec(tmp_path / 'profile.json')
    recovered = ps.profile_from_spec(dest)
    assert recovered.data_dictionary.equals(p.data_dictionary)
    assert recovered.metadata['secret'].sensitive
    r = ps.Report('Custom')
    r.add_data_dictionary(p)
    recovered_report = ps.Report.from_spec(r.write_spec(tmp_path / 'report.json'))
    assert recovered_report.items[0].content.equals(p.data_dictionary)
    disabled = ps.profile(path, metadata=None, mode='quick')
    assert not ps.profile_from_spec(disabled.write_spec(tmp_path / 'disabled.json')).has_data_dictionary


def test_partition_metadata_and_invalid(tmp_path):
    folder = tmp_path / 'partitioned'
    folder.mkdir()
    df = pl.DataFrame({'a': [1], 'b': [2]})

    def write(name, attrs):
        df.write_parquet(folder / name, metadata={'columns': json.dumps(attrs)})

    write('a.parquet', {'a': {'label': 'A', 'sensitive': True}})
    write('b.parquet', {'b': {'unit': 'years'}})
    assert ps.data_dictionary(folder).columns == ['column', 'dtype', 'label', 'sensitive', 'unit']
    write('b.parquet', {'a': {'sensitive': False}})
    with pytest.warns(UserWarning, match='Conflicting column metadata'):
        assert ps.profile(folder).metadata['a'].sensitive
    assert not ps.profile(folder, metadata=None).has_data_dictionary
    write('b.parquet', {'b': {'sensitive': 'true'}})
    assert ps.profile(folder).metadata['b'].sensitive
    df.write_parquet(folder / 'b.parquet', metadata={'columns': '{bad JSON'})
    with pytest.warns(UserWarning, match='Unable to read Parquet metadata'):
        assert ps.data_dictionary(folder)['label'].to_list() == ['A', None]


def test_cli_and_html_escaping(labeled, tmp_path):
    path, _, _ = labeled
    dest = tmp_path / 'auto.html'
    assert main(['profile', str(path), '--mode', 'quick', '--no-open', '-o', str(dest)]) == 0
    html = dest.read_text(encoding='utf8')
    assert html.index('Data Dictionary') < html.index('Variable Inventory')
    dest = tmp_path / 'none.html'
    assert main(['profile', str(path), '--mode', 'quick', '--no-open', '--no-metadata', '-o', str(dest)]) == 0
    assert 'Data Dictionary' not in dest.read_text(encoding='utf8')
    r = ps.Report()
    r.add_data_dictionary(pl.DataFrame({'x': [1]}), metadata={'x': {'definition': '<script>x</script>'}})
    assert '&lt;script&gt;' in r.to_html()
    assert '<script>x</script>' not in r.to_html()


def test_boolean_value_labels_and_custom_fields():
    df = pl.DataFrame({'flag': [True, False], 'code': [0, 1]})
    p = ps.profile(df, mode='quick', metadata={
        'flag': {'value_labels': {True: 'Yes', False: 'No'}, 'column': 'custom'},
        'code': {'value_labels': {0: 'No', 1: 'Yes'}, 'valid_min': 0},
    })
    assert set(p.frequency('flag').content['value'].to_list()) == {'No', 'Yes'}
    assert set(p.frequency('code').content['value'].to_list()) == {'No', 'Yes'}
    assert 'metadata.column' in p.data_dictionary.columns
    assert p.data_dictionary.filter(pl.col('column') == 'code')['valid_min'].item() == '0'


def test_metadata_fields_and_freeform_kind(labeled, tmp_path):
    path, df, attrs = labeled
    attrs['age']['kind'] = 'zebra'
    attrs['status']['kind'] = 'categorical'
    attrs['age']['description'] = {'short': 'Any JSON value'}
    attrs['age']['unit'] = 12
    df.write_parquet(path, metadata={'columns': json.dumps(attrs)})
    fields = ['kind', 'definition', 'label', 'absent', 'kind']
    p = ps.profile(path, metadata=fields, mode='quick')
    assert p.data_dictionary.columns == ['column', 'dtype', 'kind', 'definition', 'label']
    assert p.data_dictionary['kind'].to_list()[:2] == ['zebra', 'categorical']
    assert p.metadata['age'].kind == 'auto'
    assert p.metadata['secret'].sensitive
    assert p.metadata['age'].label == 'Age at entry'
    assert p.metadata['age'].description is None
    assert p.refresh().data_dictionary.equals(p.data_dictionary)
    assert ps.profile_from_spec(p.write_spec(tmp_path / 'fields.json')).data_dictionary.equals(p.data_dictionary)
    assert ps.inspect(path, metadata=fields).data_dictionary.equals(p.data_dictionary)
    assert ps.Report().add_data_dictionary(path, metadata=fields).content.equals(p.data_dictionary)
    assert ps.data_dictionary(path, metadata=fields).equals(p.data_dictionary)
    assert ps.read_column_metadata(path, metadata=fields) == attrs
    assert not ps.profile(path, metadata=[], mode='quick').has_data_dictionary
    assert not ps.profile(path, metadata=['absent'], mode='quick').has_data_dictionary
    assert ps.data_dictionary(path)['unit'][0] == '12'
    assert json.loads(ps.data_dictionary(path)['description'][0]) == {'short': 'Any JSON value'}
    dest = tmp_path / 'selected.html'
    assert main(['profile', str(path), '--mode', 'quick', '--no-open', '-o', str(dest),
                 '--metadata-fields', 'kind', 'definition']) == 0
    assert 'zebra' in dest.read_text(encoding='utf8')


def test_arbitrary_metadata_values():
    df = pl.DataFrame({'x': [1]})
    raw = {'x': {'kind': ['a', 'b'], 'label': 1, 'value_labels': {'1': 2},
                 'sensitive': 'yes', 'group': {'a': 1}}}
    p = ps.profile(df, metadata=raw, mode='quick')
    assert p.metadata['x'].sensitive
    assert p.metadata['x'].value_labels == {}
    assert p.data_dictionary['kind'][0] == '["a", "b"]'
    assert p.data_dictionary['label'][0] == '1'
    assert p.data_dictionary['value_labels'][0] == '[suppressed]'
    assert ps.data_dictionary(df, metadata=raw, include_sensitive=True)['value_labels'][0] == '1 = 2'


def test_profile_constructor_and_explicit_report_dictionary(labeled):
    path, _, _ = labeled
    p = ps.Profile(path, mode='quick', metadata=['unit', 'label'])
    assert p.metadata['age'].label == 'Age at entry'
    assert p.data_dictionary.columns == ['column', 'dtype', 'unit', 'label']
    assert ps.Profile(path, metadata=None).data_dictionary.columns == ['column', 'dtype']
    p = ps.profile(path, columns=['plain'], mode='quick')
    assert not p.has_data_dictionary
    assert ps.Report().add_data_dictionary(p).content.columns == ['column', 'dtype']
