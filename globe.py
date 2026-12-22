"""Interactive globe for the synthetic Asia–Europe scenario only."""
import base64
import json
from pathlib import Path
import zlib

import streamlit as st

ROOT = Path(__file__).resolve().parent
EVENTS = ["Netherlands depot capacity", "Normal operations", "China supplier offline",
          "Close route A09", "Demand surge"]

HTML = """
<div class="atlas">
  <section>
    <canvas tabindex="0" aria-label="Drag to rotate, scroll to zoom. Keyboard arrows rotate and plus or minus zoom."></canvas>
    <nav><button class="reset">World</button><button class="eu">Europe</button><button class="asia">Asia</button></nav>
    <aside><button class="plus" aria-label="Zoom in">+</button><button class="minus" aria-label="Zoom out">−</button><button class="spin">Spin</button></aside>
    <footer>Drag to rotate &nbsp; · &nbsp; Scroll or pinch to zoom</footer>
  </section>
  <article>
    <small>NETWORK INSPECTOR</small>
    <select aria-label="Facility or route"></select>
    <div class="number"></div><div class="unit"></div>
    <div class="links"></div>
    <button class="action"></button>
    <div class="legend"><span>● Active</span> <span>● Market</span> <span>● Alert / selected route</span> <span>● Offline</span> <span>● Unused</span></div><label><input type="checkbox" class="delta"> Highlight policy changes</label><div class="note">Violet links carry different volumes under the two plans.</div><div></div>
  </article>
</div>
"""
CSS = """
*{box-sizing:border-box}
.atlas{display:grid;grid-template-columns:minmax(0,1fr) 290px;background:#040e1d;color:#e7f3ff;border:1px solid #203750;border-radius:17px;overflow:hidden;font:14px system-ui}
section{position:relative;min-width:0;background:radial-gradient(ellipse,#0c2843,transparent 68%),radial-gradient(#1b354d .7px,transparent .9px) 0 0/21px 21px}
canvas{width:100%;height:clamp(420px,52vh,640px);display:block;touch-action:none;cursor:grab}
canvas:active{cursor:grabbing}
nav,aside,footer{position:absolute;display:flex;gap:5px;left:14px;top:14px}
aside{top:auto;left:auto;right:12px;bottom:14px;flex-direction:column}
footer{top:auto;bottom:13px;color:#aac4d7;font-size:11px;pointer-events:none}
label,.note{display:block;font-size:12px;margin-top:10px}.note{color:#bfabff}input{accent-color:#a786ff}button,select{font:inherit;color:inherit;border:1px solid #29415a;background:#0c2034ed;padding:8px 11px;border-radius:8px;cursor:pointer}
button:hover,button:focus-visible{color:#75ebff;border-color:#53dcfc}
nav button,aside button{font-size:12px}
.plus,.minus{font-size:19px}
article{border-left:1px solid #203750;background:#09182a;padding:22px;min-width:0}
small{color:#73deff;letter-spacing:2px;font:bold 11px monospace}
select{display:block;width:100%;margin:14px 0 20px}
.number{font-size:25px;font-weight:600;letter-spacing:-.6px}
.unit,.legend{font-size:12px;color:#9bb3c8}
.links{margin:17px 0;max-height:188px;overflow:auto}
.links button{width:100%;padding:9px 0;font-size:12px;text-align:left;border:0;border-top:1px solid #21344a;background:none;border-radius:0}
.links b{float:right}
.action{background:#6ce5fc;color:#021827;width:100%;font-weight:650}
.action:hover{background:#bcf6ff;color:#041020}
.legend{margin-top:18px;display:flex;flex-wrap:wrap;gap:8px 14px}
.legend span:nth-child(1){color:#50edff}.legend span:nth-child(2){color:#5ef5bf}.legend span:nth-child(3){color:#ffc46c}.legend span:nth-child(4){color:#ff8389}
@media(max-width:760px){.atlas{grid-template-columns:1fr}canvas{height:395px}article{padding:16px;border-left:0;border-top:1px solid #203750}footer{font-size:10px}}
"""

@st.cache_data
def geography():
    return json.loads(zlib.decompress(base64.b64decode((ROOT/'earth.b64').read_bytes())))

globe = st.components.v2.component("allocation_earth", html=HTML, css=CSS,
                                   js=(ROOT/'globe.js').read_text())

def change_scenario():
    event = st.session_state["earth_view"].scenario
    if event in EVENTS:
        st.session_state["disruption"] = event
        if event == EVENTS[0]:
            st.session_state["depot_pct"] = 40

def display(nodes, result, other, event):
    globe(key="earth_view", on_scenario_change=change_scenario,
          data={"earth": geography(), "event": event,
                "other": dict(zip(other["flows"].arc_id, other["flows"].flow_units)),
                "nodes": nodes.to_dict("records"),
                "flows": result["flows"].to_dict("records"),
                "markets": result["markets"].to_dict("records")})
