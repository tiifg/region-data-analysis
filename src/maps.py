"""Folium-карта с муниципальными слоями и кластеризацией точек."""

from html import escape
from functools import lru_cache
from pathlib import Path

import folium
from folium.plugins import MarkerCluster
import numpy as np
import pandas as pd
from shapely.geometry import shape, mapping

from src.schema import CATEGORIES, LABELS

COLORS = {'bank':'#54417a','atm':'#937bbb','food_retail':'#287c72','other_retail':'#4b768b',
          'industry':'#a85342','mining':'#805642','services':'#284971','tourism':'#aa6e21','vacancy':'#8a3447'}
RAMP=('#edf3f9','#bfd2e5','#85a9ca','#4b78a5','#244767')
UNKNOWN='#dedbdc'


@lru_cache(maxsize=1)
def assets():
    vendor=Path(__file__).with_name('vendor')
    styles='\n'.join((vendor/name).read_text(encoding='utf-8') for name in ('leaflet.css','cluster.css','cluster.default.css'))
    scripts='\n'.join((vendor/name).read_text(encoding='utf-8') for name in ('leaflet.js','jquery.js','cluster.js'))
    return f'<style>{styles} .leaflet-container {{background:#edf1f5}}</style><script>{scripts}</script>'


class LocalMap(folium.Map):
    default_js=[]
    default_css=[]


class LocalCluster(MarkerCluster):
    default_js=[]
    default_css=[]


def display(value,precision=0):
    return '—' if pd.isna(value) else f'{value:,.{precision}f}'.replace(',', ' ').replace('.', ',')


def value_text(value):
    return '' if pd.isna(value) else escape(str(value)).replace(chr(96),'&#96;').replace('$','&#36;')


def point_popup(row):
    fields=[('Категория',CATEGORIES.get(row.object_type,'Вакансия')),('Муниципалитет',row.municipality_name),
            ('Адрес',row.address),('Источник',row.source),('ID',row.source_id),
            ('Координаты',f'{row.latitude:.5f}, {row.longitude:.5f}')]
    if row.object_type=='vacancy':
        fields[1:1]=[('Работодатель',row.employer),('Специализация',row.sector),
                      ('Нижняя граница, ₽',display(row.salary_min)),('Верхняя граница, ₽',display(row.salary_max)),
                      ('Валюта',row.currency),('Мест',display(row.work_places)),('Опубликовано',row.observation_date)]
        if pd.isna(row.currency) or 'руб' not in str(row.currency).lower() and str(row.currency) not in {'RUB','RUR'}:
            fields=[(title.replace(', ₽',''),value) for title,value in fields]
    paired=''.join(f'<div><strong>{label}</strong> {value_text(value)}</div>' for label,value in fields if value_text(value))
    return f'<strong>{value_text(row.name) or "Без названия"}</strong>{paired}'


def build_map(boundaries,region,summary,osm,vacancies,municipality=None,categories=None,metric=None,search='',simplify=.006):
    m=LocalMap(location=[53.6,108.1],tiles=None,zoom_start=6,max_zoom=19,control_scale=True,prefer_canvas=True)
    m.options.update(maxZoom=19,zoomSnap=.25,zoomDelta=.5)
    m.get_root().header.add_child(folium.Element(assets()),name='local_assets')
    folium.TileLayer('OpenStreetMap',name='Подложка OpenStreetMap',show=False).add_to(m)
    features=[]
    values=summary[metric].dropna() if metric else pd.Series(dtype=float)
    cuts=np.unique(np.quantile(values,[.2,.4,.6,.8])) if len(values) else []
    for source in boundaries['features']:
        props=source['properties']
        code=props['okato']
        if municipality and code != municipality: continue
        val=summary.at[code,metric] if metric else None
        properties={**props,'value':display(val,1) if metric and pd.notna(val) else 'Нет данных',
                    'color':UNKNOWN if pd.isna(val) else RAMP[int(np.searchsorted(cuts,val,side='left'))]}
        geom=mapping(shape(source['geometry']).simplify(simplify,preserve_topology=True))
        features.append({'type':'Feature','geometry':geom,'properties':properties})
    layer=folium.GeoJson({'type':'FeatureCollection','features':features},name='Муниципальные границы',
        style_function=lambda f:{'color':'#536a83','weight':1.3,'fillOpacity':.69 if metric else .10,
                                 'fillColor':f['properties']['color'] if metric else '#9bb7d5'},
        highlight_function=lambda _: {'weight':3,'color':'#273b50'},
        tooltip=folium.GeoJsonTooltip(fields=['municipality','value'] if metric else ['municipality'],
                                      aliases=['Муниципалитет',LABELS[metric]] if metric else ['Муниципалитет']))
    layer.add_to(m)
    if not municipality:
        folium.GeoJson(region,name='Граница республики',style_function=lambda _: {'color':'#24354c','weight':2,'fillOpacity':0}).add_to(m)
    m.fit_bounds(layer.get_bounds(),padding=(22,22))
    if categories is None:
        categories=[*CATEGORIES,'vacancy']
    points=pd.concat([osm,vacancies],ignore_index=True).dropna(subset=['latitude','longitude'])
    if municipality:
        points=points[points.municipality_id.eq(municipality)]
    if search:
        points=points[points.name.str.contains(search,case=False,regex=False,na=False)]
    for category in categories:
        group=folium.FeatureGroup(name=CATEGORIES.get(category,'Вакансии'),show=not metric)
        group.add_to(m)
        subset=points[points.object_type.eq(category)]
        if subset.empty:
            continue
        cluster=LocalCluster(show_coverage_on_hover=False,spiderfy_on_max_zoom=True,
                              disable_clustering_at_zoom=15).add_to(group)
        color=COLORS[category]
        for row in subset.itertuples(index=False):
            folium.CircleMarker([row.latitude,row.longitude],radius=5,color=color,fill=True,
                fill_color=color,fill_opacity=.85,weight=1,
                tooltip=value_text(row.name) or CATEGORIES.get(category,'Вакансия'),
                popup=folium.Popup(point_popup(row),max_width=320)).add_to(cluster)
    folium.LayerControl(position='topright',collapsed=False).add_to(m)
    legend=['<div style="font:12px sans-serif; background:#fff; border:1px solid #c9d2dc; padding:9px 12px; position:fixed; z-index:9999; bottom:61px; left:12px">']
    if metric:
        legend.append(f'<strong>{escape(LABELS[metric])}</strong><br>')
        if len(values):
            legend.extend(f'<span style="color:{RAMP[i]}">■</span> до {display(cut,1)}<br>' for i,cut in enumerate(cuts))
            legend.append(f'<span style="color:{RAMP[len(cuts)]}">■</span> до {display(values.max(),1)}<br>')
        legend.append(f'<span style="color:{UNKNOWN}">■</span> Нет данных<br>')
    else:
        legend.extend(f'<span style="color:{COLORS[key]}">●</span> {CATEGORIES.get(key,"Вакансии")}<br>' for key in categories)
    legend.append('<small>© OpenStreetMap contributors · Работа России</small></div>')
    m.get_root().html.add_child(folium.Element(''.join(legend)))
    return m,points[points.object_type.isin(categories)]
