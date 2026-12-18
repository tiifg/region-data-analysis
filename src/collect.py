"""Загрузка сохранённых источников и страниц «Работы России»."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
import json
import shutil
import tempfile
import time

BUR = 'https://03.rosstat.gov.ru/storage/mediabank/'
ROS = 'https://rosstat.gov.ru/storage/mediabank/'
ARCHIVE = 'https://web.archive.org/web/'
OSM = 'https://download.openstreetmap.fr/extracts/russia/siberian_federal_district/buryatia_republic.osm.pbf'
VACANCIES = 'https://opendata.trudvsem.ru/api/v1/vacancies/region/0300000000000'
MUNICIPAL = 'https://ru.wikipedia.org/wiki/'+quote('Административно-территориальное_деление_Бурятии')


def archive(date, url):
    return ARCHIVE+date+'id_/'+url


FILES = {
    'municipal.html': (MUNICIPAL, MUNICIPAL),
    'population_fed.xlsx': (ROS+quote('Сhisl_MO_01-01-2025.xlsx'), archive('20260426040307',ROS+quote('Сhisl_MO_01-01-2025.xlsx'))),
    'grp.xlsx': (ROS+'VRP_s_1998.xlsx',archive('20260601',ROS+'VRP_s_1998.xlsx')),
    'gva.xlsx': (ROS+'VRP_OKVED2_s_2016.xlsx',archive('20260315',ROS+'VRP_OKVED2_s_2016.xlsx')),
    'grp_bur.pdf': (BUR+'bur2025_11-vrp.pdf',archive('20260615110556',BUR+'bur2025_11-vrp.pdf')),
    'wage.pdf': (BUR+'10_average_monthly_nominal_zp_2023.pdf',archive('20250516112528',BUR+'10_average_monthly_nominal_zp_2023.pdf')),
    'wage_2022.pdf': (BUR+'5_average_monthly_nominal_zp_2022.pdf',archive('20250623140529',BUR+'5_average_monthly_nominal_zp_2022.pdf')),
    'invest.pdf': (BUR+'8_invest_2023.pdf',archive('20250516113647',BUR+'8_invest_2023.pdf')),
    'msp.pdf': (BUR+'1_Number_small_businesses_2023.pdf',archive('20250101',BUR+'1_Number_small_businesses_2023.pdf')),
    'labour.pdf': (BUR+'ege2025_05.pdf',archive('20260614233643',BUR+'ege2025_05.pdf')),
    'buryatia.osm.pbf': (OSM, OSM),
}
REQUIRED = {'municipal.html','population_fed.xlsx','grp.xlsx','invest.pdf','msp.pdf','labour.pdf','buryatia.osm.pbf'}


def download(url, timeout=40):
    req=Request(url,headers={'User-Agent':'Mozilla/5.0 (regional data research project)'})
    return urlopen(req,timeout=timeout)


def download_source(directory, name):
    target=directory/name
    source,fallback=FILES[name]
    if target.is_file():
        return dict(source=source,status='cached',file=name,bytes=target.stat().st_size)
    last_error=None
    for url in dict.fromkeys((source,fallback)):
        try:
            with download(url) as r, tempfile.NamedTemporaryFile(dir=directory,delete=False) as f:
                temporary=Path(f.name)
                shutil.copyfileobj(r,f)
            signature={'.xlsx':b'PK','.pdf':b'%PDF'}.get(target.suffix)
            if signature:
                with temporary.open('rb') as f:
                    if f.read(len(signature)) != signature:
                        raise ValueError('Неожиданный формат файла')
            temporary.replace(target)
            return dict(source=source,retrieved_from=url,status='downloaded',file=name,bytes=target.stat().st_size)
        except (OSError,ValueError) as error:
            last_error=str(error)
            if 'temporary' in locals():
                temporary.unlink(missing_ok=True)
    return dict(source=source,status='unavailable',file=name,error=last_error)


def fetch_page(page):
    url=VACANCIES+'?'+urlencode({'offset':page,'limit':100})
    for attempt in range(3):
        try:
            with download(url) as r:
                body=json.load(r)
            int(body['meta']['total'])
            if not isinstance(body['results']['vacancies'],list):
                raise ValueError('Недопустимый формат списка вакансий')
            return body
        except (OSError,ValueError,KeyError):
            if attempt==2:
                raise
            time.sleep(2**attempt)


def fetch_vacancies(directory):
    first=fetch_page(0)
    total=int(first['meta']['total'])
    if total<=0:
        raise ValueError('Портал вернул пустой набор')
    with ThreadPoolExecutor(max_workers=6) as pool:
        pages=[first,*pool.map(fetch_page,range(1,(total+99)//100))]
    if any(int(p['meta']['total']) != total for p in pages) or sum(len(p['results']['vacancies']) for p in pages)!=total:
        raise ValueError('Портал изменил выдачу во время сбора')
    for index,page in enumerate(pages):
        (directory/f'page-{index:02}.json').write_text(json.dumps(page,ensure_ascii=False),encoding='utf-8')
    return total
