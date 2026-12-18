"""Подготовить сохранённую витрину Бурятии. Сырые страницы API остаются локальными."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from openpyxl import load_workbook
from shapely.geometry import Point

from src.collect import FILES, REQUIRED, VACANCIES, download_source, fetch_vacancies
from src.schema import RELATIONS, REGION
from src.spatial import Districts, normalize, scan_osm

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/'data'
NUM = r'[-+]?\d+(?:[,.]\d+)?'


def table(path,sheet):
    wb=load_workbook(path,data_only=True,read_only=True)
    try:
        return list(wb[sheet].values)
    finally:
        wb.close()


def read_pdf(path):
    return subprocess.check_output(['pdftotext','-layout',str(path),'-']).decode('utf-8')


def municipal_key(name):
    name=str(name).strip().lower().replace('«','').replace('»','').replace('"','')
    name=re.sub(r'^(?:(?:городской округ|муниципальный район|го|город|г\.?)\s+)+','',name)
    return normalize(re.sub(r'\s+(?:муниципальный район|муниципальный округ|район)$','',name))


def municipalities(raw):
    municipal=pd.read_html(raw/'municipal.html')[0].dropna(subset=['Код ОКАТО'])
    lookup={}
    for _,row in municipal.iterrows():
        code=''.join(str(row['Код ОКАТО']).split())
        if code not in RELATIONS:
            continue
        name=row['Русское название'].removeprefix('город ').removesuffix(' район')
        center=str(row['Административный  центр']).split(' ',1)[-1]
        lookup[municipal_key(name)]=(code,name,center)
    rows=[]
    federal=table(raw/'population_fed.xlsx','Численность_по_МО')
    region_total=next(row[2] for row in federal if str(row[1]).strip()==REGION)
    for code,name,total,urban,rural,*_ in federal:
        code=str(code)
        if len(code)!=10 or not code.startswith(('816','817')) or not isinstance(name,str):
            continue
        if 'муниципальный район' not in name.lower() and not name.startswith('Городской округ '):
            continue
        okato,short,center=lookup[municipal_key(name)]
        rows.append(dict(okato=okato,terson_mo=code,municipality=short,center=center,population=total,
                         population_urban=urban,population_rural=rural,population_date='2025-01-01'))
    frame=pd.DataFrame(rows)
    if set(frame['okato'])!=set(RELATIONS) or frame['okato'].duplicated().any() or frame.population.sum()!=region_total:
        raise ValueError('Нарушена сверка муниципальных итогов с таблицей Росстата от 01.01.2025')
    return frame


def pdf_numbers(text,keys,column):
    values={}
    previous=''
    for line in text.splitlines():
        fields=re.split(r'\s{2,}',line.strip())
        if len(fields)>column+1 and re.fullmatch(NUM,fields[column+1]):
            for label in (fields[0],previous+' '+fields[0]):
                key=municipal_key(label)
                if key in keys:
                    if key in values: raise ValueError(f'Дублируется строка PDF: {key}')
                    values[key]=float(fields[column+1].replace(',','.'))
                    break
        previous=fields[0] if len(fields)==1 else ''
    return values


def official(raw,frame):
    keys=frame.municipality.map(municipal_key)
    sources=[('invest','invest.pdf',2023,0),('msp','msp.pdf',2020,0)]
    if (raw/'wage.pdf').is_file(): sources.append(('wage','wage.pdf',2023,0))
    elif (raw/'wage_2022.pdf').is_file(): sources.append(('wage','wage_2022.pdf',2022,0))
    for field in ('wage','invest','msp','registered'):
        frame[field]=float('nan')
        frame[field+'_year']=None
    for field,file,year,column in sources:
        if (raw/file).is_file():
            extracted=pdf_numbers(read_pdf(raw/file),set(keys),column)
            frame[field]=keys.map(extracted)
            frame.loc[frame[field].notna(),field+'_year']=year
    if frame.wage.isna().all():
        # Первая колонка PDF Бурятстата, извлечённая при подготовке предыдущей версии проекта.
        transcription=pd.read_csv(DATA/'metadata'/'wages_2023_transcription.csv',dtype={'okato':str}).set_index('okato')
        frame['wage']=frame.okato.map(transcription.wage)
        frame.loc[frame.wage.notna(),'wage_year']=2023
    labour=read_pdf(raw/'labour.pdf')
    part=labour.split('5.26. ЧИСЛЕННОСТЬ НЕЗАНЯТОГО',1)[1].split('5.27.',1)[0]
    frame['registered']=keys.map(pdf_numbers(part,set(keys),2))
    frame.loc[frame.registered.notna(),'registered_year']=2024
    regional={}
    for metric, file, _, column in sources:
        if (raw/file).is_file():
            extracted=pdf_numbers(read_pdf(raw/file),{municipal_key(REGION)},column)
            if municipality_value := extracted.get(municipal_key(REGION)):
                regional[metric]=municipality_value
    if 'wage' not in regional and frame.wage_year.eq(2023).any():
        # Строка «Республика Бурятия» из документа, использованного для расшифровки.
        regional['wage']=float(transcription.loc['81000','wage'])
    return frame,regional


def macro(raw):
    result=[]
    for sheet,name,unit in [('2','grp','млн руб.'),('4','grp_pc','руб.'),('6','grp_index','% к предыдущему году')]:
        rows=table(raw/'grp.xlsx',sheet)
        row=next(row for row in rows if str(row[0]).strip()==REGION)
        for label,value in zip(rows[2][1:],row[1:]):
            if label and isinstance(value,(int,float)):
                result.append(dict(year=int(str(label)[:4]),indicator=name,value=value,unit=unit,source='Росстат'))
    labour=read_pdf(raw/'labour.pdf')
    part=labour.split('5.2. УРОВЕНЬ УЧАСТИЯ',1)[1].split('в том числе:',1)[0]
    for year,_,employment,unemployment,_,registered in re.findall(
        rf'^\s*(202[234])\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s*$',part,re.M
    ):
        for name,value in [('employment_rate',employment),('unemployment_rate',unemployment),('registered_rate',registered)]:
            result.append(dict(year=int(year),indicator=name,value=float(value.replace(',','.')),unit='%',source='Бурятстат'))
    return result


def sectors(raw):
    result=[]
    if (raw/'gva.xlsx').is_file():
        for year in (2023,2024):
            rows=table(raw/'gva.xlsx',f'3.{year}')
            district=next(row for row in rows if str(row[0]).strip()==REGION)
            for section,label,alt,value in zip(rows[3],rows[5],rows[4],district):
                if str(section).startswith('Раздел ') and isinstance(value,(int,float)):
                    result.append(dict(year=year,sector=(label or alt),share=value,source='Росстат'))
    elif (raw/'grp_bur.pdf').is_file():
        text=read_pdf(raw/'grp_bur.pdf')
        part=text.split('11.3. СТРУКТУРА',1)[1].split('11.4.',1)[0].split('в том числе:',1)[1]
        label=[]
        for line in part.splitlines():
            if 'Бурятия в цифрах' in line:
                break
            if not line.strip(): continue
            match=re.match(rf'^\s*(.*?)\s{{2,}}({NUM})\s+({NUM})\s+({NUM})\s*$',line)
            if match:
                name=' '.join([*label,match[1].strip()])
                for year,value in zip((2021,2022,2023),match.groups()[1:]):
                    result.append(dict(year=year,sector=name,share=float(value.replace(',','.')),source='Бурятстат'))
                label=[]
            else:
                label.append(line.strip())
    return result


def number(value):
    try:
        v=float(value)
        return v if pd.notna(v) and abs(v)!=float('inf') else None
    except (ValueError,TypeError):
        return None


def vacancy_rows(raw, frame, boundaries, collection_date):
    pages=sorted(raw.glob('page-*.json'))
    docs=[json.loads(path.read_bytes()) for path in pages]
    if not docs:
        raise FileNotFoundError('Страницы API отсутствуют')
    expected=int(docs[0]['meta']['total'])
    items=[x['vacancy'] for page in docs for x in page['results']['vacancies']]
    if len(items)!=expected or any(int(page['meta']['total'])!=expected for page in docs):
        raise ValueError('Неполный срез вакансий')
    districts=Districts(boundaries)
    names=frame.set_index('okato').municipality.to_dict()
    by_district={municipal_key(row.municipality):row.okato for row in frame.itertuples()}
    by_center={normalize(row.center):row.okato for row in frame.itertuples()}
    first_modified=max(path.stat().st_mtime for path in pages)
    collected=collection_date or datetime.fromtimestamp(first_modified,timezone.utc).isoformat()
    result={}
    for raw_item in items:
        identifier=raw_item.get('id')
        if not identifier or identifier in result: continue
        ads=(raw_item.get('addresses') or {}).get('address') or []
        first=ads[0] if ads else {}
        address=first.get('location') or ''
        # В обработанный CSV входят только административные части адреса.
        parts=[p.strip() for p in re.split(r'[,;]',address) if p.strip()][:3]
        named=next((by_district[municipal_key(p)] for p in parts if municipal_key(p) in by_district),None)
        if not named:
            for part in parts:
                clean=re.sub(r'^(?:г\.?|с\.?|город|село|пгт|поселок)\s+|\s+(?:город|село|пгт|поселок(?: городского типа)?)$','',part,flags=re.I)
                if normalize(clean) in by_center:
                    named=by_center[normalize(clean)]
                    break
        lon,lat=number(first.get('lng')),number(first.get('lat'))
        spatial=districts.locate(Point(lon,lat)) if lon is not None and lat is not None and 98<=lon<=117 and 49<=lat<=58 else None
        has_local_address=any(normalize(p) not in {'бурятияреспублика','республикабурятия','бурятия','россия'} for p in parts)
        mappable=bool(spatial and has_local_address and (named is None or named==spatial))
        code=named or (spatial if mappable else None)
        bounds=[number(raw_item.get(k)) for k in ('salary_min','salary_max')]
        low,high=[v if v and v>0 else None for v in bounds]
        rubles='руб' in str(raw_item.get('currency')).lower() or str(raw_item.get('currency')).upper() in {'RUR','RUB'}
        valid=[x for x in (low,high) if x is not None]
        median=sum(valid)/len(valid) if valid and rubles and not (low and high and low>high) else None
        jobs=number(raw_item.get('work_places'))
        company=raw_item.get('company') or {}
        employer=(company.get('name') or '').strip()
        tax_id=re.sub(r'\D','',str(company.get('inn') or ''))
        employer=None if len(tax_id)==12 or re.match(r'^(ип\s|индивидуальный предприниматель|самозанят)',employer,re.I) else employer
        result[identifier]=dict(object_id=f'vacancy:{identifier}',source_id=identifier,source='Работа России',
            name=raw_item.get('job-name'),object_type='vacancy',economic_domain='Труд',municipality_id=code,
            municipality_name=names.get(code),latitude=lat if mappable else None,longitude=lon if mappable else None,
            address=', '.join(parts),observation_date=raw_item.get('creation-date'),collection_date=collected,
            data_quality_status='mapped' if mappable else 'municipality_only' if code else 'region_only',
            sector=(raw_item.get('category') or {}).get('specialisation'),employer=employer or None,
            salary_min=low,salary_max=high,currency=raw_item.get('currency'),salary_offer=median,
            work_places=int(jobs) if jobs is not None and jobs>0 and jobs.is_integer() else None)
    return list(result.values()),dict(raw=len(items),unique=len(result),duplicates=len(items)-len(result),
                                     mapped=sum(row['data_quality_status']=='mapped' for row in result.values()))


def save_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw-dir',type=Path,default=DATA/'raw')
    parser.add_argument('--download',action='store_true',help='Загрузить отсутствующие источники; обновить вакансии')
    parser.add_argument('--collection-date',help='Дата получения сохранённых страниц API в формате ISO 8601')
    args=parser.parse_args()
    raw=args.raw_dir.resolve()
    raw.mkdir(parents=True,exist_ok=True)
    clock=datetime.now(timezone.utc).isoformat(timespec='seconds')
    journal=DATA/'metadata'/'collection.jsonl'
    events=[]
    try:
        if args.download:
            with ThreadPoolExecutor(max_workers=4) as pool:
                events.extend(pool.map(lambda name:download_source(raw,name),FILES))
        missing=[name for name in sorted(REQUIRED) if not (raw/name).is_file()]
        if missing: raise FileNotFoundError(f'Недоступны обязательные файлы: {", ".join(missing)}.')
        with TemporaryDirectory(dir=DATA) as td:
            stage=Path(td)
            vac_raw=raw
            if args.download:
                vac_raw=stage/'vacancy_pages'
                vac_raw.mkdir()
                try:
                    count=fetch_vacancies(vac_raw)
                    events.append(dict(source=VACANCIES,status='downloaded',count=count))
                except (OSError,ValueError,KeyError) as error:
                    events.append(dict(source=VACANCIES,status='unavailable',error=str(error)))
                    vac_raw=raw
            frame,regional=official(raw,municipalities(raw))
            boundaries,region,osm,timestamp,details=scan_osm(raw/'buryatia.osm.pbf',frame.set_index('okato').municipality.to_dict())
            vacancies,vaudit=vacancy_rows(vac_raw,frame,boundaries,args.collection_date)
            for row in osm: row['collection_date']=clock
            macro_data=macro(raw)
            sector_data=sectors(raw)
            frame.to_csv(stage/'municipal.csv',index=False)
            pd.DataFrame(vacancies).to_csv(stage/'vacancies.csv',index=False)
            pd.DataFrame(osm).to_csv(stage/'osm.csv',index=False)
            pd.DataFrame(macro_data).to_csv(stage/'macro.csv',index=False)
            pd.DataFrame(sector_data,columns=['year','sector','share','source']).to_csv(stage/'sectors.csv',index=False)
            save_json(stage/'boundaries.geojson',boundaries)
            save_json(stage/'region.geojson',region)
            save_json(stage/'audit.json',dict(osm=dict(records=len(osm),timestamp=timestamp,**details),vacancies=vaudit,
                                               wage_coverage=int(frame.wage.count()),generated_at=clock,regional_official=regional,
                                               input_files=[name for name in FILES if (raw/name).is_file()]))
            # Единственный публичный вход читает одну версию каталога после успешной обработки.
            destination=DATA/'processed'
            destination.mkdir(exist_ok=True)
            for name in ('municipal.csv','vacancies.csv','osm.csv','macro.csv','sectors.csv','boundaries.geojson','region.geojson','audit.json'):
                (stage/name).replace(destination/name)
            if vac_raw!=raw:
                for file in vac_raw.glob('page-*.json'):
                    file.replace(raw/file.name)
                for file in raw.glob('page-*.json'):
                    if int(file.stem.split('-')[1])>=(count+99)//100:
                        file.unlink()
            events.extend([dict(source='OpenStreetMap',status='processed',count=len(osm),coverage=details),
                           dict(source=VACANCIES,status='processed',count=len(vacancies),coverage=vaudit),
                           dict(source='Росстат и Бурятстат',status='processed',count=len(frame))])
    except Exception as error:
        events.append(dict(source='pipeline',status='failed',error=str(error)))
        raise
    finally:
        if events:
            with journal.open('a',encoding='utf-8') as file:
                for event in events:
                    file.write(json.dumps(dict(date=clock,**event),ensure_ascii=False)+'\n')


if __name__=='__main__':
    main()
