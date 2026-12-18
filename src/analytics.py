"""Муниципальные агрегаты и методы сравнительного анализа."""

from pathlib import Path
import json

import numpy as np
import pandas as pd

from src.schema import CATEGORIES

DATA = Path(__file__).resolve().parents[1]/'data'/'processed'


def load_data():
    tables={name:pd.read_csv(DATA/f'{name}.csv',dtype={'okato':str,'municipality_id':str})
            for name in ('municipal','vacancies','osm','macro','sectors')}
    for name in ('audit','region','boundaries'):
        extension='json' if name=='audit' else 'geojson'
        tables[name]=json.loads((DATA/f'{name}.{extension}').read_text(encoding='utf-8'))
    return tables


def aggregates(municipal,vacancies,osm):
    jobs=vacancies.groupby('municipality_id').agg(vacancies=('source_id','size'),
        jobs=('work_places',lambda x:x.sum(min_count=1)),median_offer=('salary_offer','median'))
    inventory=pd.crosstab(osm.municipality_id,osm.object_type).reindex(columns=list(CATEGORIES),fill_value=0)
    frame=municipal.set_index('okato').join(jobs).join(inventory)
    frame[['vacancies',*CATEGORIES]]=frame[['vacancies',*CATEGORIES]].fillna(0).astype(int)
    frame['infrastructure']=frame[list(CATEGORIES)].sum(axis=1)
    frame['urban_pct']=100*frame.population_urban/frame.population
    frame['vacancies_per_10000']=10000*frame.vacancies/frame.population
    return frame


def specialization(vacancies):
    tab=pd.crosstab(vacancies.municipality_id,vacancies.sector)
    if tab.empty:
        return tab,pd.Series(dtype=float,name='HHI')
    share=tab.div(tab.sum(axis=1),axis=0)
    baseline=tab.sum()/tab.to_numpy().sum()
    return share.div(baseline,axis=1),share.pow(2).sum(axis=1).rename('HHI')


def ranking(frame, weights, minimizing=()):
    weights=pd.Series(weights,dtype=float)
    if weights.empty or (weights<0).any() or weights.sum()<=0:
        raise ValueError('Укажите хотя бы один положительный вес.')
    weights=weights[weights>0]
    data=frame[list(weights.index)].dropna()
    ranges=(data.max()-data.min()).replace(0,np.nan)
    normalized=(data-data.min())/ranges
    for column in set(minimizing).intersection(normalized):
        normalized[column]=1-normalized[column]
    normalized=normalized.fillna(0)
    result=pd.DataFrame({'score':normalized.dot(weights/weights.sum())},index=normalized.index)
    result['rank']=result.score.rank(ascending=False,method='min').astype(int)
    return result.sort_values(['rank','score'],ascending=[True,False]),normalized


def pareto(normalized):
    values=normalized.to_numpy()
    dominates=(values[:,None,:]>=values[None,:,:]).all(axis=2)&(values[:,None,:]>values[None,:,:]).any(axis=2)
    return pd.Series(~dominates.any(axis=0),index=normalized.index,name='pareto')


def concentration(values):
    total=values.sum(min_count=1)
    return (values/total).pow(2).sum(min_count=1) if pd.notna(total) and total>0 else np.nan
