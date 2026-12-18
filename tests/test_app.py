from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_routes_and_municipality_filter():
    app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'),default_timeout=70).run()
    routes=app.sidebar.radio[0].options
    assert len(routes)==10
    for route in routes:
        app.sidebar.radio[0].set_value(route).run()
        assert not app.exception, route
    app.sidebar.radio[0].set_value('Рынок труда').run()
    all_count=app.metric[0].value
    app.selectbox[0].set_value('Улан-Удэ').run()
    assert not app.exception
    assert app.metric[0].value not in {'0',all_count}
    app.sidebar.radio[0].set_value('Методы и сценарии').run()
    app.slider[0].set_value(0).run()
    assert not app.exception
    app.multiselect[0].set_value([]).run()
    assert not app.exception
    assert any('Выберите критерий' in notice.value for notice in app.info)
    app.sidebar.radio[0].set_value('Каталог данных').run()
    status_filter=app.multiselect[0]
    for status in status_filter.options:
        app.multiselect[0].set_value([status]).run()
        assert not app.exception, status
        assert 'Записей' in app.dataframe[0].value.columns
