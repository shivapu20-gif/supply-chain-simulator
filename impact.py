"""Optional cost comparison after solving. No change to either objective."""
import numpy as np
import pandas as pd
import streamlit as st

RATES = ["Lost margin", "Penalty", "Other loss"]


def evaluate(results, rates, emergency):
    """Compare both allocations against full demand on a common cost basis."""
    if not rates.index.is_unique or set(emergency) != set(results):
        raise ValueError("Check the market and policy labels.")
    values = np.r_[rates[RATES].to_numpy(float).ravel(), list(emergency.values())]
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Enter finite, nonnegative amounts in every field.")
    rows = {}
    for policy, result in results.items():
        missing = result["markets"].set_index("market").unmet_demand_units
        if set(missing.index) != set(rates.index):
            raise ValueError("The market list has changed.")
        missing = missing.clip(lower=0).mask(missing.abs() < 1e-5, 0)
        losses = rates[RATES].mul(missing, axis=0).sum()
        shipping = float(result["summary"]["total_cost"])
        rows[policy] = {"Shipping": shipping, "Emergency freight": emergency[policy],
                        **losses.to_dict(), "Total modelled cost": shipping + emergency[policy] + losses.sum()}
    table = pd.DataFrame(rows)
    if not np.isfinite(table.values).all():
        raise ValueError("Amounts exceed the numerical range. Reduce the input values.")
    return table


def panel(results, network):
    labels = list(results)
    ids = results[labels[0]]["markets"].market.tolist()
    key = "rates_" + network
    rates = pd.DataFrame(0., index=pd.Index(ids, name="Market"), columns=RATES)
    with st.expander("Business impact · Break-even analysis"):
        st.write("How much would protecting the least-served market cost?")
        st.caption("Enter amounts in the same cost units as shipping. Zero means excluded. "
                   "These estimates compare the two solved plans and do not change routing.")
        st.markdown("**Cost per unfulfilled unit, by market**")
        st.caption("Use contribution margin only for permanently lost sales. Add per-unit penalties "
                   "and other incremental losses separately. Count each cost once.")
        rates = st.data_editor(rates, disabled=["_index"], key=key, width="stretch",
                               column_config={col: st.column_config.NumberColumn(
                                   min_value=0., required=True, format="%.2f", step=.01) for col in RATES})
        st.markdown("**Additional emergency freight per plan**")
        st.caption("Enter the total surcharge outside the modelled shipping cost. Delivery quantities stay fixed.")
        cols = st.columns(2)
        freight = {name: cols[i].number_input(name, min_value=0., value=0., step=1.,
                                              key=f"{key}_freight_{i}") for i, name in enumerate(labels)}
        try:
            costs = evaluate(results, rates, freight)
        except ValueError as exc:
            st.error(str(exc))
            return {}
        difference = costs.iloc[:, 1] - costs.iloc[:, 0]
        premium = difference.loc[["Shipping", "Emergency freight"]].sum()
        avoided = -difference.loc[RATES].sum()
        net = avoided - premium
        if premium > .005:
            st.write(f"**Break-even** · Protection needs to avoid **{premium:,.2f}** cost units "
                     "of net shortage losses across all markets to cover its extra freight.")
        elif premium < -.005:
            st.write(f"Protection saves {abs(premium):,.2f} in freight. That is the extra shortage loss it can absorb before breaking even.")
        else:
            st.write("Freight costs are equal to two decimal places.")
        if not np.any(rates.values) and not any(freight.values()):
            st.info("Shipping only. Add market-specific costs to estimate the value of redistributing shortages.")
        elif abs(net) < .005:
            st.info("The plans break even to two decimal places under these assumptions.")
        else:
            st.write(f"**{labels[int(net > 0)]}** has the lower estimated cost by **{abs(net):,.2f}** model units.")
        st.dataframe(costs.round(2), width="stretch")
        st.caption("Total = shipping + emergency freight + lost margin + penalties + other losses. "
                   "Equal per-unit losses across markets give no benefit from redistributing a fixed shortage. "
                   "This is a scenario estimate, not observed profit.")
        return {"market_cost_assumptions.csv": rates.to_csv(), "business_impact.csv": costs.to_csv()}
