"""
test_charts.py — run with:  pytest -v test_charts.py

Covers the dynamic chart recommender:
  * data-shape -> chart heuristics (kpi / pie / bar / line / scatter / bubble / histogram / grouped)
  * identifier-column demotion
  * explicit chart requests in the question (incl. 3D)
  * graceful fallbacks (3D requested but not enough measures, etc.)
  * the "never raises" contract on hostile input
  * spec shape invariants
  * end-to-end: NL2SQLEngine attaches a chart spec to DQL results, never to writes
"""
import datetime

import pytest
from sqlalchemy import create_engine, text

from charts import recommend_chart, _ALL_TYPES
from engine import NL2SQLEngine


_SPEC_KEYS = {"type", "x", "y", "z", "series", "size", "lat", "lon", "lat2", "lon2",
              "u", "v", "title", "reason", "options", "hide_table"}


def rc(rows, question="show me the data", operation="DQL"):
    return recommend_chart(question, "SELECT 1", operation, rows)


# --------------------------------------------------------------- spec invariants
def test_spec_always_has_all_keys():
    spec = rc([{"a": 1, "b": 2}])
    assert _SPEC_KEYS.issubset(spec.keys())
    assert spec["type"] in _ALL_TYPES + ["none"]
    assert isinstance(spec["y"], list)
    assert isinstance(spec["options"], list)


# --------------------------------------------------------------- non-chartable
def test_write_operation_gets_no_chart():
    assert rc([], operation="DML")["type"] == "none"
    assert rc([{"x": 1}], operation="DDL")["type"] == "none"


def test_empty_result_gets_no_chart():
    assert rc([])["type"] == "none"


# --------------------------------------------------------------- KPI
def test_single_row_single_numeric_is_kpi():
    spec = rc([{"total": 42}])
    assert spec["type"] == "kpi"
    assert spec["y"] == ["total"]


def test_single_row_multiple_numeric_is_kpi():
    spec = rc([{"revenue": 100, "cost": 60, "profit": 40}])
    assert spec["type"] == "kpi"
    assert set(spec["y"]) == {"revenue", "cost", "profit"}


# --------------------------------------------------------------- pie vs bar
def test_category_plus_measure_few_rows_is_pie():
    rows = [{"country": c, "sales": i} for i, c in enumerate(["IN", "US", "UK"])]
    spec = rc(rows)
    assert spec["type"] == "pie"
    assert spec["x"] == "country"
    assert spec["y"] == ["sales"]


def test_category_plus_measure_many_rows_is_bar():
    rows = [{"product": f"p{i}", "sales": i} for i in range(15)]
    spec = rc(rows)
    assert spec["type"] == "bar"
    assert spec["x"] == "product"


# --------------------------------------------------------------- time series
def test_temporal_plus_measure_is_line():
    rows = [{"day": f"2024-01-0{i}", "amount": i * 10} for i in range(1, 6)]
    spec = rc(rows)
    assert spec["type"] == "line"
    assert spec["x"] == "day"
    assert spec["y"] == ["amount"]


def test_datetime_objects_are_temporal():
    rows = [{"ts": datetime.date(2024, 1, i), "n": i} for i in range(1, 4)]
    spec = rc(rows)
    assert spec["type"] == "line"
    assert spec["x"] == "ts"


# --------------------------------------------------------------- scatter / bubble
def test_two_numeric_is_scatter():
    rows = [{"height": h, "weight": h * 2} for h in (1.5, 1.6, 1.7, 1.8)]
    spec = rc(rows)
    assert spec["type"] == "scatter"
    assert spec["x"] == "height"
    assert spec["y"] == ["weight"]


def test_three_numeric_is_bubble():
    rows = [{"gdp": i, "life": i * 2, "pop": i * 3} for i in range(1, 5)]
    spec = rc(rows)
    assert spec["type"] == "bubble"
    assert spec["x"] == "gdp" and spec["y"] == ["life"] and spec["size"] == "pop"
    assert "scatter3d" in spec["options"]  # 3D offered in the switcher


# --------------------------------------------------------------- histogram
def test_single_numeric_many_rows_is_histogram():
    rows = [{"age": a} for a in range(40)]
    spec = rc(rows)
    assert spec["type"] == "histogram"
    assert spec["x"] == "age"


# --------------------------------------------------------------- grouped (two categories)
def test_two_categories_plus_measure_is_grouped_bar():
    rows = [{"region": r, "product": p, "sales": 1}
            for r in ("N", "S") for p in ("A", "B")]
    spec = rc(rows)
    assert spec["type"] == "bar"
    assert spec["series"] == "product"
    assert "surface3d" in spec["options"]  # 3D surface offered for gridable data


# --------------------------------------------------------------- id demotion
def test_id_column_is_demoted_to_category():
    rows = [{"user_id": i, "spend": i * 10} for i in range(1, 4)]
    spec = rc(rows)
    # user_id must NOT be treated as a measure; it becomes the category axis.
    assert spec["type"] == "pie"
    assert spec["x"] == "user_id"
    assert spec["y"] == ["spend"]


# --------------------------------------------------------------- explicit intent
def test_explicit_pie_request():
    rows = [{"product": f"p{i}", "sales": i} for i in range(20)]  # would auto-bar
    spec = rc(rows, question="show this as a pie chart")
    assert spec["type"] == "pie"


def test_explicit_table_request():
    rows = [{"country": "IN", "sales": 1}]
    spec = rc(rows, question="just give me the raw data")
    assert spec["type"] == "table"


def test_explicit_line_via_trend_keyword():
    rows = [{"product": f"p{i}", "sales": i} for i in range(5)]
    spec = rc(rows, question="show the trend")
    assert spec["type"] == "line"


# --------------------------------------------------------------- 3D
def test_explicit_3d_scatter():
    rows = [{"a": i, "b": i * 2, "c": i * 3} for i in range(1, 5)]
    spec = rc(rows, question="plot a 3d scatter")
    assert spec["type"] == "scatter3d"
    assert spec["z"] == "c"


def test_generic_3d_keyword_maps_to_scatter3d():
    rows = [{"a": i, "b": i * 2, "c": i * 3} for i in range(1, 5)]
    spec = rc(rows, question="show it in 3d")
    assert spec["type"] == "scatter3d"


def test_explicit_surface_request():
    rows = [{"region": r, "product": p, "sales": 1}
            for r in ("N", "S") for p in ("A", "B")]
    spec = rc(rows, question="render a surface plot")
    assert spec["type"] == "surface3d"
    assert spec["series"] == "product"


def test_3d_scatter_falls_back_to_2d_when_too_few_measures():
    rows = [{"a": i, "b": i * 2} for i in range(1, 5)]  # only 2 numerics
    spec = rc(rows, question="3d scatter please")
    assert spec["type"] == "scatter"


def test_explicit_3d_bar_grid_with_two_categories():
    rows = [{"region": r, "product": p, "sales": 1}
            for r in ("N", "S") for p in ("A", "B")]
    spec = rc(rows, question="show a 3d bar chart")
    assert spec["type"] == "bar3d"
    assert spec["x"] == "region" and spec["series"] == "product"


def test_explicit_3d_bar_single_category():
    rows = [{"product": f"p{i}", "sales": i} for i in range(6)]
    spec = rc(rows, question="render as 3d bars")
    assert spec["type"] == "bar3d"
    assert spec["x"] == "product" and spec["series"] is None


def test_3d_bar_keyword_not_confused_with_generic_3d():
    # A category (for bar3d) plus 3 measures (so generic "3d" can resolve to scatter3d).
    rows = [{"name": f"n{i}", "a": i, "b": i * 2, "c": i * 3} for i in range(1, 5)]
    # "3d bar" must map to bar3d, NOT the generic 3d -> scatter3d
    assert rc(rows, question="3d bar")["type"] == "bar3d"
    assert rc(rows, question="just 3d")["type"] == "scatter3d"


def test_bar3d_offered_in_options_for_category_measure():
    rows = [{"product": f"p{i}", "sales": i} for i in range(10)]
    assert "bar3d" in rc(rows)["options"]


# --------------------------------------------------------------- chart-only mode
def test_explicit_chart_request_hides_table():
    rows = [{"country": c, "sales": i} for i, c in enumerate(["IN", "US", "UK"])]
    spec = rc(rows, question="show this as a pie chart")
    assert spec["type"] == "pie"
    assert spec["hide_table"] is True


def test_generic_graph_word_hides_table():
    rows = [{"country": c, "sales": i} for i, c in enumerate(["IN", "US", "UK"])]
    spec = rc(rows, question="give me a graph of sales by country")
    assert spec["hide_table"] is True


def test_no_viz_word_keeps_table():
    rows = [{"country": c, "sales": i} for i, c in enumerate(["IN", "US", "UK"])]
    spec = rc(rows, question="sales by country")
    assert spec["hide_table"] is False


def test_explicit_table_request_keeps_table():
    rows = [{"country": c, "sales": i} for i, c in enumerate(["IN", "US", "UK"])]
    spec = rc(rows, question="show the data as a table")
    assert spec["type"] == "table"
    assert spec["hide_table"] is False


def test_chart_requested_but_unchartable_keeps_table():
    # only a single text column -> falls back to table, so the table must NOT be hidden
    rows = [{"note": "hello"}]
    spec = rc(rows, question="show me a chart")
    assert spec["type"] in ("table", "kpi")
    if spec["type"] == "table":
        assert spec["hide_table"] is False


# =====================================================================================
# ECharts-GL family (8 types)
# =====================================================================================
def test_gl_scatter():
    spec = rc([{"a": i, "b": i * 2} for i in range(5)], question="scatter gl")
    assert spec["type"] == "scattergl"
    assert spec["x"] == "a" and spec["y"] == ["b"]


def test_gl_polar_bar():
    spec = rc([{"cat": c, "v": i} for i, c in enumerate("abcd")], question="polar bar")
    assert spec["type"] == "polarbar3d"
    assert spec["x"] == "cat" and spec["y"] == ["v"]


def test_gl_map3d_with_region_column():
    spec = rc([{"country": c, "sales": i} for i, c in enumerate(["India", "US"])], question="3d map")
    assert spec["type"] == "map3d"
    assert spec["x"] == "country" and spec["y"] == ["sales"]


def test_gl_map3d_falls_back_without_region():
    # "3d map" but no region column -> infeasible, falls back to auto (not map3d)
    spec = rc([{"a": i, "b": i * 2} for i in range(4)], question="3d map please")
    assert spec["type"] != "map3d"


def test_gl_graph():
    rows = [{"src": "a", "dst": "b"}, {"src": "a", "dst": "c"}, {"src": "b", "dst": "c"}]
    spec = rc(rows, question="network graph")
    assert spec["type"] == "graphgl"
    assert spec["x"] == "src" and spec["series"] == "dst"


def test_gl_globe_points():
    rows = [{"latitude": 1.0 + i, "longitude": 2.0 + i, "pop": i} for i in range(3)]
    spec = rc(rows, question="show on a globe")
    assert spec["type"] == "globe"
    assert spec["lat"] == "latitude" and spec["lon"] == "longitude"


def test_gl_bars_on_globe():
    rows = [{"lat": 1.0 + i, "lon": 2.0 + i, "pop": i} for i in range(3)]
    spec = rc(rows, question="bars on globe")
    assert spec["type"] == "bar3d_globe"
    assert spec["lat"] == "lat" and spec["lon"] == "lon" and spec["y"] == ["pop"]


def test_gl_flight_lines():
    rows = [{"start_lat": 1.0, "start_lon": 2.0, "end_lat": 3.0, "end_lon": 4.0}]
    spec = rc(rows, question="flight lines")
    assert spec["type"] == "lines3d"
    assert spec["lat"] == "start_lat" and spec["lat2"] == "end_lat"
    assert spec["lon"] == "start_lon" and spec["lon2"] == "end_lon"


def test_gl_flow_field():
    rows = [{"a": i, "b": i * 2, "c": i * 3, "d": i * 4} for i in range(4)]
    spec = rc(rows, question="flow field")
    assert spec["type"] == "flowgl"
    assert spec["x"] == "a" and spec["y"] == ["b"] and spec["u"] == "c" and spec["v"] == "d"


def test_gl_flow_field_needs_four_measures():
    rows = [{"a": i, "b": i * 2, "c": i * 3} for i in range(4)]  # only 3 numerics
    spec = rc(rows, question="flow field")
    assert spec["type"] != "flowgl"


def test_gl_options_offered_for_matching_shapes():
    # region + measure -> map3d offered; 2 categories -> graphgl; lat/lon -> globe
    geo_rows = [{"lat": 1.0 + i, "lon": 2.0 + i, "v": i} for i in range(3)]
    opts = rc(geo_rows)["options"]
    assert "globe" in opts and "bar3d_globe" in opts

    region_rows = [{"country": c, "sales": i} for i, c in enumerate(["India", "US"])]
    assert "map3d" in rc(region_rows)["options"]


def test_globe_keyword_not_confused_with_bar_on_globe():
    rows = [{"lat": 1.0 + i, "lon": 2.0 + i, "pop": i} for i in range(3)]
    assert rc(rows, question="3d bar on globe")["type"] == "bar3d_globe"
    assert rc(rows, question="show the globe")["type"] == "globe"


# --------------------------------------------------------------- never raises
@pytest.mark.parametrize("rows", [
    [{"a": object()}],
    [{"a": None, "b": None}],
    [{}],
    [{"weird": {"nested": 1}}],
    [{"mixed": 1}, {"mixed": "two"}, {"mixed": None}],
])
def test_never_raises_on_hostile_input(rows):
    spec = rc(rows)
    assert _SPEC_KEYS.issubset(spec.keys())
    assert spec["type"] in _ALL_TYPES + ["none"]


def test_title_truncation():
    q = "x" * 200
    spec = rc([{"a": 1, "b": 2}], question=q)
    assert len(spec["title"]) <= 81  # 80 chars + ellipsis


# =====================================================================================
# End-to-end: the engine attaches a chart spec
# =====================================================================================
class _FakeResponse:
    def __init__(self, content):
        self.content = content


class _FakeLLM:
    def __init__(self, sql):
        self._sql = sql

    def invoke(self, messages):
        blob = "\n".join(c for _, c in messages) if isinstance(messages[0], tuple) else str(messages)
        if "SQL engineer" in blob or "Return one SQL statement" in blob:
            return _FakeResponse(f"```sql\n{self._sql}\n```")
        return _FakeResponse("A concise answer.")


@pytest.fixture
def sales_engine():
    eng = create_engine("sqlite+pysqlite:///:memory:")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE sales (country TEXT, total INTEGER)"))
        c.execute(text("INSERT INTO sales VALUES ('IN',30),('US',50),('UK',20)"))
    return eng


def test_engine_attaches_chart_to_dql(sales_engine):
    eng = NL2SQLEngine(db_engine=sales_engine,
                       llm=_FakeLLM("SELECT country, total FROM sales"))
    res = eng.process("sales by country")
    assert res["status"] == "completed"
    assert res["chart"] is not None
    assert res["chart"]["type"] in ("pie", "bar")
    assert res["chart"]["x"] == "country"


def test_engine_no_chart_for_write(sales_engine):
    eng = NL2SQLEngine(db_engine=sales_engine,
                       llm=_FakeLLM("DELETE FROM sales WHERE country = 'UK'"))
    res = eng.process("remove UK")
    assert res["status"] == "awaiting_confirmation"
    final = eng.confirm(res["thread_id"], approve=True)
    assert final["status"] == "completed"
    # writes return no rows -> no chart
    assert final["chart"]["type"] == "none"
