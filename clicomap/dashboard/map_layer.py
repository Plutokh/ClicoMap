"""Plotly selection adapter shared by the policy map and smoke checks."""
from collections.abc import Mapping


def selected_geojson_region(event, field):
    """Read the selected GeoJSON region from a deck.gl regions layer."""
    if not isinstance(event, Mapping):
        return None
    selection = event.get('selection', {})
    objects = selection.get('objects', {}) if isinstance(selection, Mapping) else {}
    regions = objects.get('regions', []) if isinstance(objects, Mapping) else []
    if regions and isinstance(regions[-1], Mapping):
        return regions[-1].get('properties', {}).get(field)
    return None


def _selected_sgg_from_event(event: object) -> str | None:
    """Streamlit Plotly selection event에서 가장 최근 시군구 코드를 읽는다."""
    if not isinstance(event, Mapping):
        return None

    selection = event.get("selection", {})
    if not isinstance(selection, Mapping):
        return None

    points = selection.get("points", [])
    if not isinstance(points, (list, tuple)):
        return None

    for point in reversed(points):
        if not isinstance(point, Mapping):
            continue
        location = point.get("location")
        if location:
            return str(location)

        # MapLibre 이벤트가 location을 비우는 버전에서도 custom_data로 복구한다.
        customdata = point.get("customdata")
        if isinstance(customdata, (list, tuple)) and customdata and customdata[0]:
            return str(customdata[0])
    return None
