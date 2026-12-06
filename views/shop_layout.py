"""Shop layout: the plan of the fabrication shop, zoom and pan. The machines and the material locations are added on top of it later.
The drawing (assets/shop_layout.svg) is the vector plan MMF-SSL, rev. A (2025-07-31), scale 1/16" = 1'-0", on a 36" x 24" sheet."""
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

st.title("Shop layout")
st.caption("Drag to move, scroll or pinch to zoom, double-click to fit the screen. "
           "This is the old plan (rev. A, 2025-07-31): the machine sizes and places on it are not up to date yet.")


@st.cache_data
def _svg() -> str:
    return (Path(__file__).parent.parent / "assets" / "shop_layout.svg").read_text()


VIEWER = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden;background:#fff;font-family:system-ui,sans-serif}
#v{position:absolute;inset:0;touch-action:none;cursor:grab;user-select:none}#v:active{cursor:grabbing}
#v svg{position:absolute;left:0;top:0;transform-origin:0 0;width:2592px;height:1728px;pointer-events:none}
#bar{position:absolute;right:10px;top:10px;display:flex;gap:6px}
#bar button{width:40px;height:40px;border:1px solid #c5ccd6;border-radius:8px;background:#fffd;font-size:20px;cursor:pointer;color:#1d2733}
</style></head><body><div id="v">__SVG__</div>
<div id="bar"><button id="zi" title="Zoom in">+</button><button id="zo" title="Zoom out">&minus;</button><button id="fit" title="Fit to screen">&#9974;</button></div>
<script>
const v=document.getElementById('v'),s=v.querySelector('svg'),W=2592,H=1728;
s.removeAttribute('width');s.removeAttribute('height');
let k=1,x=0,y=0,minK=.1;
function put(){s.style.transform=`translate(${x}px,${y}px) scale(${k})`}
function fit(){const w=v.clientWidth,h=v.clientHeight;k=minK=Math.min(w/W,h/H);x=(w-W*k)/2;y=(h-H*k)/2;put()}
function zoom(f,cx,cy){const n=Math.min(Math.max(k*f,minK*.9),minK*40);f=n/k;x=cx-(cx-x)*f;y=cy-(cy-y)*f;k=n;put()}
v.addEventListener('wheel',e=>{e.preventDefault();const r=v.getBoundingClientRect();zoom(Math.exp(-e.deltaY*.0015),e.clientX-r.left,e.clientY-r.top)},{passive:false});
const P=new Map();let d0=0;
v.addEventListener('pointerdown',e=>{v.setPointerCapture(e.pointerId);P.set(e.pointerId,[e.clientX,e.clientY]);d0=0});
v.addEventListener('pointermove',e=>{if(!P.has(e.pointerId))return;const o=P.get(e.pointerId),n=[e.clientX,e.clientY];
 if(P.size==1){x+=n[0]-o[0];y+=n[1]-o[1];put()}
 else if(P.size==2){P.set(e.pointerId,n);const [a,b]=[...P.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]),r=v.getBoundingClientRect();
  if(d0)zoom(d/d0,(a[0]+b[0])/2-r.left,(a[1]+b[1])/2-r.top);d0=d;return}
 P.set(e.pointerId,n)});
['pointerup','pointercancel'].forEach(t=>v.addEventListener(t,e=>{P.delete(e.pointerId);d0=0}));
v.addEventListener('dblclick',fit);
const c=()=>[v.clientWidth/2,v.clientHeight/2];
document.getElementById('zi').onclick=()=>zoom(1.5,...c());document.getElementById('zo').onclick=()=>zoom(1/1.5,...c());document.getElementById('fit').onclick=fit;
addEventListener('resize',fit);fit();
</script></body></html>"""

# the frame is as tall as the window allows (the sheet fits the screen height; the phone tab bar and the title take the rest)
st.html("<style>iframe[data-testid='stIFrame']{height:calc(100dvh - 14rem)!important;min-height:360px}</style>")
components.html(VIEWER.replace("__SVG__", _svg()), height=640)
