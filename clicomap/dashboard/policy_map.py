"""Emission and neighboring-exposure map used by result details."""
import json
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from . import theme
from .map_layer import _selected_sgg_from_event


def _map_selection(key):
    code = _selected_sgg_from_event(st.session_state.get(key))
    if code:
        st.session_state['rp_detail_region'] = code


def _geometry(geo):
    # Small WKB keys preserve geometry/order/CRS changes without re-encoding
    # coordinates as JSON on every result selection or theme change.
    identity = (tuple(geo.sgg_code.astype(str)), tuple(geo.geometry.to_wkb()), str(geo.crs))
    return _geometry_cached(identity, geo)


@st.cache_data(max_entries=2, show_spinner=False)
def _geometry_cached(identity, _geo):
    return json.loads(_geo[['sgg_code', 'geometry']].to_json())


def render(geo, frame, column, label, empty=False):
    limit = max(float(frame[column].abs().max()), 1e-6) if not empty else 1
    fig = px.choropleth_map(frame, geojson=_geometry(geo), locations='sgg_code',
                            featureidkey='properties.sgg_code', color=column, hover_name='sgg_name',
                            custom_data=['sgg_code'], map_style='white-bg',
                            center={'lat': 36.2, 'lon': 127.8}, zoom=5.35, height=440,
                            color_continuous_scale=['#328bbc', '#293544' if theme.is_dark() else '#edf1f4', '#c76539'], range_color=(-limit, limit),
                            labels={column: label})
    fig.update_traces(marker_line_width=.6, marker_line_color='#536579' if theme.is_dark() else '#bdc8ce',
                      hovertemplate='%{hovertext}<extra></extra>' if empty else
                      '%{hovertext}<br>' + label + ': %{z:,.3g}<extra></extra>')
    theme.style_fig(fig)
    if not empty:
        selected = geo[geo.sgg_code.isin(frame.loc[frame.targeted, 'sgg_code'])].to_crs(4326)
        points = selected.geometry.representative_point()
        fig.add_trace(go.Scattermap(lat=points.y, lon=points.x, mode='markers',
                                    marker=dict(size=9, color='#176e87' if not theme.is_dark() else '#7ccdec'),
                                    customdata=[[code] for code in selected.sgg_code],
                                    text=selected.sgg_code.map(frame.set_index('sgg_code').sgg_name),
                                    hovertemplate='%{text}<br>정책 입력 지역<extra></extra>', showlegend=False))
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), coloraxis_showscale=not empty,
                      coloraxis_colorbar=dict(title='', thickness=10, len=.65), clickmode='event+select')
    if empty:
        st.plotly_chart(fig, width='stretch', config={'displayModeBar': False, 'scrollZoom': False})
    else:
        key = f'rp_map_{column}'
        st.plotly_chart(fig, width='stretch', key=key, on_select=lambda: _map_selection(key),
                        selection_mode='points', config={'displayModeBar': False, 'scrollZoom': False})
