"""Interactive supply-chain allocation demonstrator."""
from pathlib import Path
import io
import json
import zipfile
import hashlib

import numpy as np
import pandas as pd
import networkx as nx
import streamlit as st
import altair as alt
from impact import panel
from globe import display, EVENTS
from src.models.service_first import solve_service_first, build_network_model, _maximum_delivery_target
from src.models.minimum_service import solve_minimum_service_cost

st.set_page_config(page_title="Allocation Lab | Supply-chain planning", layout="wide")
ROOT = Path(__file__).resolve().parent
with st.sidebar:
    st.markdown("### Allocation Lab")
    st.caption("SUPPLY-CHAIN PLANNING")
    theme = st.selectbox("Appearance", ["Midnight blue", "Deep teal"])
    st.caption("Compare the cheapest shipping plan with protection for the least-served market.")
    st.divider()
C = dict(bg="#050e1c", panel="#0b1b30", ink="#eef6ff", muted="#abc2d9",
         accent="#67deff", second="#60ebbf", border="#213751")
if theme == "Deep teal":
    C.update(bg="#031919",panel="#0b292b",accent="#78eecc",second="#82c2ff")
st.markdown(f"""<style>
.stApp,[data-testid="stHeader"] {{background:{C['bg']};color:{C['ink']}}}
[data-testid="stSidebar"] {{background:{C['panel']};border-right:1px solid {C['border']}}}
.block-container {{max-width:1600px;padding-top:4.4rem;padding-bottom:3rem}}
h1 {{font-size:clamp(1.45rem,2.8vw,2.2rem)!important;letter-spacing:-1px}}
.eyebrow {{color:{C['accent']};font:bold 12px monospace;letter-spacing:2px}}
</style><div class="eyebrow">ALLOCATION LAB &nbsp; / &nbsp; SHIV SOLANKI</div>""",unsafe_allow_html=True)
st.title("Supply chain disruption simulator")
folder = None

def check(nodes, arcs):
    for table, columns in [(nodes, ["capacity_units", "demand_units"]),
                           (arcs, ["route_capacity_units", "cost_per_unit", "total_lead_time_days"])]:
        for col in columns:
            table[col] = pd.to_numeric(table[col], errors="raise")
            if not np.isfinite(table[col]).all() or (table[col] < 0).any():
                raise ValueError(f"{col} must contain finite, nonnegative numbers.")
    if len(nodes) > 150 or len(arcs) > 1500:
        raise ValueError("This demo accepts at most 150 nodes and 1,500 routes.")
    markets = nodes.loc[nodes.node_type.eq("market")]
    if markets.empty or (markets.demand_units <= 0).any():
        raise ValueError("Include markets with strictly positive demand.")
    if nodes.loc[~nodes.node_type.eq("market"), "demand_units"].ne(0).any():
        raise ValueError("Only market nodes may have demand.")
    graph = nx.DiGraph()
    graph.add_nodes_from(nodes.node_id)
    graph.add_edges_from(zip(arcs.source, arcs.target))
    if not nx.is_directed_acyclic_graph(graph):
        raise ValueError("This version requires a directed acyclic network.")
    build_network_model(nodes, arcs)


def validate(nodes, arcs, flows, maximum):
    f = arcs.merge(flows[["arc_id", "flow_units"]], on="arc_id", validate="one_to_one")
    if len(f) != len(arcs) or not np.isfinite(f.flow_units).all():
        raise ValueError("Invalid solver flow output.")
    if (f.flow_units < -1e-4).any() or (f.flow_units > f.route_capacity_units + 1e-4).any():
        raise ValueError("Route capacity validation failed.")
    incoming = f.groupby("target").flow_units.sum()
    outgoing = f.groupby("source").flow_units.sum()
    rows = []
    for n in nodes.itertuples():
        a, b = float(incoming.get(n.node_id, 0)), float(outgoing.get(n.node_id, 0))
        if n.node_type == "market":
            if a < -1e-4 or a > n.demand_units + 1e-4 or abs(b) > 1e-4:
                raise ValueError("Market balance validation failed.")
            rows.append(dict(market=n.node_id, demand_units=n.demand_units,
                             delivered_units=a, unmet_demand_units=n.demand_units-a,
                             fulfilment_pct=100*a/n.demand_units))
        elif n.node_type == "supplier":
            if abs(a) > 1e-4 or b > n.capacity_units+1e-4:
                raise ValueError("Supplier validation failed.")
        elif abs(a-b) > 1e-4 or a > n.capacity_units+1e-4:
            raise ValueError("Node balance validation failed.")
    m = pd.DataFrame(rows)
    if abs(m.delivered_units.sum()-maximum) > 1e-4:
        raise ValueError("Maximum delivery consistency check failed.")
    return f, m


mode = st.sidebar.radio("Input source", ["Sample library", "Upload CSV files"])
samples = {
    "Asia to Europe · 12 facilities and markets": ("network", "Synthetic network informed by UNCTAD data · 20 routes · divisible shipments · model cost units"),
    "01 · Shared shortage": ("01_shared_shortage", "200 units demanded, 120 available. See the cost of moving from 20% to 60% minimum fulfilment."),
    "02 · Full delivery": ("02_full_delivery", "Supply and routes can cover all demand. Both policies should serve both markets fully."),
    "03 · Disconnected market": ("03_disconnected_market", "Market B has no available incoming capacity. Protection cannot repair a disconnected market."),
    "04 · Two-depot distribution": ("04_two_depot", "Two suppliers, two depots and three markets. Compare allocations, then close a route or reduce depot capacity."),
}
if mode == "Sample library":
    selected = st.sidebar.selectbox("Sample scenario", list(samples))
    folder, description = samples[selected]
    nodes = pd.read_csv(ROOT / "samples" / folder / "nodes.csv")
    arcs = pd.read_csv(ROOT / "samples" / folder / "routes.csv")
    st.sidebar.caption(description)
    if folder == "network":
        nodes["capacity_units"] = nodes.capacity_units.astype(float)
        nodes["demand_units"] = nodes.demand_units.astype(float)
        control, capacity, policy = st.columns([1.2,1,1.2])
        event = control.selectbox("Disruption", EVENTS, key="disruption")
        policy_name = policy.selectbox("Show routes for", ["Service-first cost", "Minimum-service protection"])
        if event.startswith("Netherlands"):
            pct = capacity.slider("Dutch depot capacity remaining (%)", 0, 100, 40, 1, key="depot_pct")
            depot_base = float(nodes.loc[nodes.node_id.eq("DC_NLD"), "capacity_units"].iloc[0])
            nodes.loc[nodes.node_id.eq("DC_NLD"), "capacity_units"] *= pct / 100
        elif event.startswith("China"):
            nodes.loc[nodes.node_id.eq("SUP_CHN"), "capacity_units"] = 0
        elif event.startswith("Close"):
            arcs.loc[arcs.arc_id.eq("A09"), "route_capacity_units"] = 0
        elif event.startswith("Demand"):
            surge = capacity.slider("Demand increase (%)", 0, 100, 15)
            nodes["demand_units"] = (nodes.demand_units * (1 + surge / 100)).round()
        if event not in (EVENTS[0], EVENTS[4]):
            capacity.metric("Network status", ["", "All facilities online", "China offline", "A09 closed"][EVENTS.index(event)])
    with st.sidebar.expander("Download this sample for CSV upload"):
        st.download_button("Download nodes.csv", nodes.to_csv(index=False), "nodes.csv")
        st.download_button("Download routes.csv", arcs.to_csv(index=False), "routes.csv")
else:
    st.caption("Use synthetic or non-confidential data only. Maximum 2 MB per CSV.")
    a, b = st.columns(2)
    nu = a.file_uploader("Nodes CSV", type="csv")
    au = b.file_uploader("Routes CSV", type="csv")
    with st.expander("CSV format"):
        st.write("Nodes: node_id, node_type, capacity_units, demand_units. Types: supplier, origin_gateway, destination_gateway, distribution_centre, market.")
        st.write("Routes: arc_id, source, target, route_capacity_units, cost_per_unit. Optional: total_lead_time_days. Use the same planning horizon and cost units across the network.")
    if nu is None or au is None:
        st.info("Upload the nodes.csv and routes.csv from the same sample folder.")
        st.stop()
    try:
        nodes = pd.read_csv(nu, nrows=151, usecols=["node_id","node_type","capacity_units","demand_units"], dtype={"node_id":str})
        arcs = pd.read_csv(au, nrows=1501, usecols=lambda c: c in {"arc_id","source","target","route_capacity_units","cost_per_unit","total_lead_time_days"}, dtype={"arc_id":str,"source":str,"target":str})
        for ids in (nodes.node_id, arcs.arc_id, arcs.source, arcs.target):
            if not ids.str.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_. -]{0,63}", na=False).all():
                raise ValueError("Use IDs of 1–64 characters starting with a letter, digit or underscore. Spaces, dots and hyphens are also allowed after the first character.")
    except Exception as exc:
        st.error(f"Cannot read CSV inputs: {exc}")
        st.stop()
if "total_lead_time_days" not in arcs:
    arcs["total_lead_time_days"] = 0.
try:
    check(nodes, arcs)
except Exception as exc:
    st.error(f"Input validation: {exc}")
    st.stop()
key = hashlib.sha256((nodes.to_csv(index=False)+arcs.to_csv(index=False)).encode()).hexdigest()[:12]
editor = st.sidebar if folder == "network" else st.container()
with editor.expander("Edit facilities, demand and routes"):
    st.caption("Edit numbers directly. Mark a route closed to set its effective capacity to zero. Market capacity is unused; market demand limits deliveries.")
    left, right = st.tabs(["Facilities & market demand", "Routes & costs"])
    with left:
        edited_nodes = st.data_editor(nodes, key=f"nodes_{key}", disabled=[c for c in nodes if c not in ["capacity_units", "demand_units"]], hide_index=True)
    with right:
        editable_arcs = arcs.copy()
        editable_arcs["closed"] = False
        edited_arcs = st.data_editor(editable_arcs, key=f"arcs_{key}", disabled=[c for c in arcs if c not in ["route_capacity_units", "cost_per_unit"]], hide_index=True)
if folder == "network" and event.startswith("Netherlands"):
    remaining = float(edited_nodes.loc[edited_nodes.node_id.eq("DC_NLD"), "capacity_units"].iloc[0])
    change = 100 * (remaining / depot_base - 1)
    direction = "loss" if change < 0 else "increase"
    delta = f"{abs(change):.2f}".rstrip("0").rstrip(".")
    status = f"{delta}% capacity {direction}" if abs(change) > .005 else "original capacity"
    st.caption(f"Simulation · Dutch depot only · {status} · {depot_base:g} → {remaining:,.2f} units. "
               "Other facilities have separate capacities.")
effective = edited_arcs.drop(columns="closed").copy()
effective.loc[edited_arcs.closed, "route_capacity_units"] = 0.
if mode == "Sample library" or st.button("Solve and compare both policies", type="primary"):
    try:
        check(edited_nodes, effective)
        with st.spinner("Solving both allocation policies…"):
            shortage = _maximum_delivery_target(edited_nodes, effective)
            demand = float(edited_nodes.loc[edited_nodes.node_type.eq("market"), "demand_units"].sum())
            maximum = demand-shortage
            results, downloads = {}, {}
            for label in ["Service-first cost", "Minimum-service protection"]:
                if maximum == 0:
                    flows = effective.copy()
                    flows["flow_units"] = 0.
                    summary = {"solver_status": "Analytical zero delivery", "total_cost": 0.}
                elif label == "Service-first cost":
                    summary, flows, _ = solve_service_first(edited_nodes, effective, secondary_objective="cost")
                else:
                    summary, flows, _ = solve_minimum_service_cost(edited_nodes, effective, maximum)
                f, m = validate(edited_nodes, effective, flows, maximum)
                results[label] = dict(summary=summary, flows=f, markets=m)
            st.session_state["result"] = (edited_nodes.copy(), effective.copy(), results)
    except Exception as exc:
        st.session_state.pop("result", None)
        st.error(f"Scenario could not be solved: {exc}")
if "result" not in st.session_state:
    st.stop()
rn, ra, results = st.session_state["result"]
if not rn.equals(edited_nodes) or not ra.equals(effective):
    st.warning("Inputs changed. Click Solve to refresh results.")
    st.stop()

rows=[]
for label, r in results.items():
    m = r["markets"]
    rows.append({"policy": label, "delivered_units": m.delivered_units.sum(), "shortage_units": m.unmet_demand_units.sum(), "shipping_cost": r["summary"]["total_cost"], "minimum_market_fulfilment_pct": m.fulfilment_pct.min()})
comparison = pd.DataFrame(rows).set_index("policy")
pretty = comparison.rename(columns={"delivered_units":"Delivered units", "shortage_units":"Unfulfilled units", "shipping_cost":"Shipping cost", "minimum_market_fulfilment_pct":"Lowest fulfilment (%)"})

gain = comparison.iloc[1].minimum_market_fulfilment_pct-comparison.iloc[0].minimum_market_fulfilment_pct
extra = comparison.iloc[1].shipping_cost-comparison.iloc[0].shipping_cost
a, b = comparison.iloc[0], comparison.iloc[1]
premium = f"{extra/a.shipping_cost:+.2%}" if a.shipping_cost > 1e-7 else f"{extra:+.2f} units"
if premium in ("-0.00%", "+0.00%") or (a.shipping_cost <= 1e-7 and abs(extra) < 0.005):
    premium = "0%"
cards = [("Lowest fulfilment · cost first", f"{a.minimum_market_fulfilment_pct:.2f}%"), ("With market protection", f"{b.minimum_market_fulfilment_pct:.2f}%"), ("Shipping cost change", premium)]
st.markdown(f"""<style>
.kpis {{margin-bottom:14px;display:grid;grid-template-columns:repeat(3,1fr);gap:12px}}
.kpis div {{background:{C['panel']};padding:16px;border:1px solid {C['border']};border-radius:10px;font-size:14px}}
.kpis b {{display:block;font-size:32px;color:{C['accent']};font-variant-numeric:tabular-nums}}
.kpis div:nth-child(2) b {{color:{C['second']}}}
@media(max-width:650px){{.kpis{{grid-template-columns:1fr 1fr;gap:6px}}.kpis div{{padding:9px;font-size:13px}}.kpis b{{font-size:24px}}.kpis div:last-child{{grid-column:span 2;display:flex;align-items:center;justify-content:space-between}}}}
</style>""" + '<div class="kpis">' + ''.join(f'<div>{name}<b>{value}</b></div>' for name,value in cards) + '</div>',unsafe_allow_html=True)
if folder == "network":
    other = next(v for name, v in results.items() if name != policy_name)
    display(rn, results[policy_name], other, event)
    st.caption("Synthetic network · Illustrative locations and arcs, not actual shipping paths. Select a facility or route to inspect solved flows. Gold marks the restricted Dutch depot or selected link.")
st.write(f"Both plans deliver **{a.delivered_units:,.2f} units** and leave **{abs(a.shortage_units):,.2f} unfilled**. Shipping cost changes from **{a.shipping_cost:,.2f}** to **{b.shipping_cost:,.2f}** ({premium}).")
if gain > 0.001:
    st.success(f"Minimum fulfilment across markets rises by {gain:.2f} percentage points.")
else:
    st.info("Both plans achieve the same minimum service level to two decimal places." if abs(gain)<0.0001 else "The difference in service is below 0.001 percentage points.")
st.caption("Both policies maximise delivery. The first then minimises cost. The second maximises the lowest share of demand served before minimising cost.")
impact_files = panel(results, folder or key)
chart = pd.DataFrame({label: r["markets"].set_index("market").fulfilment_pct for label,r in results.items()})
if mode == "Sample library" and folder == "network":
    chart.rename(index={"MKT_GBR":"UK", "MKT_DEU":"Germany", "MKT_FRA":"France"}, inplace=True)
long = chart.rename_axis("Market").reset_index().melt(id_vars="Market", var_name="Policy", value_name="Fulfilment")
long["Fulfilment"] = long.Fulfilment.clip(0, 100)
plot = alt.Chart(long).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
    x=alt.X("Market:N", axis=alt.Axis(labelAngle=0), title=None),
    xOffset="Policy:N",
    y=alt.Y("Fulfilment:Q", scale=alt.Scale(domain=[0,100]), title="Demand fulfilled (%)"),
    color=alt.Color("Policy:N", scale=alt.Scale(domain=list(results), range=[C["accent"], C["second"]]), legend=alt.Legend(orient="bottom", columns=1, title=None)),
    tooltip=["Market:N", "Policy:N", alt.Tooltip("Fulfilment:Q", format=".2f")],
).properties(height=300).configure_view(stroke=None).configure_axis(labelColor=C["ink"], titleColor=C["muted"], gridColor=C["border"]).configure_legend(labelColor=C["ink"]).configure(background=C["panel"])
st.altair_chart(plot, width="stretch")
with st.expander("Detailed comparison"):
    st.dataframe(pretty.round(2), width="stretch")
st.subheader("Route allocations")
label = policy_name if folder == "network" else st.selectbox("Show routes for", list(results))
r = results[label]
# JSON quoting prevents uploaded IDs from injecting DOT markup.
q = json.dumps
lines=[f'digraph G {{ rankdir=LR; bgcolor="{C["panel"]}"; pad="0.4"; nodesep="0.5"; ranksep="0.8";',
       f'node [shape=box, style="rounded,filled", fillcolor="{C["bg"]}", color="{C["border"]}", fontcolor="{C["ink"]}", fontname="Helvetica", margin="0.2,0.15"];',
       f'edge [fontname="Helvetica", fontsize=10, fontcolor="{C["muted"]}"];']
for n in rn.itertuples():
    lines.append(f'{q(n.node_id)} [label={q(n.node_id+chr(10)+n.node_type)}];')
for a in r["flows"].itertuples():
    color = "#c0392b" if a.route_capacity_units == 0 else C["second"] if a.flow_units > 1e-6 else C["muted"]
    text = f"{a.arc_id}: {max(0,a.flow_units):.2f} / {a.route_capacity_units:.2f}"
    lines.append(f'{q(a.source)} -> {q(a.target)} [label={q(text)}, color="{color}"];')
lines.append("}")
with st.expander("Network diagram", expanded=folder != "network"):
    st.graphviz_chart("\n".join(lines))
st.caption("Route labels: allocated flow / effective capacity. Red: unavailable; teal: used; grey: unused. These are abstract logistics links, not mapped roads.")
st.dataframe(r["markets"].round(4), hide_index=True)
with st.expander("Route allocations and numerical details"):
    st.dataframe(r["flows"], hide_index=True)
    st.json(r["summary"])
    st.write("Flow validation tolerance: 0.0001 units. Minimum-service fraction allowance: 0.0000001. Aggregate max-flow checks share NetworkX with the baseline solver; no independent cost certificate is supplied here.")
buffer=io.BytesIO()
with zipfile.ZipFile(buffer,"w",zipfile.ZIP_DEFLATED) as bundle:
    for name, content in impact_files.items():
        bundle.writestr(name, content)
    bundle.writestr("scenario_nodes.csv",rn.to_csv(index=False))
    bundle.writestr("scenario_routes.csv",ra.to_csv(index=False))
    bundle.writestr("comparison.csv",comparison.to_csv())
    for i,(label,r) in enumerate(results.items()):
        bundle.writestr(f"policy_{i+1}_flows.csv",r["flows"].to_csv(index=False))
        bundle.writestr(f"policy_{i+1}_markets.csv",r["markets"].to_csv(index=False))
st.download_button("Download scenario and both allocations",buffer.getvalue(),"allocation_results.zip","application/zip")
st.caption("Uploading operational data does not make the model operationally validated. This version excludes inventories over time, vehicle scheduling, uncertainty and live traffic. Uploads are used for the current app session; the app does not write them to disk.")
