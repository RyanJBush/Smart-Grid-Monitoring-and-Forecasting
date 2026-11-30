"""A static operator view. All times and joins come from the saved replay."""
from html import escape
from itertools import groupby

from .evaluate import METHODS
from .fixture import CONTRACT, END, SPLIT, STEP, stamp


def time(t):
    return stamp(t)[5:16].replace("T", " ") if t is not None else "—"


def num(v, precision=1):
    return f"{v:,.{precision}f}" if v is not None else "—"


def table(headings, body):
    head = "".join(f"<th scope='col'>{escape(h)}</th>" for h in headings)
    items = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row)
                    + "</tr>" for row in body)
    return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{items}</tbody></table></div>"


def forecast_chart(predictions, actuals):
    # Map every scheduled target to the same x coordinate across all three series.
    targets = sorted({p["target"] for p in predictions})
    series = {"Actual": actuals}
    for name in METHODS:
        series[name] = {r["target"]: r["value"] for r in predictions if r["method"] == name}
    vals = [s[t] for s in series.values() for t in targets if s.get(t) is not None]
    if not vals:
        return "<p>No scorable load readings.</p>"
    floor = int(min(vals)//50)*50
    ceiling = max(floor+50, int(max(vals)//50+1)*50)
    def x(i):
        return 47 + 805*i/max(len(targets)-1,1)
    def y(v):
        return 145 - 125*(v-floor)/(ceiling-floor)
    drawing = []
    for v in range(floor, ceiling+1, 50):
        drawing.append(f"<path class='grid' d='M46 {y(v):.1f}h810'/><text x='3' y='{y(v)+4:.1f}'>{v}</text>")
    for i in range(0,len(targets),12):
        drawing.append(f"<text x='{x(i):.1f}' y='169'>{time(targets[i])}</text>")
    for (name,s), color, dash in zip(series.items(), ("#203846","#a84a18","#137876"), ("","6 4","2 4")):
        paths = []
        move = True
        for i,t in enumerate(targets):
            if s.get(t) is None:
                move = True
                continue
            paths.append(f"{'M' if move else 'L'}{x(i):.1f} {y(s[t]):.1f}")
            move = False
        drawing.append(f"<path fill='none' stroke='{color}' stroke-width='2.6' stroke-dasharray='{dash}' d='{' '.join(paths)}'/>")
    return ("<svg viewBox='0 0 875 180' role='img' aria-label='Hourly load in kilowatts, with actual, "
            "persistence and daily forecasts; exact values in decision ledger below.'>"+"".join(drawing)+"</svg>")


STYLE = """
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:#f5f5ef;color:#20332e;
font:16px/1.48 'Segoe UI',Arial,sans-serif}main,header>div,nav>div{max-width:1140px;margin:auto;padding:0 30px}
header{background:#18352e;color:#f6f7ea;border-top:6px solid #c9dd78;padding:32px 0 27px}
h1,h2,h3,p{margin:0}h1{font:500 clamp(32px,5vw,58px)/1.12 Georgia,serif;letter-spacing:-.035em;margin:12px 0}
h2{font:500 32px/1.2 Georgia,serif;margin-bottom:12px}h3{font-size:18px;margin:18px 0 7px}
.meta,dt{font:600 12px/1.6 Consolas,monospace;letter-spacing:.08em;text-transform:uppercase}
header .meta{color:#d4e99c}nav{background:#e7ecdb;border-bottom:1px solid #b9c6b5}
nav>div{display:flex;gap:28px;flex-wrap:wrap;padding-top:11px;padding-bottom:11px}
a{color:#17493b;text-underline-offset:4px}section{padding:26px 0;border-bottom:1px solid #bdc8ba}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:16px 0}
dl{margin:0;background:#fffef9;border:1px solid #ccd3c9;border-radius:6px;padding:14px 16px}
dd{margin:4px 0 0;font-size:24px;font-weight:600;font-variant-numeric:tabular-nums}.small,small{font-size:14px;color:#45594e}
.scroll{overflow-x:auto;margin:12px 0}table{width:100%;border-collapse:collapse;background:#fffef9;font-size:14px}
th{text-align:left;background:#e5ebdf;white-space:nowrap}th,td{padding:9px 12px;border-bottom:1px solid #d6dcd1}
td{font-variant-numeric:tabular-nums}details{padding:12px 0}summary{cursor:pointer;font-weight:600;color:#205542}
figure{background:#fffef9;border:1px solid #ccd3c9;border-radius:6px;margin:16px 0;padding:15px}
svg{width:100%;display:block}svg text{font:11px monospace;fill:#4c5d56}.grid{stroke:#dadecf}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:14px}.legend span:before{content:'';display:inline-block;
width:24px;margin-right:5px;vertical-align:middle;border-top:3px solid #203846}.legend span:nth-child(2):before{border-top:dashed #a84a18}
.legend span:nth-child(3):before{border-top:dotted #137876}article{margin:12px 0;padding:15px 17px;background:#fffef9;
border-left:4px solid #b48139}article strong{font-size:17px}footer{padding:20px 0 40px}.note{margin:9px 0}
@media(max-width:600px){main,header>div,nav>div{padding-left:16px;padding-right:16px}nav>div{gap:16px}
th,td{padding:7px}.cards{grid-template-columns:1fr 1fr}dd{font-size:20px}}
"""


def card(label,value):
    return f"<dl><dt>{escape(label)}</dt><dd>{escape(str(value))}</dd></dl>"


def report(summary, data, feeder="F19"):
    ticks, forecasts = data["ticks"], summary["forecasts"]
    latest = ticks[-1]
    counts = summary["telemetry"]
    labels, matched = data["labels"], summary["events"]["detected"]
    pieces = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{feeder} · Feeder replay</title>
<style>{STYLE}</style></head><body><header><div><p class="meta">Feeder {feeder} &nbsp; / &nbsp; Synthetic replay</p>
<h1>Smart grid monitoring</h1><p>Held-out operations from {time(SPLIT)} to {time(END)} (exclusive) · 2025 · UTC</p>
</div></header><nav aria-label="Report sections"><div><a href="#telemetry">Telemetry</a>
<a href="#forecasts">Load forecasts</a><a href="#episodes">Voltage episodes</a></div></nav><main>
<section id="telemetry"><h2>Telemetry at {time(latest['time'])} UTC</h2><div class="cards">"""]
    pieces += [card("Status",latest["quality"].title()),card("Reading age",f"{latest['age']} s"),
               card("Feeder load",num(latest["load"])+" kW"),card("Bus voltage",num(latest["voltage"])+" V")]
    pieces.append(f"</div><p>Last valid reading <b>{latest['source']}</b> · sampled {time(latest['event'])} · received {time(latest['arrival'])} UTC.</p>")
    qt = counts["ticks"]
    pieces.append(f"<p class='note'>{qt.get('fresh',0)} / {len(ticks)} ticks usable · {qt.get('stale',0)} stale · "
                  f"{qt.get('missing',0)} without history. {counts['missing_current_slot']} ticks lacked a current-slot sample. "
                  f"Usable includes carried samples up to {CONTRACT['fresh_seconds_inclusive']//60} minutes old.</p>")
    pieces.append("<h3>Periods without a current-slot reading</h3>")
    gaps = []
    for missing, group in groupby(ticks, key=lambda r:r["age"] != 0):
        group = list(group)
        if missing:
            after = group[-1]["time"] + STEP
            gaps.append((time(group[0]["time"]),time(group[-1]["time"]),len(group),
                         sum(r["quality"]=="stale" for r in group),time(after) if after<END else "pending"))
    pieces.append(table(("First tick","Last affected tick","Ticks","Stale","Current again"),gaps))
    pieces.append("<details><summary>Receipt quality and quarantine</summary><p>Held-out receipts · "+
                  " · ".join(f"{v} {k}" for k,v in counts["receipts"].items())+"</p>")
    pieces.append(table(("Line","Arrival UTC","Disposition","Canonical source","Reason","Received payload"),
                        [(r["line"],stamp(r["arrival"]),r["status"],r["accepted_id"] or "—",
                          r["reason"] or "—",r["raw"]) for r in data["receipts"] if r["status"]!="accepted"]))
    pieces.append("</details></section><section id='forecasts'><h2>60-minute load forecasts</h2>")
    pieces.append("<p>Each hourly issue predicts one target. Error uses only targets with both forecasts and a clean actual.</p>")
    pieces.append(table(("Method","Issued / scheduled","Scored / scheduled","Paired","MAE (kW)","RMSE (kW)","Exclusions"),
                        [(m,f"{s['issued']} / {s['scheduled']}",f"{s['scored']} / {s['scheduled']}",s["paired"],
                          num(s["mae_kw"],2),num(s["rmse_kw"],2),", ".join(f"{n} {r}" for r,n in s["exclusions"].items())+
                          f"; {s['excluded_by_pair']} additional outside pair") for m,s in forecasts.items()]))
    pred,actuals = data["predictions"],data["actuals"]
    pieces.append("<figure><figcaption class='legend'><span>Actual kW</span><span>Persistence</span><span>Daily seasonal</span></figcaption>"+
                  forecast_chart(pred,actuals)+"</figure>")
    witness = next((r for r in pred if r["method"]=="persistence" and r["value"] is not None and r["event"]<r["issue"]),None)
    if witness:
        r = witness
        pieces.append(f"<article><strong>Decision trace · {time(r['issue'])}</strong><p>Persistence issued "
                      f"{num(r['value'])} kW for {time(r['target'])}. Source {r['source']} was sampled "
                      f"{time(r['event'])} and received {time(r['arrival'])}. The clean target later measured "
                      f"{num(actuals.get(r['target']))} kW.</p></article>")
    pieces.append("<details><summary>Inspect every held-out forecast and source</summary>"+table(
        ("Issue UTC","Target UTC","Method","Forecast kW","Actual kW","Source","Sample UTC","Receipt UTC","Unavailable"),
        [(time(r["issue"]),time(r["target"]),r["method"],num(r["value"]),num(actuals.get(r["target"])),
          r["source"] or "—",time(r["event"]),time(r["arrival"]),r["reason"] or "—") for r in pred])+"</details></section>")
    pieces.append("<section id='episodes'><h2>Voltage alert episodes</h2>")
    total,mon = counts["heldout_seconds"]//60, counts["monitored_seconds"]//60
    pieces.append(f"<p>Strictly below {CONTRACT['low_v']} V or above {CONTRACT['high_v']} V on usable telemetry. "
                  f"Monitored {mon:,} / {total:,} minutes. Unknown voltage holds an open episode pending fresh evidence.</p>")
    pieces.append("<div class='cards'>"+card("Detected events",f"{len(matched)} / {len(labels)}")+
                  card("Missed events",len(summary["events"]["missed"]))+card("Unmatched alerts",len(summary["events"]["unmatched"]))+"</div>")
    for ep in data["episodes"]:
        result = next((f"{k} · delay {v['delay_seconds']//60} min" for k,v in matched.items() if v["episode"]==ep["episode"]),"Unmatched")
        pieces.append(f"<article><strong>{ep['direction'].title()} voltage · {time(ep['time'])}</strong><p>{ep['reason']} "
                      f"on {ep['source']} · sampled {time(ep['event'])}, received {time(ep['arrival'])}.</p>")
        if ep["ended"]:
            pieces.append(f"<p>Ended {time(ep['ended'])} · {ep['end_reason']} on {ep['end_source']}.</p>")
        else:
            pieces.append("<p>Open at replay end.</p>")
        pieces.append(f"<small>{result}</small></article>")
    pieces.append(table(("Label","Direction","Start UTC","End UTC (exclusive)","Outcome"),
                        [(r["label"],r["direction"],time(r["start"]),time(r["end"]),
                          "Detected" if r["label"] in matched else "Missed") for r in labels]))
    pieces.append("</section><footer class='small'>Portfolio project 19 · One synthetic feeder · Five-minute UTC clock · Offline, read-only simulation</footer></main></body></html>")
    return "\n".join(pieces)
