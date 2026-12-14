"""Latitude/longitude <-> position on the map, and distances."""
import math

# The map shows this part of the world. A position is placed in it as a percentage.
BBOX = {"lat_top": 51.54, "lat_bottom": 51.32, "lon_left": 5.30, "lon_right": 5.85}


def project(lat, lon):
    """Latitude/longitude -> (x, y) in percent of the map. Outside the map: on its edge."""
    x = (lon - BBOX["lon_left"]) / (BBOX["lon_right"] - BBOX["lon_left"]) * 100
    y = (BBOX["lat_top"] - lat) / (BBOX["lat_top"] - BBOX["lat_bottom"]) * 100
    return round(min(98, max(2, x)), 1), round(min(98, max(2, y)), 1)


def unproject(x, y):
    """(x, y) in percent of the map -> latitude/longitude. The reverse of project()."""
    lon = BBOX["lon_left"] + x / 100 * (BBOX["lon_right"] - BBOX["lon_left"])
    lat = BBOX["lat_top"] - y / 100 * (BBOX["lat_top"] - BBOX["lat_bottom"])
    return round(lat, 6), round(lon, 6)


def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in metres over the earth's surface between two points (great circle)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))
