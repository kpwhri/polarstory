"""Create a parquet dataset with column metadata and generate a report."""

import argparse
import json
import random as rng
import webbrowser
from datetime import datetime
from pathlib import Path

import polars as pl

import polarstory as ps


def main(label='', n=250, outdir=Path('reports')):
    """Generate, document, and explore a synthetic cohort."""

    outdir.mkdir(parents=True, exist_ok=True)
    label = label or datetime.now().strftime('%Y%m%d_%H%M%S')
    parquet_path = outdir / f'cohort-{label}.parquet'
    report_path = outdir / f'cohort-{label}.html'

    # generate sample data
    df = pl.DataFrame({
        'patient_id': range(1, n + 1),
        'age': [rng.randint(18, 90) for _ in range(n)],
        'sex_admin': [rng.choice(['F', 'M']) for _ in range(n)],
        'encounter_type': [
            rng.choices(['Outpatient', 'Inpatient', 'Emergency'], weights=[65, 20, 15])[0]
            for _ in range(n)
        ],
        'length_of_stay': [
            None if rng.random() < 0.1 else round(rng.uniform(0, 12), 1)
            for _ in range(n)
        ],
        'diabetes': [rng.choices([0, 1], weights=[80, 20])[0] for _ in range(n)],
    })

    # document the columns
    columns = {
        'patient_id': {
            'label': 'Patient identifier',
            'kind': 'identifier',
            'sensitive': True,
        },
        'age': {
            'label': 'Age',
            'description': 'Age at encounter',
            'kind': 'continuous',
            'unit': 'years',
            'group': 'Demographics',
        },
        'sex_admin': {
            'label': 'Administrative sex',
            'kind': 'categorical',
            'value_labels': {'F': 'Female', 'M': 'Male'},
            'group': 'Demographics',
        },
        'encounter_type': {
            'label': 'Encounter type',
            'kind': 'categorical',
            'value_labels': 'Outpatient, inpatient, or emergency',
            'group': 'Encounters',
        },
        'length_of_stay': {
            'label': 'Length of stay',
            'description': 'Encounter duration; null if unavailable',
            'kind': 'continuous',
            'unit': 'days',
            'group': 'Encounters',
        },
        'diabetes': {
            'label': 'Diabetes diagnosis',
            'definition': 'Diabetes documented before the encounter',
            'kind': 'binary',
            'value_labels': {0: 'No', 1: 'Yes'},
            'group': 'Comorbidities',
        },
    }

    # write data and metadata
    df.write_parquet(parquet_path, metadata={'columns': json.dumps(columns)})

    # read the saved data and metadata
    df = pl.read_parquet(parquet_path)
    metadata = ps.read_column_metadata(parquet_path)
    print(json.dumps(metadata, indent=2))

    # inspect the dictionary without scanning observations
    dictionary_df = ps.data_dictionary(parquet_path)
    print(dictionary_df)

    # summarize encounters
    summary_df = (
        df.group_by('encounter_type')
        .agg(
            count=pl.len(),
            mean_age=pl.col('age').mean(),
            mean_stay=pl.col('length_of_stay').mean(),
        )
        .sort('encounter_type')
    )

    # create a report from the saved parquet file
    report = ps.Report(
        'Synthetic cohort report',
        subtitle=f'{df.height} synthetic patients',
    )
    report.add_text(
        'This report uses simulated data, not actual patient records. '
        'The data dictionary is generated from metadata stored in the parquet file.',
        title='About this report',
    )
    report.add_data_dictionary(parquet_path)
    report.add_table(summary_df, title='Encounter characteristics')

    # save and open the report
    path = report.write_html(report_path).resolve()
    print(f'Data saved to: {parquet_path.resolve()}')
    print(f'Report saved to: {path}')
    webbrowser.open(path.as_uri())


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', default='',
                        help='Label appended to output filenames.')
    parser.add_argument('--n', default=250, type=int,
                        help='Number of samples to generate.')
    parser.add_argument('--outdir', default=Path('reports'), type=Path,
                        help='Output directory.')
    args = parser.parse_args()
    main(label=args.label, n=args.n, outdir=args.outdir)
