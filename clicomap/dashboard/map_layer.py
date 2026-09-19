"""Plotly selection adapter shared by the policy map and smoke checks."""
from collections.abc import Mapping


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
