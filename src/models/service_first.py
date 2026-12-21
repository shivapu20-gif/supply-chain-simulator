"""Service-first optimisation for synthetic supply-chain networks.

Stage 1 minimises aggregate shortage using CBC.

A node-split NetworkX maximum-flow calculation supplies the service
target for Stage 2, avoiding precision loss from summing CBC's returned
shortage values. The two primary-objective results must agree within
SOLUTION_CHECK_ATOL.

Stage 2 minimises cost or a weighted cost/time/exposure objective.
Exact service preservation is attempted first. A reported infeasibility
triggers one retry using the recorded SERVICE_ALLOWANCE_UNITS.

Run this file directly to execute six known-answer checks.
"""

import math

import networkx as nx
import numpy as np
import pandas as pd
import pulp


TOLERANCE = 1e-6
SERVICE_ALLOWANCE_UNITS = 1e-5
SOLUTION_CHECK_ATOL = 1e-4

TRANSSHIPMENT_TYPES = {
    "origin_gateway",
    "destination_gateway",
    "distribution_centre",
}


def get_solver():
    """Return an available CBC solver."""
    solver = pulp.PULP_CBC_CMD(msg=False)
    if not solver.available():
        raise RuntimeError("CBC solver is unavailable.")
    return solver


def require_optimal(model, stage):
    """Reject unsuccessful solves before interpreting their values."""
    status = pulp.LpStatus[model.status]
    if status != "Optimal":
        raise RuntimeError(f"{stage}: solver returned {status}.")


def nonnegative_number(value, label):
    """Validate a finite, nonnegative number."""
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} must be numerical.") from error

    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and nonnegative.")

    return number


def check_close(actual, expected, label):
    """Check a small known-answer example."""
    if actual is None or not math.isclose(
        actual,
        expected,
        rel_tol=TOLERANCE,
        abs_tol=TOLERANCE,
    ):
        raise AssertionError(
            f"{label}: expected {expected}, received {actual}."
        )


def build_network_model(nodes, arcs):
    """Build continuous flows, shortages and network constraints."""
    required_nodes = {
        "node_id",
        "node_type",
        "capacity_units",
        "demand_units",
    }
    required_arcs = {
        "arc_id",
        "source",
        "target",
        "route_capacity_units",
    }

    if not required_nodes.issubset(nodes.columns):
        raise ValueError("Missing required node columns.")
    if not required_arcs.issubset(arcs.columns):
        raise ValueError("Missing required route columns.")
    if nodes.empty or arcs.empty:
        raise ValueError("Node and route tables must not be empty.")

    for table, columns in [
        (nodes, ["node_id", "node_type"]),
        (arcs, ["arc_id", "source", "target"]),
    ]:
        for column in columns:
            valid = table[column].map(
                lambda value: (
                    isinstance(value, str) and bool(value.strip())
                )
            )
            if not valid.all():
                raise ValueError(
                    f"{column} must contain nonempty strings."
                )

    node_table = nodes.set_index("node_id")
    arc_table = arcs.set_index("arc_id")

    if not node_table.index.is_unique:
        raise ValueError("Duplicate node IDs.")
    if not arc_table.index.is_unique:
        raise ValueError("Duplicate route IDs.")

    node_ids = set(node_table.index)

    for column in ("source", "target"):
        if not set(arc_table[column]).issubset(node_ids):
            raise ValueError(f"A route has an unknown {column}.")

    if arc_table["source"].eq(arc_table["target"]).any():
        raise ValueError("Self-loop routes are not supported.")

    recognised_types = TRANSSHIPMENT_TYPES | {"supplier", "market"}
    if not node_table["node_type"].isin(recognised_types).all():
        raise ValueError("Unrecognised node type.")

    suppliers = node_table.index[
        node_table["node_type"].eq("supplier")
    ].tolist()
    markets = node_table.index[
        node_table["node_type"].eq("market")
    ].tolist()
    transshipment = node_table.index[
        node_table["node_type"].isin(TRANSSHIPMENT_TYPES)
    ].tolist()

    if not suppliers or not markets:
        raise ValueError("At least one supplier and market are required.")

    incoming = {
        node: arc_table.index[arc_table["target"].eq(node)].tolist()
        for node in node_table.index
    }
    outgoing = {
        node: arc_table.index[arc_table["source"].eq(node)].tolist()
        for node in node_table.index
    }

    if any(incoming[node] for node in suppliers):
        raise ValueError("Suppliers must not have incoming routes.")
    if any(outgoing[node] for node in markets):
        raise ValueError("Markets must not have outgoing routes.")

    model = pulp.LpProblem("Service_first_network", pulp.LpMinimize)

    flows = {
        arc: pulp.LpVariable(
            f"flow_{index}",
            lowBound=0,
            upBound=nonnegative_number(
                arc_table.loc[arc, "route_capacity_units"],
                f"Route capacity {arc}",
            ),
            cat="Continuous",
        )
        for index, arc in enumerate(arc_table.index)
    }

    shortages = {
        market: pulp.LpVariable(
            f"shortage_{index}",
            lowBound=0,
            cat="Continuous",
        )
        for index, market in enumerate(markets)
    }

    for index, supplier in enumerate(suppliers):
        capacity = nonnegative_number(
            node_table.loc[supplier, "capacity_units"],
            f"Supplier capacity {supplier}",
        )
        model += (
            pulp.lpSum(flows[a] for a in outgoing[supplier])
            <= capacity,
            f"supplier_capacity_{index}",
        )

    for index, node in enumerate(transshipment):
        capacity = nonnegative_number(
            node_table.loc[node, "capacity_units"],
            f"Node capacity {node}",
        )
        inbound = pulp.lpSum(flows[a] for a in incoming[node])
        outbound = pulp.lpSum(flows[a] for a in outgoing[node])

        model += inbound == outbound, f"conservation_{index}"
        model += inbound <= capacity, f"throughput_capacity_{index}"

    for index, market in enumerate(markets):
        demand = nonnegative_number(
            node_table.loc[market, "demand_units"],
            f"Market demand {market}",
        )
        model += (
            pulp.lpSum(flows[a] for a in incoming[market])
            + shortages[market] == demand,
            f"demand_balance_{index}",
        )

    return model, flows, shortages


def _maximum_delivery_target(nodes, arcs):
    """Calculate shortage without summing rounded CBC solution values.

    Inputs have already been validated by build_network_model.
    Node splitting represents the same capacity constraints.
    """
    graph = nx.DiGraph()
    source = ("terminal", "source")
    sink = ("terminal", "sink")
    graph.add_nodes_from([source, sink])

    demands = []

    for node in nodes.itertuples(index=False):
        entry = ("in", node.node_id)
        leave = ("out", node.node_id)

        if node.node_type == "market":
            demand = float(node.demand_units)
            demands.append(demand)
            graph.add_edge(entry, leave, capacity=demand)
            graph.add_edge(leave, sink, capacity=demand)
        else:
            capacity = float(node.capacity_units)
            graph.add_edge(entry, leave, capacity=capacity)

            if node.node_type == "supplier":
                graph.add_edge(source, entry, capacity=capacity)

    for arc in arcs.itertuples(index=False):
        entry = ("out", arc.source)
        leave = ("in", arc.target)
        capacity = float(arc.route_capacity_units)

        if graph.has_edge(entry, leave):
            graph[entry][leave]["capacity"] += capacity
        else:
            graph.add_edge(entry, leave, capacity=capacity)

    delivered = nx.maximum_flow_value(
        graph,
        source,
        sink,
        flow_func=nx.algorithms.flow.edmonds_karp,
    )

    return max(0.0, math.fsum(demands) - float(delivered))


def solve_service_first(
    scenario_nodes,
    scenario_arcs,
    secondary_objective="cost",
    *,
    cost_scale=None,
    lead_time_scale=None,
):
    """Minimise shortage, then optimise the secondary objective.

    Accepted objectives: "cost" and "multi_objective".
    Multi-objective weights: cost=0.25, time=0.25, exposure=0.40.

    Normalisation scales must come from the original network.

    CBC's Stage 1 result is checked against a maximum-flow service
    target. Stage 2 uses that target rather than the sum of rounded
    CBC shortage values. Any retry allowance is recorded.
    """
    if secondary_objective not in {"cost", "multi_objective"}:
        raise ValueError("Unknown secondary objective.")

    required = {"cost_per_unit", "total_lead_time_days"}
    if secondary_objective == "multi_objective":
        required.add("disruption_exposure_score")

    if not required.issubset(scenario_arcs.columns):
        raise ValueError("Missing required objective or metric columns.")

    model, flows, shortages = build_network_model(
        scenario_nodes, scenario_arcs
    )
    solver = get_solver()
    arc_table = scenario_arcs.set_index("arc_id")

    costs = {
        arc: nonnegative_number(
            arc_table.loc[arc, "cost_per_unit"], f"Cost {arc}"
        )
        for arc in flows
    }

    lead_times = {
        arc: nonnegative_number(
            arc_table.loc[arc, "total_lead_time_days"],
            f"Lead time {arc}",
        )
        for arc in flows
    }

    exposures = None
    if "disruption_exposure_score" in arc_table.columns:
        exposures = {
            arc: nonnegative_number(
                arc_table.loc[arc, "disruption_exposure_score"],
                f"Exposure {arc}",
            )
            for arc in flows
        }
        if any(value > 1 for value in exposures.values()):
            raise ValueError("Arc exposure scores must be between 0 and 1.")

    if secondary_objective == "multi_objective":
        cost_scale = nonnegative_number(cost_scale, "cost_scale")
        lead_time_scale = nonnegative_number(
            lead_time_scale, "lead_time_scale"
        )
        if cost_scale <= 0 or lead_time_scale <= 0:
            raise ValueError("Normalisation scales must be positive.")

    # Stage 1: minimise aggregate shortage using CBC.
    total_shortage = pulp.lpSum(shortages.values())
    model.setObjective(total_shortage)
    model.solve(solver)
    require_optimal(model, "Stage 1")

    stage1_reported_shortage = float(pulp.value(total_shortage))

    # Obtain a service target without summing CBC's rounded values.
    minimum_shortage = _maximum_delivery_target(
        scenario_nodes, scenario_arcs
    )

    if abs(stage1_reported_shortage - minimum_shortage) > SOLUTION_CHECK_ATOL:
        raise AssertionError(
            "Stage 1 differs from the maximum-flow target: "
            f"CBC={stage1_reported_shortage}, "
            f"maximum-flow target={minimum_shortage}"
        )

    # Stage 2: preserve the maximum-flow service target.
    model += total_shortage == minimum_shortage, "preserve_service"

    if secondary_objective == "cost":
        secondary_expression = pulp.lpSum(
            costs[a] * flows[a] for a in flows
        )
    else:
        secondary_expression = pulp.lpSum(
            (
                0.25 * costs[a] / cost_scale
                + 0.25 * lead_times[a] / lead_time_scale
                + 0.40 * exposures[a]
            ) * flows[a]
            for a in flows
        )

    model.setObjective(secondary_expression)
    model.solve(solver)

    service_allowance_used = 0.0
    service_preservation_mode = "exact_equality"

    if pulp.LpStatus[model.status] == "Infeasible":
        del model.constraints["preserve_service"]
        model += (
            total_shortage
            <= minimum_shortage + SERVICE_ALLOWANCE_UNITS,
            "preserve_service",
        )
        service_allowance_used = SERVICE_ALLOWANCE_UNITS
        service_preservation_mode = "numerical_allowance"
        model.solve(solver)

    require_optimal(model, "Stage 2")

    flow_values = {
        arc: float(flows[arc].value())
        for arc in flows
    }
    shortage_values = {
        market: float(shortages[market].value())
        for market in shortages
    }

    final_shortage = sum(shortage_values.values())

    if not math.isclose(
        final_shortage,
        minimum_shortage,
        rel_tol=0,
        abs_tol=SOLUTION_CHECK_ATOL,
    ):
        raise AssertionError(
            "Service preservation failed: "
            f"target={minimum_shortage}, stage 2={final_shortage}"
        )

    flow_results = scenario_arcs.copy(deep=True)
    flow_results["flow_units"] = flow_results["arc_id"].map(flow_values)

    node_table = scenario_nodes.set_index("node_id")
    market_results = pd.DataFrame([
        {
            "market": market,
            "demand_units": float(
                node_table.loc[market, "demand_units"]
            ),
            "unmet_demand_units": shortage_values[market],
            "delivered_units": sum(
                flow_values[arc]
                for arc in flows
                if arc_table.loc[arc, "target"] == market
            ),
        }
        for market in shortages
    ])

    demand = float(market_results["demand_units"].sum())
    delivered = float(market_results["delivered_units"].sum())

    if not math.isclose(
        delivered + final_shortage,
        demand,
        rel_tol=0,
        abs_tol=SOLUTION_CHECK_ATOL,
    ):
        raise AssertionError("Total demand balance failed.")

    total_cost = sum(costs[a] * flow_values[a] for a in flows)
    total_lead_time = sum(
        lead_times[a] * flow_values[a] for a in flows
    )

    average_lead_time = (
        total_lead_time / delivered
        if delivered > TOLERANCE else np.nan
    )
    average_exposure = (
        sum(exposures[a] * flow_values[a] for a in flows) / delivered
        if exposures is not None and delivered > TOLERANCE
        else np.nan
    )

    summary = {
        "solver_status": pulp.LpStatus[model.status],
        "secondary_objective": secondary_objective,
        "stage1_shortage_units": stage1_reported_shortage,
        "service_target_shortage_units": minimum_shortage,
        "service_preservation_mode": service_preservation_mode,
        "service_allowance_units": service_allowance_used,
        "total_demand_units": demand,
        "fulfilled_demand_units": delivered,
        "unmet_demand_units": final_shortage,
        "fulfilment_pct": (
            100 * delivered / demand
            if demand > TOLERANCE else np.nan
        ),
        "total_cost": total_cost,
        "flow_weighted_lead_time_days": average_lead_time,
        "flow_weighted_disruption_exposure": average_exposure,
    }

    return summary, flow_results, market_results


def run_known_answer_checks():
    """Check three warehouse capacities under both objectives."""
    nodes = pd.DataFrame([
        {
            "node_id": "S",
            "node_type": "supplier",
            "capacity_units": 12.0,
            "demand_units": 0.0,
        },
        {
            "node_id": "W",
            "node_type": "distribution_centre",
            "capacity_units": 6.0,
            "demand_units": 0.0,
        },
        {
            "node_id": "M",
            "node_type": "market",
            "capacity_units": 0.0,
            "demand_units": 10.0,
        },
    ])

    arcs = pd.DataFrame([
        {
            "arc_id": "SW",
            "source": "S",
            "target": "W",
            "route_capacity_units": 12.0,
            "cost_per_unit": 2.0,
            "total_lead_time_days": 1.0,
            "disruption_exposure_score": 0.2,
        },
        {
            "arc_id": "WM",
            "source": "W",
            "target": "M",
            "route_capacity_units": 12.0,
            "cost_per_unit": 3.0,
            "total_lead_time_days": 2.0,
            "disruption_exposure_score": 0.3,
        },
    ])

    for capacity in (6.0, 0.0, 12.0):
        test_nodes = nodes.copy(deep=True)
        test_nodes.loc[
            test_nodes["node_id"].eq("W"), "capacity_units"
        ] = capacity

        expected_delivery = min(10.0, capacity)

        for objective in ("cost", "multi_objective"):
            summary, flows, markets = solve_service_first(
                test_nodes,
                arcs,
                secondary_objective=objective,
                cost_scale=3.0,
                lead_time_scale=2.0,
            )

            check_close(
                summary["fulfilled_demand_units"],
                expected_delivery,
                "Delivered quantity",
            )
            check_close(
                summary["unmet_demand_units"],
                10.0 - expected_delivery,
                "Shortage",
            )
            check_close(
                summary["total_cost"],
                5.0 * expected_delivery,
                "Shipping cost",
            )

            for flow in flows["flow_units"]:
                check_close(flow, expected_delivery, "Route flow")

            check_close(
                markets["delivered_units"].sum(),
                expected_delivery,
                "Market delivery",
            )

            if expected_delivery > 0:
                check_close(
                    summary["flow_weighted_lead_time_days"],
                    3.0,
                    "Cumulative lead time",
                )
                check_close(
                    summary["flow_weighted_disruption_exposure"],
                    0.5,
                    "Cumulative exposure",
                )
            else:
                for metric in (
                    "flow_weighted_lead_time_days",
                    "flow_weighted_disruption_exposure",
                ):
                    if not math.isnan(summary[metric]):
                        raise AssertionError(
                            f"Zero-delivery {metric} must be undefined."
                        )

        print(
            f"PASS: warehouse capacity={capacity:.0f}, "
            f"delivery={expected_delivery:.0f}; both objectives checked."
        )

    print("\nAll six known-answer solves passed.")


if __name__ == "__main__":
    get_solver()
    print("PASS: imports succeeded and CBC is available.")
    run_known_answer_checks()