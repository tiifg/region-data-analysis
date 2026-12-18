"""Экономический атлас Республики Бурятия."""

from pathlib import Path
import json

import pandas as pd
import plotly.express as px
import streamlit as st
from streamlit.components.v1 import html

from src.analytics import aggregates, concentration, load_data, pareto, ranking, specialization
from src.catalog import source_catalog
from src.maps import build_map, display
from src.schema import CATEGORIES, LABELS, THEMATIC

st.set_page_config(page_title='Экономический атлас Бурятии',layout='wide')
ROOT=Path(__file__).resolve().parent
ALL='Вся республика'
BLUE='#315674'
WINE='#8a3447'

st.markdown("""
<style>
[data-testid=stSidebar] {border-right:1px solid #dfe6ee}
[data-testid=stMainBlockContainer] {padding-top:2rem;max-width:1280px}
[data-testid=stMetric] {background:#f5f7fa;border:1px solid #e0e6ee;border-radius:10px;padding:13px 15px}
[data-testid=stMetricValue]{font-weight:730;font-variant-numeric:tabular-nums}
.hero {background:linear-gradient(112deg,#172e4b,#284a65);color:#fff;border-radius:12px;padding:32px 38px;margin-bottom:23px}
.hero h1 {font-size:clamp(2rem,4vw,3rem);line-height:1.04;margin:0 0 11px;color:#fff;letter-spacing:-.04em;padding:0}
.hero p {margin:0;color:#e3ebf2;max-width:650px;font-size:1.03rem}
[data-testid=stSidebar] h2 {font-size:1.4rem;line-height:1.12;padding:.2rem 0 .4rem}
</style>
""",unsafe_allow_html=True)


@st.cache_data(show_spinner=False)
def snapshot(version):
    d=load_data()
    return d,aggregates(d['municipal'],d['vacancies'],d['osm'])


try:
    stamp=tuple(f.stat().st_mtime_ns for f in sorted((ROOT/'data'/'processed').glob('*')))
    data, summary=snapshot(stamp)
except (OSError,ValueError,KeyError) as error:
    st.error(f'Не удалось открыть сохранённые данные. {error}')
    st.stop()

vac=data['vacancies']
osm=data['osm']
vac_date=str(vac.collection_date.iloc[0])[:10]
osm_date=str(data['audit']['osm']['timestamp'])[:10]
labels={**LABELS,'name':'Название','object_type':'Категория','municipality_name':'Муниципалитет',
        'source':'Источник','data_quality_status':'Качество привязки','sector':'Специализация',
        'employer':'Работодатель','salary_min':'Зарплата от','salary_max':'Зарплата до',
        'work_places':'Рабочие места','observation_date':'Дата публикации'}
name_to_code={name:code for code,name in summary.municipality.items()}
places=sorted(name_to_code)
periods={'population':'01.01.2025','urban_pct':'01.01.2025','vacancies':vac_date,'jobs':vac_date,
         'median_offer':vac_date,'vacancies_per_10000':vac_date,'infrastructure':osm_date,
         **{k:osm_date for k in CATEGORIES}}
for key in ('wage','invest','msp','registered'):
    years=summary[key+'_year'].dropna()
    periods[key]=str(int(years.iloc[0])) if len(years) else 'нет данных'


def metric(label,value,period=None,precision=0):
    st.metric(label,display(value,precision))
    if period: st.caption(period)


def bar(frame,x,y,horizontal=False):
    fig=px.bar(frame,x=y if horizontal else x,y=x if horizontal else y,orientation='h' if horizontal else 'v',
               color_discrete_sequence=[BLUE],labels=labels)
    fig.update_layout(margin=dict(l=12,r=10,t=8,b=8),height=350,showlegend=False)
    if horizontal: fig.update_yaxes(autorange='reversed')
    st.plotly_chart(fig,width='stretch')


def csv_download(frame,filename,key,label='Скачать CSV'):
    st.download_button(label,frame.to_csv(index=False).encode('utf-8-sig'),filename,
                       mime='text/csv',key=key,on_click='ignore')


def table(frame,columns=None,index=False):
    st.dataframe((frame if columns is None else frame[columns]).rename(columns=labels),hide_index=not index,
                 width='stretch')


def select_place(label='Территория',key='territory'):
    return name_to_code.get(st.selectbox(label,[ALL,*places],key=key))


def local(frame,code):
    return frame if code is None else frame[frame.municipality_id.eq(code)]


@st.cache_data(show_spinner=False,max_entries=20)
def map_html(version,code,kinds,metric,query,data_selector):
    d,snapshot_summary=snapshot(version)
    objects=d['osm']
    offers=d['vacancies']
    if data_selector=='osm': offers=offers.iloc[:0]
    mapview,points=build_map(d['boundaries'],d['region'],snapshot_summary,objects,offers,code,kinds,metric,query)
    return mapview.get_root().render(),points


def show_map(code=None,kinds=(),metric_key=None,query='',osm_only=False,height=565):
    rendered,points=map_html(stamp,code,tuple(kinds),metric_key,query,'osm' if osm_only else 'all')
    if hasattr(st,'iframe'):
        st.iframe(rendered,height=height)
    else:
        html(rendered,height=height)
    return points


def overview():
    st.markdown('<div class="hero"><h1>Экономическая активность Бурятии</h1>'
                '<p>Атлас рынка труда, инфраструктуры и муниципальной экономики на основе открытых данных.</p></div>',
                unsafe_allow_html=True)
    series=data['macro']
    latest=series[series.indicator.eq('grp')].sort_values('year').iloc[-1]
    cols=st.columns(3)
    for i,(label,v,p,digits) in enumerate([
        ('Население',summary.population.sum(),periods['population'],0),
        ('Муниципалитеты',len(summary),periods['population'],0),
        ('Карточки вакансий',len(vac),vac_date,0),
        ('Заявлено рабочих мест',vac.work_places.sum(min_count=1),vac_date,0),
        ('Экономические объекты OSM',len(osm),osm_date,0),
        ('ВРП в текущих ценах, млрд ₽',latest.value/1000,str(latest.year),1)]):
        with cols[i%3]: metric(label,v,p,digits)

    st.subheader('Валовой региональный продукт')
    left,right=st.columns(2)
    for column,ind,axis,value_transform in [
        (left,'grp','млрд ₽',lambda x:x/1000),
        (right,'grp_index','% к предыдущему году',lambda x:x)]:
        with column:
            st.markdown('**В текущих ценах**' if ind=='grp' else '**Индекс физического объёма**')
            selected=series[series.indicator.eq(ind)].assign(value=lambda x:value_transform(x.value))
            fig=px.line(selected,x='year',y='value',markers=True,labels={'year':'Год','value':axis},color_discrete_sequence=[BLUE if ind=='grp' else WINE])
            if ind=='grp_index': fig.add_hline(y=100,line_dash='dot',line_color='#7c8694')
            fig.update_layout(height=310,margin=dict(t=10,l=10,r=10,b=10))
            st.plotly_chart(fig,width='stretch')
    st.subheader('Отраслевая структура')
    sector=data['sectors']
    if not sector.empty:
        year=st.selectbox('Год отраслевой структуры',sorted(sector.year.unique(),reverse=True))
        shown=sector[sector.year.eq(year)].nlargest(8,'share').rename(columns={'sector':'Вид деятельности','share':'Доля ВДС, %'})
        bar(shown,'Вид деятельности','Доля ВДС, %',horizontal=True)
        st.caption(f'{sector[sector.year.eq(year)].source.iloc[0]} · Восемь крупнейших отраслей по доле ВДС.')
    else:
        st.info('Отраслевой ряд отсутствует в сохранённой базе.')
    leader=summary.nlargest(1,'vacancies').iloc[0]
    relative=summary.nlargest(1,'vacancies_per_10000').iloc[0]
    st.markdown(f'В муниципальной разбивке больше всего публикаций у территории **{leader.municipality}** '
                f'({display(leader.vacancies)}). По числу объявлений на 10 тыс. жителей лидирует '
                f'**{relative.municipality}** ({display(relative.vacancies_per_10000,1)}).')
    st.caption('Срезы открытых данных и официальные ряды Бурятстата и Росстата. Исходные ссылки доступны в каталоге.')


def economic_map():
    st.title('Экономическая карта')
    a,b,c=st.columns([1,1,1])
    with a: code=select_place(key='map_place')
    with b:
        mode=st.selectbox('Режим',['Точки','Тематическая заливка'])
        theme=st.selectbox('Показатель',THEMATIC,format_func=labels.get) if mode=='Тематическая заливка' else None
    with c: query=st.text_input('Поиск по названию',placeholder='Например, Сбер или музей')
    kinds=st.multiselect('Слои объектов',['vacancy',*CATEGORIES],default=['bank','atm'],
                         format_func=lambda k:CATEGORIES.get(k,'Вакансии'))
    points=show_map(code,kinds,theme,query)
    st.caption(f'Точек по выбранным фильтрам · {display(len(points))}. Дата вакансий {vac_date}. Дата OSM {osm_date}.')
    if theme: st.caption(f'{labels[theme]} · {periods[theme]}. Серым показаны отсутствующие значения.')
    readable=points.head(30).assign(object_type=lambda x:x.object_type.map({**CATEGORIES,'vacancy':'Вакансия'}),
        data_quality_status=lambda x:x.data_quality_status.map({'mapped':'Координаты проверены',
            'inside_municipality':'В границах муниципалитета','region_only':'Только регион'}))
    table(readable,['name','object_type','municipality_name','source','data_quality_status'])
    csv_download(points,'map_objects.csv','map_export','Скачать точки карты')


def labour():
    st.title('Рынок труда')
    a,b=st.columns(2)
    with a: code=select_place(key='labour_place')
    with b:
        stage=local(vac,code)
        sectors=st.multiselect('Профессиональная категория',sorted(stage.sector.dropna().unique()))
    if sectors: stage=stage[stage.sector.isin(sectors)]
    salary_values=stage.salary_offer.dropna()
    if len(salary_values) and st.checkbox('Ограничить диапазон зарплат',key='apply_salary'):
        start=int(salary_values.min())
        end=max(start+1,int(salary_values.max()+1))
        lo,hi=st.slider('Предложенная зарплата, руб.',start,end,(start,end))
        stage=stage[stage.salary_offer.between(lo,hi)]
    if not len(stage):
        st.info('По этим фильтрам публикаций нет.')
    for column,label,value,precision in zip(st.columns(3),('Карточки','Рабочие места','Медиана предложения, ₽'),
                       (len(stage),stage.work_places.sum(min_count=1),stage.salary_offer.median()),(0,0,0)):
        with column: metric(label,value,vac_date,precision)
    st.caption('Зарплата в объявлениях рассчитывается по середине рублёвой вилки или по её единственной указанной границе.')
    t1,t2,t3=st.tabs(['Территории','Профессии и зарплаты','Вакансии'])
    with t1:
        counts=stage.groupby('municipality_name').agg(vacancies=('source_id','size'),jobs=('work_places',lambda x:x.sum(min_count=1)),
                   median_offer=('salary_offer','median')).rename_axis('municipality').reset_index().merge(
                       summary[['municipality','wage','population']],on='municipality',how='left')
        counts['vacancies_per_10000']=10000*counts.vacancies/counts.population
        bar(counts.nlargest(10,'vacancies'),'municipality','vacancies',horizontal=True)
        table(counts,['municipality','vacancies','jobs','vacancies_per_10000','median_offer','wage'])
        st.caption(f'Предложения · {vac_date}. Начисленная зарплата · {periods["wage"]}. Различаются периоды и охват.')
    with t2:
        sector=stage.groupby('sector').agg(vacancies=('source_id','size'),median_offer=('salary_offer','median')).reset_index()
        professions=stage.name.value_counts().rename_axis('Должность').reset_index(name='Карточки')
        left,right=st.columns(2)
        with left: bar(professions.head(10),'Должность','Карточки',horizontal=True)
        with right:
            fig=px.histogram(stage.dropna(subset=['salary_offer']),x='salary_offer',nbins=25,
                              labels={'salary_offer':'Предложения, ₽'},color_discrete_sequence=[WINE])
            fig.update_layout(height=350,margin=dict(l=12,r=10,t=8,b=8))
            st.plotly_chart(fig,width='stretch')
        table(sector.sort_values('vacancies',ascending=False))
        lq,hhi=specialization(vac)
        if code and code in lq.index:
            leading=lq.loc[code].nlargest(5).rename('LQ').reset_index()
            st.markdown(f'**Профессиональный HHI муниципалитета · {display(hhi[code],3)}**')
            table(leading)
        elif not hhi.empty:
            table(summary[['municipality']].join(hhi).reset_index(drop=True))
    with t3:
        table(stage,['name','employer','sector','municipality_name','salary_min','salary_max','work_places','observation_date'])
        csv_download(stage,'vacancies_filtered.csv','vac_download','Скачать отфильтрованные вакансии')
    st.caption('Публикации измеряют наблюдаемые предложения работодателей на одном портале. Суммы в карточках не определяют равновесную цену труда.')


def infrastructure(finance=False):
    st.title('Финансовая инфраструктура' if finance else 'Производство, торговля и услуги')
    a,b=st.columns(2)
    domain=tuple(CATEGORIES)[:2] if finance else tuple(CATEGORIES)[2:]
    with a: code=select_place(key='finance_place' if finance else 'business_place')
    with b:
        category=st.selectbox('Категория',domain,format_func=CATEGORIES.get,key='infra_fin' if finance else 'infra_bus')
    points=local(osm[osm.object_type.eq(category)],code)
    frame=(summary if code is None else summary.loc[[code]]).copy()
    frame['Объектов на 10 тыс. жителей']=frame[category]*10000/frame.population
    frame['Доля среди объектов OSM, %']=100*frame[category]/frame.infrastructure.replace(0,float('nan'))
    cols=st.columns(3)
    with cols[0]: metric(CATEGORIES[category],len(points),osm_date)
    with cols[1]: metric('На 10 тыс. жителей',10000*points.municipality_id.notna().sum()/frame.population.sum(),osm_date,2)
    with cols[2]: metric('HHI территориальных долей',concentration(frame[category]),osm_date,3)
    bar(frame.nlargest(8,'Объектов на 10 тыс. жителей'),'municipality','Объектов на 10 тыс. жителей',horizontal=True)
    table(frame.sort_values(category,ascending=False),['municipality',category,'Объектов на 10 тыс. жителей','Доля среди объектов OSM, %'])
    show_map(code,[category],osm_only=True,height=450)
    if finance:
        st.caption('Объекты описывают доступную по OSM сеть банков и банкоматов. Показатели кредитования, депозитов, ставок и денежных потоков отсутствуют.')
    else:
        st.caption('Объекты туризма включают размещение, достопримечательности и смотровые площадки. OSM описывает картографическую разметку и инфраструктуру.')


def municipalities():
    st.title('Муниципальные профили')
    choice=st.selectbox('Муниципалитет',places,index=places.index('Улан-Удэ') if 'Улан-Удэ' in places else 0)
    code=name_to_code[choice]
    row=summary.loc[code]
    cols=st.columns(3)
    for i,key in enumerate(('population','urban_pct','wage','median_offer','vacancies','jobs','invest','msp','registered')):
        with cols[i%3]:
            metric(labels[key],row[key],periods.get(key),1 if key in {'urban_pct','msp'} else 0)
    st.markdown(f'В **{choice}** учтено **{display(row.infrastructure)}** объектов OSM. '
                f'Интенсивность наблюдаемых публикаций составляет **{display(row.vacancies_per_10000,1)}** на 10 тыс. жителей.')
    table(pd.DataFrame({'Категория':map(CATEGORIES.get,CATEGORIES),'Объекты OSM':[row[k] for k in CATEGORIES]}))
    s=local(vac,code).sector.value_counts().head(8).rename_axis('Специализация').reset_index(name='Карточки')
    bar(s,'Специализация','Карточки',horizontal=True)
    show_map(code,list(CATEGORIES),osm_only=True,height=420)
    st.subheader('Сравнение территорий')
    picked=st.multiselect('Муниципалитеты для сравнения',places,default=[choice])
    picked_metrics=st.multiselect('Показатели для сравнения',THEMATIC,default=['population','vacancies_per_10000','median_offer'],
                            format_func=labels.get)
    if picked and picked_metrics:
        selected=summary.loc[[name_to_code[n] for n in picked],['municipality',*picked_metrics]].reset_index(drop=True)
        regional={
            'population':summary.population.sum(),'vacancies':len(vac),'jobs':vac.work_places.sum(min_count=1),
            'vacancies_per_10000':10000*len(vac)/summary.population.sum(),'median_offer':vac.salary_offer.median(),
            'infrastructure':len(osm),
        }
        official_region=data['audit'].get('regional_official',{})
        for k in ('invest','msp','wage'): regional[k]=official_region.get(k)
        selected=pd.concat([selected,pd.DataFrame([{'municipality':'Республика Бурятия',**{k:regional.get(k) for k in picked_metrics}}])],ignore_index=True)
        table(selected)
        chart=st.selectbox('Показатель на графике',picked_metrics,format_func=labels.get)
        if chart not in {'population','vacancies','jobs','infrastructure'}:
            bar(selected,'municipality',chart)
        else:
            bar(selected[selected.municipality.ne('Республика Бурятия')],'municipality',chart)
        st.caption('Региональные итоги по публикациям включают записи без муниципалитета. Официальные региональные оценки берутся из публикаций, когда доступны.')


def methods():
    st.title('Методы и сценарии')
    st.markdown('Сценарий ранжирует территории по выбранной цели и весам.')
    goal=st.selectbox('Цель',['Экономическая активность','Привлекательность территории','Приоритет поддержки'])
    defaults={'Экономическая активность':['vacancies_per_10000','infrastructure'],
              'Привлекательность территории':['median_offer','vacancies_per_10000'],
              'Приоритет поддержки':['vacancies_per_10000','infrastructure']}
    options=[k for k in THEMATIC if summary[k].notna().any()]
    fields=st.multiselect('Критерии',options,default=defaults[goal],format_func=labels.get,key='criteria_'+goal)
    weights={}
    columns=st.columns(max(1,min(3,len(fields))))
    for i,column in enumerate(columns):
        with column:
            for field in fields[i::len(columns)]:
                weights[field]=st.slider(labels[field],0,100,50,key='weight_'+field)
    minimize=st.multiselect('Критерии, где меньшее значение повышает оценку',fields,
                           default=fields if goal=='Приоритет поддержки' else [],format_func=labels.get,key='direction_'+goal)
    if not weights or not sum(weights.values()):
        st.info('Выберите критерий и задайте положительный вес.')
    else:
        scored,norm=ranking(summary,weights,minimize)
        ranked=summary[['municipality']].join(scored,how='inner').join(pareto(norm)).sort_values('rank')
        if len(ranked):
            st.caption(f'Оценены {len(ranked)} из {len(summary)} муниципалитетов с полными значениями выбранных критериев.')
            table(ranked.rename(columns={'score':'Оценка','rank':'Место','pareto':'Фронт Парето'}))
            toggled=st.selectbox('Критерий для анализа чувствительности',[k for k,v in weights.items() if v],
                                 format_func=labels.get)
            rows=[]
            for w in range(0,101,10):
                replacement={**weights,toggled:w}
                if sum(replacement.values()):
                    change,_=ranking(summary,replacement,minimize)
                    if len(change):
                        rows.extend((w,summary.at[code,'municipality'],int(item['rank'])) for code,item in change.iterrows())
            curve=pd.DataFrame(rows,columns=['Вес','Муниципалитет','Место'])
            top=ranked.head(5).municipality
            fig=px.line(curve[curve['Муниципалитет'].isin(top)],x='Вес',y='Место',color='Муниципалитет',markers=True)
            fig.update_yaxes(autorange='reversed')
            st.plotly_chart(fig,width='stretch')
        else:
            st.info('Для выбранных критериев нет полных муниципальных строк.')
    with st.expander('Формулы и интерпретация',expanded=True):
        st.latex(r'R_i=\sum_j \frac{w_j}{\sum_k w_k}z_{ij},\quad z_{ij}=\frac{x_{ij}-\min_i x_{ij}}{\max_i x_{ij}-\min_i x_{ij}}')
        st.markdown('Для убывающего критерия используется $1-z_{ij}$. Постоянный столбец даёт нулевой вклад. '
                    'На фронте Парето остаются территории, которые нельзя улучшить сразу по всем выбранным направлениям без ухудшения хотя бы по одному.')
        st.latex(r'LQ_{ij}=\frac{n_{ij}/n_i}{n_j/n},\qquad HHI_i=\sum_j(n_{ij}/n_i)^2')
        st.markdown('LQ выше 1 означает долю категории выше региональной в пределах геопривязанных карточек с известной категорией. HHI измеряет концентрацию долей.')
    st.subheader('Ранговая корреляция')
    a,b=st.columns(2)
    with a: first=st.selectbox('Первый показатель',options,format_func=labels.get)
    with b: second=st.selectbox('Второй показатель',options,index=min(1,len(options)-1),format_func=labels.get)
    pair=summary[[first,second]].dropna()
    corr=pair.iloc[:,0].rank().corr(pair.iloc[:,1].rank()) if len(pair)>1 else float('nan')
    metric('Спирмен',corr,f'Парных наблюдений · {len(pair)}',3)
    st.caption('Коэффициент равен корреляции рангов со средними рангами при совпадениях. Связь между переменными сама по себе не устанавливает причинность.')


def catalog():
    st.title('Каталог данных')
    sources=source_catalog(data)
    filters=sorted({r['status'] for r in sources})
    status=st.multiselect('Статус',filters,default=filters)
    matching=[r for r in sources if r['status'] in status]
    if not matching:
        st.info('Выберите статус набора.')
        return
    listing=pd.DataFrame(matching).reindex(columns=['title','source','period','status','record_count'])
    st.dataframe(listing.rename(columns={
        'title':'Набор','source':'Источник','period':'Период','status':'Статус','record_count':'Записей'}),hide_index=True)
    selected=st.selectbox('Набор для просмотра',matching,format_func=lambda r:r['title'])
    st.markdown(f'**{selected["source"]}** · {selected["period"]} · {selected["grain"]}. {selected["limitations"]}')
    st.caption(f'Охват · {selected["coverage"]}. Формат · {selected["format"]}. Получено или обработано · {str(selected.get("received","—"))[:10]}.')
    st.markdown(f'[Источник]({selected["url"]}) · {selected["license"]}')
    if selected.get('fields'):
        st.markdown('**Поля и доля пропусков**')
        st.dataframe(pd.DataFrame({'Поле':selected['fields'],'Пропусков, %':[selected.get('missing_pct',{}).get(k) for k in selected['fields']]}),hide_index=True)
    if selected.get('file'):
        path=ROOT/'data'/'processed'/selected['file']
        if selected['id'] in data and isinstance(data[selected['id']],pd.DataFrame):
            table(data[selected['id']].head(20))
        st.download_button('Скачать набор',path.read_bytes(),path.name,key='catalog_file',on_click='ignore')
    st.download_button('Скачать каталог JSON',json.dumps(sources,ensure_ascii=False,indent=2).encode(),
                       'catalog.json','application/json',on_click='ignore')


def quality():
    st.title('Качество OSM')
    st.markdown('Покрытие измерено по размеченным объектам выбранных категорий на дату экстракта.')
    matched=osm.municipality_id.notna()
    for col,name,val in zip(st.columns(3),('Муниципалитеты с объектами','Привязано, %','Объекты с названием, %'),
                              (osm.municipality_id.nunique(),100*matched.mean(),100*osm.name.notna().mean())):
        with col: metric(name,val,osm_date,1)
    by_type=osm.groupby('object_type').agg(Объектов=('object_id','size'),
        Название_проц=('name',lambda x:round(100*x.notna().mean(),1)),Адрес_проц=('address',lambda x:round(100*x.notna().mean(),1)),
        Привязка_проц=('municipality_id',lambda x:round(100*x.notna().mean(),1))).rename_axis('Категория').reset_index()
    by_type['Категория']=by_type['Категория'].map(CATEGORIES)
    table(by_type)
    groups=summary.assign(Территории=summary.index.map(lambda code:'Городские округа' if code.startswith('814') else 'Районы и мун. округа'))
    rows=groups.groupby('Территории').agg(Объекты=('infrastructure','sum'),Население=('population','sum')).reset_index()
    rows['Объектов на 10 тыс. жителей']=rows['Объекты']*10000/rows['Население']
    table(rows)
    st.caption('Сравнение по типам муниципальных образований. Районы могут включать как городские, так и сельские поселения.')
    st.markdown('OSM пригоден для картографирования, поиска объектов и постановки гипотез о покрытии. Для проверки полноты нужны независимые реестры. '
                'Нулевой счётчик показывает отсутствие подходящей разметки в срезе.')


def methodology():
    st.title('Методология')
    st.markdown("""
### Сбор и пространственная привязка

Скрипт подготовки объединяет таблицы Росстата и Бурятстата, публикации «Работы России» и региональный экстракт OSM. Муниципальные таблицы связываются по ОКАТО. Границы и объекты OSM извлечены из одного PBF. Для площадей и линий берётся точка на их геометрии. Муниципалитет назначается пространственным пересечением с границей.

Точка вакансии отображается при наличии координат, локального адресного признака и отсутствии противоречия между адресом и полигоном. При отсутствии валидной точки карточка может войти в агрегат по явно указанной территории. Идентификаторы объявлений и элементов OSM хранятся раздельно. Самостоятельная регистрация организации по одному названию объекта не выполняется.

### Экономический смысл

| Сегмент | Наблюдаемые характеристики | Данные для следующего этапа |
|---|---|---|
| Труд | География публикаций, специализации, число заявленных мест и предлагаемые зарплаты | Все каналы найма, соискатели, сроки закрытия, исходы найма |
| Деньги | Банковская инфраструктура и банкоматы | Остатки кредитов и депозитов, ставки, транзакции |
| Товары и услуги | Население, торговые и сервисные точки, профиль ВРП | Продажи, цены, обороты, потоки посетителей, замеры полноты реестров |

Население служит характеристикой потенциального спроса. Объекты на карте характеризуют инфраструктуру предложения. Число публикаций и их зарплатные вилки описывают наблюдаемый сегмент найма. Оценка функций спроса и предложения, равновесной цены и ёмкости рынка требует дополнительных данных и идентифицирующей модели.

### Воспроизводимость

Приложение читает сохранённые CSV и GeoJSON. Конвейер подготовки запускается отдельно. Каталог указывает периоды, единицы и ограничения наборов. Код, локальные команды и описание полей есть в README.
""")


routes={
 'Обзор региона':overview,'Экономическая карта':economic_map,'Рынок труда':labour,
 'Финансовая инфраструктура':lambda:infrastructure(finance=True),'Товары и услуги':infrastructure,
 'Муниципальные профили':municipalities,'Методы и сценарии':methods,
 'Каталог данных':catalog,'Качество OSM':quality,'Методология':methodology,
}
st.sidebar.markdown('## Атлас Бурятии')
st.sidebar.caption('Информационно-аналитическая система')
section=st.sidebar.radio('Раздел',list(routes),label_visibility='collapsed')
st.sidebar.divider()
st.sidebar.caption(f'Вакансии · {vac_date}\n\nOpenStreetMap · {osm_date}')
routes[section]()
