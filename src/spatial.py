"""Отбор объектов OSM и пространственная привязка без обращения к сети."""

import re
from collections import Counter

from shapely import STRtree, make_valid, wkb
from shapely.geometry import Point, mapping, shape

from src.schema import RELATIONS

REGION_ID = 145729
FOOD = {'supermarket','convenience','general','grocery','greengrocer','bakery','butcher','dairy','seafood','deli','health_food'}
SHOP_SERVICE = {'hairdresser','beauty','laundry','dry_cleaning','car_repair','tailor','massage','travel_agency','tattoo','shoe_repair','optician'}
AMENITY_SERVICE = {'restaurant','cafe','fast_food','bar','pub','clinic','doctors','dentist','hospital','veterinary','post_office','car_wash','fuel','pharmacy'}
TOURISM = {'hotel','hostel','motel','guest_house','apartment','camp_site','caravan_site','chalet','alpine_hut','attraction','museum','viewpoint','theme_park','zoo'}
INDUSTRIAL = {'factory','manufacturing','sawmill','oil','steelmaking','brewery','food_processing'}


def normalize(value):
    return re.sub(r'[^а-яa-z0-9]', '', str(value).lower().replace('ё','е'))


def classify(tags):
    amenity, shop, tourism = (tags.get(k) for k in ('amenity','shop','tourism'))
    industrial, man_made = tags.get('industrial'), tags.get('man_made')
    if amenity in {'bank','atm'}:
        return amenity, f'amenity={amenity}'
    if tags.get('landuse') == 'quarry':
        return 'mining', 'landuse=quarry'
    if industrial in {'mine','mining','quarry','oil_well'}:
        return 'mining', f'industrial={industrial}'
    if man_made in {'mineshaft','adit'}:
        return 'mining', f'man_made={man_made}'
    if man_made in {'works','factory'}:
        return 'industry', f'man_made={man_made}'
    if industrial in INDUSTRIAL:
        return 'industry', f'industrial={industrial}'
    if tourism in TOURISM:
        return 'tourism', f'tourism={tourism}'
    if shop in SHOP_SERVICE:
        return 'services', f'shop={shop}'
    if amenity in AMENITY_SERVICE:
        return 'services', f'amenity={amenity}'
    if shop in FOOD:
        return 'food_retail', f'shop={shop}'
    if shop and shop not in {'no','yes','vacant','closed','disused','abandoned','empty','construction'}:
        return 'other_retail', f'shop={shop}'
    return None


def feature(geometry, properties):
    return {'type':'Feature','geometry':mapping(geometry),'properties':properties}


def collection(features):
    return {'type':'FeatureCollection','features':features}


class Districts:
    def __init__(self, boundaries):
        self.features = boundaries['features']
        self.geometries = [shape(f['geometry']) for f in self.features]
        self.index = STRtree(self.geometries)

    def locate(self, point):
        matches = self.index.query(point,predicate='covered_by')
        if len(matches) == 1:
            return self.features[int(matches[0])]['properties']['okato']
        return None


def scan_osm(pbf, names):
    import osmium
    processor = osmium.FileProcessor(str(pbf)).with_locations('flex_mem').with_areas()
    timestamp = processor.header.get('osmosis_replication_timestamp')
    factory = osmium.geom.WKBFactory()
    requested = {REGION_ID, *RELATIONS.values()}
    boundaries, points, stats = {}, {}, Counter()
    for item in processor:
        if not (item.is_way() or item.is_node() or item.is_area()):
            continue
        category = classify(item.tags)
        boundary = item.is_area() and not item.from_way() and item.orig_id() in requested
        if not boundary and not category:
            continue
        try:
            if item.is_area():
                geom = wkb.loads(factory.create_multipolygon(item),hex=True)
                geom = geom if geom.is_valid else make_valid(geom)
                identifier = ('way/' if item.from_way() else 'relation/')+str(item.orig_id())
            elif item.is_node():
                geom = Point(item.location.lon,item.location.lat)
                identifier = f'node/{item.id}'
            else:
                geom = wkb.loads(factory.create_linestring(item),hex=True)
                identifier = f'way/{item.id}'
        except (RuntimeError, ValueError, osmium.InvalidLocationError):
            if boundary:
                raise
            stats['invalid_geometry'] += 1
            continue
        if geom.is_empty:
            continue
        if boundary:
            boundaries[item.orig_id()] = geom
        if category and (identifier not in points or item.is_area()):
            tags = item.tags
            street = ' '.join(filter(None,[tags.get('addr:street'),tags.get('addr:housenumber')]))
            address = ', '.join(filter(None,[tags.get('addr:city') or tags.get('addr:place'),street]))
            points[identifier] = (geom.representative_point(),category,tags.get('name:ru') or tags.get('name'),address,geom.geom_type)
    if requested.difference(boundaries):
        raise ValueError(f'В экстракте отсутствуют границы {requested.difference(boundaries)}')
    polygons = collection([feature(boundaries[rel],{'okato':code,'municipality':names[code],
                                                       'osm_id':f'relation/{rel}'}) for code,rel in RELATIONS.items()])
    district_index = Districts(polygons)
    region = boundaries[REGION_ID]
    rows = []
    for identifier,(point,(category,tag),name,address,kind) in points.items():
        code = district_index.locate(point)
        if not code and not region.covers(point):
            stats['outside_region'] += 1
            continue
        rows.append(dict(object_id=f'osm:{identifier}',source_id=identifier,source='OpenStreetMap',
                         name=name,object_type=category,economic_domain='Финансы' if category in {'bank','atm'} else
                         'Услуги' if category in {'services','tourism'} else 'Товары',
                         municipality_id=code,municipality_name=names.get(code),latitude=round(point.y,6),
                         longitude=round(point.x,6),address=address,observation_date=timestamp,collection_date=None,
                         data_quality_status='inside_municipality' if code else 'region_only',matched_tag=tag,source_geometry=kind))
    return polygons,feature(region,{'name':'Республика Бурятия','osm_id':f'relation/{REGION_ID}'}),rows,timestamp,dict(stats)
