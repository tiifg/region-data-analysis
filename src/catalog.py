"""Машиночитаемые метаданные и фактическое состояние витрины."""

import json
from pathlib import Path

import pandas as pd

from src.collect import FILES, VACANCIES

DATA=Path(__file__).resolve().parents[1]/'data'


def entry(key, title, source, url, period, grain, file, limits, license='Условия публикации источника', status='Собран и обработан'):
    return dict(id=key,title=title,source=source,url=url,period=period,coverage='Республика Бурятия',grain=grain,
                file=file,format=Path(file).suffix.upper().lstrip('.') if file else '—',status=status,
                limitations=limits,license=license)


def source_catalog(d):
    audit=d['audit']
    va=d['vacancies']
    osm=d['osm']
    wage_in_raw=any(k in audit['input_files'] for k in ('wage.pdf','wage_2022.pdf'))
    rows=[
        entry('vacancies','Карточки вакансий','Работа России',VACANCIES,str(va.collection_date.iloc[0])[:10],
              'Объявление','vacancies.csv','Один портал. В карточке может быть несколько рабочих мест. Точный адрес ограничен.'),
        entry('osm','Размеченные экономические объекты','OpenStreetMap',FILES['buryatia.osm.pbf'][0],
              str(audit['osm']['timestamp'])[:10],'Элемент OSM','osm.csv','Наполнение зависит от полноты разметки. Точка представляет элемент OSM.','ODbL 1.0'),
        entry('boundaries','Муниципальные границы','OpenStreetMap',FILES['buryatia.osm.pbf'][0],
              str(audit['osm']['timestamp'])[:10],'Муниципалитет','boundaries.geojson','Географические координаты WGS 84, порядок долгота и широта.','ODbL 1.0'),
        entry('region','Граница республики','OpenStreetMap',FILES['buryatia.osm.pbf'][0],
              str(audit['osm']['timestamp'])[:10],'Субъект РФ','region.geojson','Граница из того же экстракта, что и муниципалитеты.','ODbL 1.0'),
        entry('municipal','Официальные муниципальные показатели','Росстат и Бурятстат',FILES['population_fed.xlsx'][0],
              '2020–2025','Муниципалитет','municipal.csv','Годы и единицы по каждому показателю указаны в словаре.'),
        entry('wages','Начисленная заработная плата','Бурятстат',FILES['wage.pdf'][0],
              str(int(d['municipal'].wage_year.dropna().iloc[0])) if d['municipal'].wage_year.notna().any() else '—',
              'Муниципалитет',None,'Опубликованная таблица по крупным и средним предприятиям и некоммерческим организациям. '
              + ('PDF включён в набор для обработки.' if wage_in_raw else 'Использована расшифровка первой колонки ранее полученного PDF.'),
              status='Собран и обработан' if wage_in_raw else 'Собран частично'),
        entry('msp','Муниципальные показатели МСП','Бурятстат',FILES['msp.pdf'][0],'2020','Муниципалитет',None,
              'Число субъектов на 10 тыс. жителей.'),
        entry('investment','Инвестиции в основной капитал','Бурятстат',FILES['invest.pdf'][0],'2023','Муниципалитет',None,
              'Рублей на жителя, за исключением бюджетных средств.'),
        entry('labour','Занятость и безработица','Бурятстат',FILES['labour.pdf'][0],'2022–2024','Регион и муниципалитет',None,
              'Таблицы 5.2 и 5.26. На муниципальном уровне используется численность незанятых на учёте.'),
        entry('macro','ВРП и региональный рынок труда','Росстат и Бурятстат',FILES['grp.xlsx'][0],
              '2016–2024','Регион','macro.csv','Номинальный ВРП и индекс физического объёма имеют разные шкалы.'),
        entry('sectors','Отраслевая структура ВРП',str(d['sectors'].source.iloc[0]) if len(d['sectors']) else 'Росстат',
              FILES['gva.xlsx' if 'gva.xlsx' in audit['input_files'] else 'grp_bur.pdf'][0],
              ', '.join(map(str,sorted(d['sectors'].year.unique()))),'Регион и отрасль','sectors.csv',
              'Доли из публикации, возможны небольшие расхождения из-за округления.'),
        entry('hh','Вакансии HeadHunter','HeadHunter','https://api.hh.ru/vacancies?area=1118','—','Объявление',None,
              'В предыдущей попытке региональная выдача вернула HTTP 403.','Условия API HeadHunter','Недоступен'),
        entry('cbr','Справочник кредитных организаций','Банк России','https://www.cbr.ru/banking_sector/credit/',
              '—','Кредитная организация / подразделение',None,'Требуется сопоставление подразделений, банкоматов и объектов OSM.',
              status='Обнаружен, ещё не обработан'),
    ]
    for row in rows:
        key=row['id']
        frame=d.get(key)
        if isinstance(frame,pd.DataFrame):
            row.update(record_count=len(frame), fields=list(frame.columns), missing_pct={col:round(100*float(p),2)
                for col,p in frame.isna().mean().items()},received=audit['generated_at'])
        elif key in ('boundaries','region'):
            row.update(record_count=len(d[key]['features']) if key=='boundaries' else 1,
                       fields=['geometry','properties'],received=audit['generated_at'])
    units={
        'vacancies':{'work_places':'рабочих мест','salary_offer':'руб.','latitude':'градусы WGS 84','longitude':'градусы WGS 84'},
        'osm':{'latitude':'градусы WGS 84','longitude':'градусы WGS 84'},
        'municipal':{'population':'чел.','wage':'руб./месяц','invest':'руб./жителя','msp':'на 10 тыс. жителей','registered':'чел.'},
        'wages':{'wage':'руб./месяц'},'msp':{'msp':'на 10 тыс. жителей'},'investment':{'invest':'руб./жителя'},
        'labour':{'registered':'чел.'},'macro':{'value':'единица указана в поле unit'},'sectors':{'share':'% ВДС'},
    }
    for row in rows:
        key=row['id']
        row['units']=units.get(key,{})
        if key in {'wages','msp','investment','labour'}:
            column={'wages':'wage','msp':'msp','investment':'invest','labour':'registered'}[key]
            row.update(record_count=int(d['municipal'][column].count()),fields=[column,column+'_year'],
                       missing_pct={column:round(100*float(d['municipal'][column].isna().mean()),2)})
            row['format']='PDF / CSV'
    rows[0]['received']=str(va.collection_date.iloc[0])
    rows[1]['received']=str(osm.collection_date.iloc[0])
    return rows


if __name__=='__main__':
    from src.analytics import load_data
    result=source_catalog(load_data())
    (DATA/'metadata'/'catalog.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
