# Supply chain disruption simulator

[**Try the live simulator**](https://shiv-supply-chain.streamlit.app/)

**Shiv Solanki · MSc Data Science & Analytics, Brunel University London**

A Dutch distribution centre loses 60% of its capacity. Should a planner concentrate the shortage in one market to keep shipping costs low, or spread it across three markets?

This Streamlit app solves both policies on a synthetic Asia–Europe network. Change depot capacity, remove a supplier, close route A09 or increase demand. Each sample change reruns the optimisation. Inspect the route diagram and download both allocations as CSV files.

## A reproducible example

Select the Asia–Europe sample and leave the Dutch depot at 40% remaining capacity.

| Outcome | Lowest cost | Minimum-service protection |
|---|---:|---:|
| UK demand fulfilled | 83.57% | 94.89% |
| France | 100% | 94.89% |
| Germany | 100% | 94.89% |
| Total delivered | 1,111.20 | 1,111.20 |
| Shipping cost in model units | 29,618.45 | 29,850.29 |

The extra 0.78% buys an 11.32 percentage point improvement in the lowest fulfilment rate. Both plans leave 59.8 units undelivered. The choice changes who bears the shortage.

## How it works

1. NetworkX computes the maximum feasible delivery, accounting for facility and route limits.
2. The first policy minimises shipping cost at that delivery target.
3. The second maximises the smallest delivered-to-demand ratio at the same target, then minimises cost while preserving that service level within numerical tolerance.

PuLP formulates continuous linear programmes solved with CBC. Flows can be fractional. The app checks capacities, balances and delivery totals. The checks reuse the maximum-flow routine and do not independently certify cost optimality.

This is a post-dissertation extension. The network has 12 nodes and 20 routes, with synthetic operating assumptions informed by UNCTAD maritime indicators. These policies differ from the dissertation’s weighted cost, time and exposure comparison. Costs have no assumed currency. No real shipment data, live forecasts, vehicle schedules, inventory dynamics or market urgency weights are included. A disconnected market can make the minimum service level zero.

## Run locally

Use Python 3.12 from the repository root.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

For Streamlit Community Cloud select main, app.py and Python 3.12.

## Check the examples

```bash
python -m pip install pytest
python smoke_test.py
python -m pytest -q test_scenarios.py
```

The smoke test covers five samples in both themes. The scenario test checks total delivery for both policies under each preset and the protected cost for the Dutch depot disruption.

## Bring a network

Use the sidebar to download a sample pair or upload two non-confidential CSVs. Select **Solve and compare both policies** after editing uploaded inputs. Each file is limited to 2 MB. Use a directed acyclic network with at most 150 nodes and 1,500 routes. Use IDs up to 64 characters beginning with an ASCII letter, digit or underscore.

- Nodes require node_id, node_type, capacity_units and demand_units. Types are supplier, origin_gateway, destination_gateway, distribution_centre and market. Demand must be positive at markets and zero elsewhere.
- Routes require arc_id, source, target, route_capacity_units and cost_per_unit. The optional total_lead_time_days field defaults to zero. Keep units consistent across the network.

The four smaller examples illustrate shortages, full delivery, disconnection and two-depot routing. The ZIP export contains effective inputs and both policies’ results. Tiny differences in raw CSV totals reflect solver tolerances.

## Interactive globe

The Asia–Europe sample projects 12 locations and 20 directed links onto a rotating sphere. Drag or use arrow keys to rotate, scroll or pinch to zoom, and use the regional views to inspect Europe or Asia. Select a point or route on the map or in the inspector. Try the China supplier, Dutch depot or A09 to run a disruption. Presets run one disruption at a time. Changing presets can reset manual edits.

Switch allocation policy to update route flows. Highlight policy changes to see where volumes differ. Markers show direction only. Their speed does not represent transit time. The route inspector reports flow and capacity in model units. CSV networks and smaller examples use a diagram because they have no geographic metadata.

Facility positions are illustrative, and paths are raised arcs between endpoints. No map API key or tracking feed is needed. The border mesh and land polygons in earth.b64 are zlib-compressed, base64-encoded geometry derived from Natural Earth via [world-atlas 2.0.2](https://github.com/topojson/world-atlas) at 1:110m scale. See WORLD-ATLAS-LICENSE.

## Business impact and break-even

The 60% loss is a hypothetical reduction at the Dutch depot alone. The default slider leaves 40% of 813 units, or 325.2. The remaining network still delivers 1,111.2 of 1,171 units.

Open **Business impact · Break-even analysis** below the globe. All inputs start at zero. Estimate lost contribution margin, per-unit contractual penalties and other incremental losses for each market. Use one common cost unit. Enter additional emergency freight separately for each plan. Do not include costs already reflected in shipping, or count the same loss twice. The comparison assumes fixed deliveries and linear shortage costs. It does not model penalty thresholds or optimise for profit.

The protected plan costs 231.84 more in shipping in the default scenario. It breaks even if net avoided losses across markets cover that premium plus any extra emergency freight. Illustrative sensitivity check: enter 10 per unfilled unit for MKT_GBR only and zero elsewhere. The protected plan avoids about 412.11 in losses, reducing estimated total cost by about 180.28 model units. This is a hypothetical example, not a measured saving. The ZIP includes assumptions and cost comparisons. Run `python -m pytest -q test_impact.py test_scenarios.py` to check the examples.
