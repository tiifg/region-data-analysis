import pandas as pd
import pytest

from src.analytics import aggregates, concentration, load_data, pareto, ranking, specialization
from src.maps import build_map


def test_snapshot_reconciles():
    d=load_data()
    s=aggregates(d['municipal'],d['vacancies'],d['osm'])
    assert len(s)==23 and s.index.is_unique
    assert s.population.sum()==971139
    assert s.vacancies.sum()==d['vacancies'].municipality_id.notna().sum()
    assert s.infrastructure.sum()==d['osm'].municipality_id.notna().sum()
    assert d['vacancies'].source_id.is_unique
    assert d['osm'].source_id.is_unique
    assert d['vacancies'].latitude.notna().eq(d['vacancies'].data_quality_status.eq('mapped')).all()
    assert len(d['boundaries']['features'])==len(s)


def test_lq_hhi():
    data=pd.DataFrame({'municipality_id':['a','a','b','b'],'sector':['x','x','x','y']})
    lq,hhi=specialization(data)
    assert lq.loc['a','x']==pytest.approx(4/3)
    assert lq.loc['a','y']==0
    assert hhi['a']==1 and hhi['b']==.5
    assert concentration(pd.Series([3,1]))==.625


def test_ranking_weights_missing_and_pareto():
    data=pd.DataFrame({'up':[5,1,3,None],'down':[3,1,4,0]},index=list('abcd'))
    scores,norm=ranking(data,{'up':10,'down':1},['down'])
    assert list(scores.index)==list('acb')
    assert pareto(norm).to_dict()=={'a':True,'b':True,'c':False}
    reversed_scores,_=ranking(data,{'up':1,'down':10},['down'])
    assert reversed_scores.index[0]=='b'
    with pytest.raises(ValueError):
        ranking(data,{'up':0})


def test_map_missing_value_and_layers():
    d=load_data()
    s=aggregates(d['municipal'],d['vacancies'],d['osm'])
    s.loc['81401','wage']=float('nan')
    diagram,points=build_map(d['boundaries'],d['region'],s,d['osm'],d['vacancies'],
                                '81401',['vacancy','bank','atm'],'wage','')
    markup=diagram.get_root().render()
    assert 'Нет данных' in markup and '#dedbdc' in markup and 'markerClusterGroup' in markup
    assert set(points.object_type)=={'vacancy','bank','atm'}
    assert points.municipality_id.eq('81401').all()
