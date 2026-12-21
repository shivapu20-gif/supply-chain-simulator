"""Run: python smoke_test.py. Exercises five samples under both themes."""
from pathlib import Path
import os
from streamlit.testing.v1 import AppTest
os.chdir(Path(__file__).resolve().parent)
at=AppTest.from_file('app.py', default_timeout=30).run()
assert not at.exception and not at.error

def select(label):
    return next(w for w in at.selectbox if w.label == label)

for theme in ['Burgundy & parchment', 'Haze blue & green']:
    select('Appearance').set_value(theme).run()
    options=list(select('Sample scenario').options)
    for option in options:
        select('Sample scenario').set_value(option).run()
        if option.startswith('Asia'):
            assert abs(at.session_state['result'][2]['Service-first cost']['summary']['total_cost']-29618.452)<.001
        assert not at.exception and not at.error, ([e.message for e in at.exception], [e.value for e in at.error])
        nodes, arcs, results=at.session_state['result']
        if option.startswith('01'):
            for label, cost in [('Service-first cost',280.),('Minimum-service protection',360.)]:
                assert abs(results[label]['summary']['total_cost']-cost) < .001
        if option.startswith('02'):
            assert abs(results['Service-first cost']['markets'].delivered_units.sum()-200)<.0001
        if option.startswith('03'):
            assert abs(results['Minimum-service protection']['markets'].fulfilment_pct.min())<.0001
        print('PASS:', theme, option)
print('PASS: all samples render and solve under both themes.')
