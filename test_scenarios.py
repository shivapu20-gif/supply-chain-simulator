from streamlit.testing.v1 import AppTest
def test_scenarios():
    app=AppTest.from_file("app.py",default_timeout=20).run()
    event=lambda: next(s for s in app.selectbox if s.label=="Disruption")
    for i,total in enumerate([1111.2,1171,1158,1171,1347]):
        event().select_index(i).run()
        assert not app.exception and not app.error
        results=app.session_state["result"][2]
        for r in results.values():
            assert abs(r["markets"].delivered_units.sum()-total)<.0001
        if i==0:
            assert abs(results["Minimum-service protection"]["summary"]["total_cost"]-29850.291)<.01
