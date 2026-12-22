import pandas as pd
import pytest
from impact import RATES, evaluate
from streamlit.testing.v1 import AppTest

def test_business_impact():
    app=AppTest.from_file('app.py',default_timeout=40).run()
    assert not app.exception
    assert any("60% capacity loss" in x.value and "325.20" in x.value for x in app.caption)
    results=app.session_state['result'][2]
    rates=pd.DataFrame(0.,index=['MKT_FRA','MKT_GBR','MKT_DEU'],columns=RATES)
    freight=dict.fromkeys(results,0.)
    def advantage():
        totals=evaluate(results,rates,freight).loc["Total modelled cost"]
        return totals.iloc[0]-totals.iloc[1]
    assert advantage()==pytest.approx(-231.839,abs=.002)
    rates['Penalty']=10.
    assert advantage()==pytest.approx(-231.839,abs=.003)
    rates.loc['MKT_GBR','Lost margin']=10.
    assert advantage()==pytest.approx(180.275,abs=.003)
    freight['Minimum-service protection']=200.
    assert advantage()==pytest.approx(-19.725,abs=.003)
    rates.loc['MKT_FRA','Other loss']=-1
    with pytest.raises(ValueError):
        advantage()
    app.slider[0].set_value(100).run()
    assert any("original capacity" in x.value for x in app.caption)
