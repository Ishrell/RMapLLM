"""Live view of a results file in the browser: run progress and accuracy by split.

    python -m relmap.dashboard results/gemma-4-E4B-q4.jsonl --port 8765

Open http://127.0.0.1:8765 . The page refreshes itself every 15 seconds; nothing is written.
"""
import argparse
import json
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .evaluate import by_condition, load

SHOW = ["direct", "cot", "extract_llm", "extract_code", "hybrid", "hybrid_reread", "hybrid_lists",
        "gold_llm", "gold_cot"]
LABEL = {"direct": "Direct answer", "cot": "Step-by-step", "extract_llm": "List, then answer",
         "extract_code": "List, code matches", "hybrid": "Hybrid", "hybrid_reread": "Hybrid + re-read", "hybrid_lists": "Hybrid, reasoning on own lists",
         "gold_llm": "True relations, direct", "gold_cot": "True relations, step-by-step"}
SPLITS = ["dev", "test_familiar", "test_heldout_shape", "test_heldout_domain"]
RUN = ["direct", "gold", "extract", "cot"]


def snapshot(path, data):
    qs = load(data)
    n_split = defaultdict(int)
    for q in qs:
        n_split[q["split"]] += 1
    rows = load(path)
    done = defaultdict(set)
    for r in rows:
        done[(r["split"], r["raw_condition"])].add(r["id"])
    test_total = sum(n_split[s] for s in SPLITS[1:])
    main_done = sum(len(done[(s, c)]) for s in SPLITS[1:] for c in RUN)
    by = by_condition(rows)
    abst = [i for i, r in by.get("extract_code", {}).items() if r["pred"] is None and r["split"] != "dev"]
    rr_done = sum(i in by.get("reread_code", {}) for i in abst)
    abst_all = [i for i, r in by.get("extract_code", {}).items() if r["pred"] is None]
    lc_done = sum(i in by.get("lists_cot", {}) for i in abst_all)
    acc = {}
    for c in SHOW:
        for s in SPLITS + ["test (all)"]:
            rs = [r for r in by.get(c, {}).values()
                  if (r["split"] == s or (s == "test (all)" and r["split"] != "dev"))]
            if c == "hybrid_reread" and s != "dev":
                rs = [r for r in rs if r["answered_by"] == "code" or r["reread_sent"]]
            if c == "hybrid_lists":
                rs = [r for r in rs if r["answered_by"] == "code" or r["lists_sent"]]
            if rs:
                acc.setdefault(c, {})[s] = {"acc": sum(r["correct"] for r in rs) / len(rs), "n": len(rs)}
    per_split = {s: {c: len(done[(s, c)]) for c in RUN} for s in SPLITS[1:]}
    return {"main": [main_done, test_total * len(RUN)], "reread": [rr_done, len(abst)],
            "lists": [lc_done, len(abst_all)],
            "per_split": per_split, "n_split": dict(n_split), "acc": acc, "labels": LABEL,
            "order": SHOW, "splits": SPLITS + ["test (all)"]}


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>RMapLLM run</title><style>
:root{--bg:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--grid:#e4e3df;--dev:#eb6834;--test:#2a78d6;--track:#ecebe7}
@media (prefers-color-scheme:dark){:root{--bg:#1a1a19;--ink:#f0efec;--ink2:#c3c2b7;--grid:#3a3936;--dev:#d95926;--test:#3987e5;--track:#2b2a28}}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,sans-serif}
main{max-width:980px;margin:0 auto;padding:20px 16px 40px}h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 10px}
.muted{color:var(--ink2)}.bar{height:12px;background:var(--track);border-radius:6px;overflow:hidden}.bar>i{display:block;height:100%;background:var(--test)}
.prog{display:grid;grid-template-columns:minmax(140px,300px) 1fr 110px;gap:8px 12px;align-items:center}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{padding:5px 8px;border-bottom:1px solid var(--grid);text-align:right}td:first-child,th:first-child{text-align:left}
.legend span{display:inline-flex;align-items:center;gap:6px;margin-right:16px}.sw{width:12px;height:12px;border-radius:3px;display:inline-block}
svg text{fill:var(--ink);font-size:12px}svg .m{fill:var(--ink2)}
</style></head><body><main>
<h1>RMapLLM: Gemma 4 E4B run</h1><div class="muted" id="upd">loading…</div>
<h2>Progress on the test splits</h2><div class="prog" id="prog"></div>
<h2>Accuracy: dev vs test</h2><div class="legend"><span><i class="sw" style="background:var(--dev)"></i>dev (122)</span><span><i class="sw" style="background:var(--test)"></i>test so far</span><span class="muted">dashed line: chance 25%</span></div>
<svg id="chart" width="100%" role="img" aria-label="Accuracy by method, dev and test"></svg>
<h2>Accuracy by split</h2><div style="overflow-x:auto"><table id="tbl"></table></div>
<p class="muted">Test numbers grow as the run goes on; they are final only when progress reaches 100%. Hybrid + re-read on test counts only questions whose re-read step has finished.</p>
</main><script>
const pct=x=>(100*x).toFixed(1)+'%';
async function tick(){
 let d; try{d=await (await fetch('data')).json()}catch(e){document.getElementById('upd').textContent='cannot read data: '+e;return}
 document.getElementById('upd').textContent='updated '+new Date().toLocaleTimeString()+' · refreshes every 15 s';
 const P=document.getElementById('prog'); P.innerHTML='';
 const add=(name,a,b)=>{const f=b?a/b:0;P.insertAdjacentHTML('beforeend',`<div>${name}</div><div class="bar"><i style="width:${100*f}%"></i></div><div class="muted">${a} / ${b||'–'} (${(100*f).toFixed(0)}%)</div>`)};
 add('Main prompts (all test)',...d.main);
 for(const [s,c] of Object.entries(d.per_split)){const a=Object.values(c).reduce((x,y)=>x+y,0);add('&nbsp;&nbsp;'+s,a,4*d.n_split[s])}
 add('Re-read (test abstentions)',...d.reread);
 add('Reasoning on own lists (dev + test abstentions)',...d.lists);
 const rows=d.order.filter(c=>d.acc[c]); const H=30, W=760, L=200;
 const svg=document.getElementById('chart'); svg.setAttribute('viewBox',`0 0 ${W} ${rows.length*H+30}`);
 let g=''; for(let t=0;t<=100;t+=25){const x=L+(W-L-60)*t/100;g+=`<line x1="${x}" x2="${x}" y1="0" y2="${rows.length*H}" stroke="var(--grid)"/><text class="m" x="${x}" y="${rows.length*H+18}" text-anchor="middle">${t}%</text>`}
 const cx=L+(W-L-60)*0.25; g+=`<line x1="${cx}" x2="${cx}" y1="0" y2="${rows.length*H}" stroke="var(--ink2)" stroke-dasharray="4 3"/>`;
 rows.forEach((c,i)=>{const y=i*H; g+=`<text x="${L-8}" y="${y+H/2+4}" text-anchor="end">${d.labels[c]}</text>`;
  [['dev','var(--dev)',4],['test (all)','var(--test)',15]].forEach(([s,col,off])=>{const v=d.acc[c][s]; if(!v)return; const w=(W-L-60)*v.acc;
   g+=`<rect x="${L}" y="${y+off}" width="${Math.max(w,1)}" height="10" rx="2" fill="${col}"><title>${d.labels[c]} · ${s}: ${pct(v.acc)} of ${v.n}</title></rect><text class="m" x="${L+w+5}" y="${y+off+9}">${pct(v.acc)}</text>`})});
 svg.innerHTML=g;
 let t='<tr><th>Method</th>'+d.splits.map(s=>`<th>${s}</th>`).join('')+'</tr>';
 rows.forEach(c=>{t+=`<tr><td>${d.labels[c]}</td>`+d.splits.map(s=>{const v=d.acc[c][s];return `<td>${v?pct(v.acc)+' <span class="muted">('+v.n+')</span>':'–'}</td>`}).join('')+'</tr>'});
 document.getElementById('tbl').innerHTML=t;
}
tick(); setInterval(tick,15000);
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--data", default="data/questions.jsonl")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/data"):
                body, kind = json.dumps(snapshot(args.path, args.data)).encode(), "application/json"
            else:
                body, kind = PAGE.encode(), "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    print(f"dashboard on http://127.0.0.1:{args.port}")
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()


if __name__ == "__main__":
    main()
