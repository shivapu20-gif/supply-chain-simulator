"""Minimum-market-service policy for synthetic networks.

Preserve benchmarked maximum delivery, maximise minimum market
fulfilment, then minimise shipping cost within declared tolerances.
"""

import numpy as np
import pandas as pd
import pulp

from . import service_first as service_first_module

DELIVERY_CHECK_ATOL = 1e-4
MINIMUM_SERVICE_FRACTION_ALLOWANCE = 1e-7

def solve_minimum_service_cost(nodes, arcs, maximum_delivery):
    """Preserve aggregate delivery, maximise minimum service, then cut cost."""
    model, flows, shortages = (
        service_first_module.build_network_model(nodes, arcs)
    )

    market_nodes = nodes.loc[nodes["node_type"].eq("market")]
    if (market_nodes["demand_units"] <= 0).any():
        raise ValueError("This experiment requires positive market demand.")

    demand = float(market_nodes["demand_units"].sum())
    minimum_shortage = max(0.0, demand - maximum_delivery)

    model += (
        pulp.lpSum(shortages.values())
        <= minimum_shortage
        + service_first_module.SERVICE_ALLOWANCE_UNITS,
        "preserve_aggregate_service",
    )

    minimum_fraction = pulp.LpVariable(
        "minimum_market_fraction", lowBound=0, upBound=1
    )

    for index, node in enumerate(market_nodes.itertuples(index=False)):
        model += (
            node.demand_units - shortages[node.node_id]
            >= minimum_fraction * node.demand_units,
            f"minimum_service_{index}",
        )

    solver = service_first_module.get_solver()

    model.sense = pulp.LpMaximize
    model.setObjective(minimum_fraction)
    model.solve(solver)
    service_first_module.require_optimal(model, "Minimum-service stage")

    best_fraction = float(minimum_fraction.value())

    model += (
        minimum_fraction >= max(
            0.0,
            best_fraction - MINIMUM_SERVICE_FRACTION_ALLOWANCE,
        ),
        "preserve_minimum_service",
    )

    arc_lookup = arcs.set_index("arc_id")
    model.sense = pulp.LpMinimize
    model.setObjective(pulp.lpSum(
        float(arc_lookup.loc[arc, "cost_per_unit"]) * variable
        for arc, variable in flows.items()
    ))
    model.solve(solver)
    service_first_module.require_optimal(model, "Cost tie-breaker")

    flow_values = {
        arc: float(variable.value())
        for arc, variable in flows.items()
    }

    flow_results = arcs.copy(deep=True)
    flow_results["flow_units"] = flow_results["arc_id"].map(flow_values)

    market_rows = []
    for node in market_nodes.itertuples(index=False):
        delivery = sum(
            flow_values[arc]
            for arc in flows
            if arc_lookup.loc[arc, "target"] == node.node_id
        )
        shortage = float(shortages[node.node_id].value())

        np.testing.assert_allclose(
            delivery + shortage,
            node.demand_units,
            rtol=0,
            atol=DELIVERY_CHECK_ATOL,
        )

        market_rows.append({
            "market": node.node_id,
            "demand_units": node.demand_units,
            "delivered_units": delivery,
            "unmet_demand_units": shortage,
            "market_fulfilment_pct": (
                100 * delivery / node.demand_units
            ),
        })

    market_results = pd.DataFrame(market_rows)
    delivered = float(market_results["delivered_units"].sum())
    final_shortage = float(market_results["unmet_demand_units"].sum())
    actual_minimum = float(
        market_results["market_fulfilment_pct"].min()
    )

    np.testing.assert_allclose(
        delivered, maximum_delivery,
        rtol=0, atol=DELIVERY_CHECK_ATOL,
    )
    np.testing.assert_allclose(
        final_shortage, minimum_shortage,
        rtol=0, atol=DELIVERY_CHECK_ATOL,
    )

    if actual_minimum < 100 * best_fraction - 1e-4:
        raise AssertionError("Minimum market service was not preserved.")

    summary = {
        "total_cost": float(
            (
                flow_results["flow_units"]
                * flow_results["cost_per_unit"]
            ).sum()
        ),
        "fulfilled_demand_units": delivered,
        "unmet_demand_units": final_shortage,
        "minimum_market_fulfilment_pct": actual_minimum,
        "minimum_service_upper_bound_pct": (
            100 * maximum_delivery / demand
        ),
        "optimised_minimum_fraction": best_fraction,
        "aggregate_service_allowance_units": (
            service_first_module.SERVICE_ALLOWANCE_UNITS
        ),
        "minimum_service_fraction_allowance": (
            MINIMUM_SERVICE_FRACTION_ALLOWANCE
        ),
    }

    return summary, flow_results, market_results
