"""
dashboard_charts.py
-------------------
Interactive Plotly charts for the Streamlit dashboard (app.py).
The static PNGs used by run_pipeline.py still come from charts.py.

Colour rule, used on every chart: red means an exception. Everything that
passed, or is only context, is teal or grey.
"""

from html import escape

import numpy as np
import pandas as pd
import plotly.graph_objects as go

INK = "#12261f"
MUTED = "#55675f"
GRID = "#e3eae6"
AXIS = "#b9c6c0"
TEAL = "#008a7c"
RED = "#df4530"
QUIET = "#b4c3bc"
WHITE = "#ffffff"

# Hero panel (dark surface)
HERO_DOT = "#4f8a7b"
HERO_RED = "#ff7d66"

CONFIG = {"displayModeBar": False, "scrollZoom": False}


def _base(fig, height, left=8, right=16, top=12, bottom=8, legend=False):
    fig.update_layout(
        height=height,
        margin=dict(l=left, r=right, t=top, b=bottom),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Archivo, sans-serif", size=13, color=MUTED),
        hoverlabel=dict(bgcolor=INK, bordercolor=INK,
                        font=dict(family="Archivo, sans-serif", size=13, color=WHITE)),
        showlegend=legend,
        legend=dict(orientation="h", x=0, y=1.02, xanchor="left", yanchor="bottom",
                    font=dict(size=13, color=INK), itemclick=False, itemdoubleclick=False),
        dragmode=False,
        bargap=0.35,
    )
    fig.update_xaxes(gridcolor=GRID, linecolor=AXIS, zeroline=False, automargin=True,
                     fixedrange=True, title_font=dict(size=13, color=MUTED))
    fig.update_yaxes(gridcolor=GRID, linecolor=AXIS, zeroline=False, automargin=True,
                     ticks="outside", ticklen=7, tickcolor="rgba(0,0,0,0)",
                     fixedrange=True, title_font=dict(size=13, color=MUTED))
    return fig


def population_field(users, conflict_ids, orphaned_ids, rows=11, max_dots=800):
    """One dot per person, as inline SVG so it scales down cleanly on phones.

    Active users on the left, leavers on the right. Returns (svg, sampled)."""
    active = users[users["status"] == "Active"]
    left = users[users["status"] == "Terminated"]
    total = len(active) + len(left)
    sampled = total > max_dots
    if sampled:
        active = active.sample(frac=max_dots / total, random_state=1).sort_index()
        left = left.sample(frac=max_dots / total, random_state=1).sort_index()

    step, top = 16, 34
    cols_active = -(-len(active) // rows)
    x_left = cols_active * step + 24
    width = x_left + max(-(-len(left) // rows) * step, 62)
    height = top + rows * step

    dots = []
    for df, x0, hits, bad, ok in [
        (active, 0, conflict_ids, "holds two conflicting roles", "active, no conflict"),
        (left, x_left, orphaned_ids, "left, access still open", "left, access closed"),
    ]:
        for i, (uid, dept) in enumerate(zip(df["user_id"], df["department"])):
            hit = uid in hits
            x, y = x0 + (i // rows) * step + 8, top + (i % rows) * step + 8
            tip = escape(f"{uid}, {dept}: {bad if hit else ok}")
            dots.append(f'<circle cx="{x}" cy="{y}" r="{6.3 if hit else 4.4}" '
                        f'fill="{HERO_RED if hit else HERO_DOT}"><title>{tip}</title></circle>')
    svg = (f'<svg class="field" viewBox="0 0 {width} {height}" role="img" '
           f'aria-label="{len(active)} active users and {len(left)} leavers, exceptions in red">'
           f'<text x="3" y="18">Active users</text><text x="{x_left + 3}" y="18">Leavers</text>'
           + "".join(dots) + "</svg>")
    return svg, sampled


def quality_issues(df):
    """df: issue, fixed, open. Stacked bar of what cleaning did and did not fix."""
    df = df.iloc[::-1]
    fig = go.Figure()
    for col, name, colour in [("fixed", "Fixed by cleaning", TEAL),
                              ("open", "Still needs an owner", RED)]:
        fig.add_bar(y=df["issue"], x=df[col], name=name, orientation="h", width=0.46,
                    marker=dict(color=colour, cornerradius=3),
                    text=[str(v) if v else "" for v in df[col]], textposition="outside",
                    textfont=dict(color=INK, size=15), cliponaxis=False,
                    hovertemplate="<b>%{y}</b><br>" + name + ": %{x}<extra></extra>")
    _base(fig, 300, legend=True, right=30, top=36)
    fig.update_layout(barmode="stack", legend_traceorder="normal")
    fig.update_xaxes(title_text="Records", rangemode="tozero", nticks=6)
    fig.update_yaxes(showgrid=False, tickfont=dict(size=14, color=INK))
    return fig


def role_conflict_matrix(sod, matrix):
    """Users holding each conflicting role pair. Blank cells are allowed pairs."""
    order = lambda s: sorted(s.unique())
    pairs = matrix.copy()
    approvers = order(pairs["role_b"])
    others = order(pairs["role_a"])
    key = lambda a, b: frozenset((a, b))
    counts = sod.groupby(["role_a", "role_b"])["user_id"].nunique()
    lookup = {}
    for (a, b), n in counts.items():
        lookup[key(a, b)] = lookup.get(key(a, b), 0) + int(n)
    defined = {key(a, b) for a, b in zip(pairs["role_a"], pairs["role_b"])}

    z, text, hover = [], [], []
    for o in others:
        zr, tr, hr = [], [], []
        for a in approvers:
            if key(o, a) in defined:
                n = lookup.get(key(o, a), 0)
                zr.append(n)
                tr.append(str(n))
                hr.append(f"<b>{o} + {a}</b><br>{n} active user{'s' if n != 1 else ''} hold both")
            else:
                zr.append(None)
                tr.append("")
                hr.append("")
        z.append(zr); text.append(tr); hover.append(hr)
    top = max([v for r in z for v in r if v is not None] + [1])
    fig = go.Figure(go.Heatmap(
        z=z, x=approvers, y=others, text=text, customdata=hover, zmin=0, zmax=top,
        texttemplate="%{text}", textfont=dict(size=19),
        hovertemplate="%{customdata}<extra></extra>", hoverongaps=False,
        colorscale=[[0, "#fbeae6"], [0.5, "#ee9383"], [1, "#c93622"]],
        showscale=False, xgap=4, ygap=4))
    _base(fig, 330, top=8)
    fig.update_xaxes(side="top", showgrid=False, showline=False, ticks="",
                     tickfont=dict(size=13, color=INK))
    fig.update_yaxes(autorange="reversed", showgrid=False, showline=False,
                     tickfont=dict(size=13, color=INK))
    return fig


def conflicts_by_department(df):
    """df: department, flagged, active."""
    df = df.sort_values(["flagged", "department"], ascending=[True, False])
    fig = go.Figure(go.Bar(
        y=df["department"], x=df["flagged"], orientation="h", width=0.5,
        marker=dict(color=RED, cornerradius=3), text=df["flagged"], textposition="outside",
        textfont=dict(color=INK, size=14), cliponaxis=False,
        customdata=np.stack([df["active"], 100 * df["flagged"] / df["active"].clip(lower=1)], axis=-1),
        hovertemplate="<b>%{y}</b><br>%{x} of %{customdata[0]:.0f} active users"
                      " (%{customdata[1]:.1f}%)<extra></extra>"))
    _base(fig, 330, right=28)
    n = len(df)
    fig.update_xaxes(showgrid=False, showticklabels=False, showline=False, rangemode="tozero")
    # keep bars the same thickness when a filter leaves only a few departments
    fig.update_yaxes(showgrid=False, tickfont=dict(size=13, color=INK), range=[min(-0.5, n - 8.5), n - 0.5])
    return fig


def days_open(df):
    """df: name, role_name, department, termination_date, days."""
    df = df.sort_values("days")
    labels = df["name"] + "  (" + df["user_id"] + ")"
    x, y = [], []
    for lab, d in zip(labels, df["days"]):
        x += [0, d, None]
        y += [lab, lab, None]
    fig = go.Figure()
    fig.add_scatter(x=x, y=y, mode="lines", line=dict(color="#f0b3a8", width=2), hoverinfo="skip")
    fig.add_scatter(
        x=df["days"], y=labels, mode="markers",
        marker=dict(color=RED, size=11, line=dict(color=WHITE, width=2)),
        customdata=df[["role_name", "department", "termination_date"]].assign(
            termination_date=df["termination_date"].dt.strftime("%b %-d, %Y")),
        hovertemplate="<b>%{y}</b><br>%{customdata[0]}, %{customdata[1]}<br>"
                      "Left %{customdata[2]}<br>Open for %{x:,} days<extra></extra>")
    _base(fig, max(220, 60 + 22 * len(df)))
    fig.update_xaxes(title_text="Days since termination", rangemode="tozero", tickformat=",")
    fig.update_yaxes(showgrid=False, tickfont=dict(size=12, color=INK))
    return fig


def threshold_cliff(txns, threshold=5000, near=4500):
    """$100 bins around the approval limit."""
    lo, hi, step = 3000, 7000, 100
    edges = np.arange(lo, hi + step, step)
    counts, _ = np.histogram(txns.loc[txns["amount"].between(lo, hi - 0.01), "amount"], bins=edges)
    starts = edges[:-1]
    colours = [RED if near <= s < threshold else QUIET for s in starts]
    fig = go.Figure(go.Bar(
        x=starts + step / 2, y=counts, width=step * 0.84,
        marker=dict(color=colours, cornerradius=2),
        customdata=np.stack([starts, starts + step - 0.01], axis=-1),
        hovertemplate="$%{customdata[0]:,.0f} to $%{customdata[1]:,.2f}<br>"
                      "<b>%{y}</b> transactions<extra></extra>"))
    _base(fig, 330, top=30)
    fig.add_vline(x=threshold, line=dict(color=INK, width=1.5))
    fig.add_annotation(x=threshold, y=1, yref="paper", text="$5,000 approval limit", showarrow=False,
                       xanchor="left", yanchor="top", xshift=8, font=dict(size=13, color=INK))
    fig.update_xaxes(tickprefix="$", tickformat=",", showgrid=False, title_text="Transaction amount")
    fig.update_yaxes(title_text="Transactions", nticks=5)
    return fig


def benford(df):
    fig = go.Figure()
    fig.add_bar(x=df["digit"], y=df["observed_pct"], name="Observed", width=0.6,
                marker=dict(color=TEAL, cornerradius=3),
                customdata=df["expected_pct"],
                hovertemplate="Leading digit <b>%{x}</b><br>Observed %{y:.1f}%<br>"
                              "Expected %{customdata:.1f}%<extra></extra>")
    fig.add_scatter(x=df["digit"], y=df["expected_pct"], name="Benford's Law", mode="lines+markers",
                    line=dict(color=INK, width=2),
                    marker=dict(size=8, color=INK, line=dict(color=WHITE, width=2)), hoverinfo="skip")
    _base(fig, 330, legend=True, top=36)
    fig.update_xaxes(dtick=1, showgrid=False, title_text="Leading digit of the amount")
    fig.update_yaxes(ticksuffix="%", nticks=5)
    return fig


def transaction_map(txns, flagged, threshold=5000):
    """Every transaction by date and amount, log scale, flagged ones in red."""
    normal = txns[~txns["transaction_id"].isin(flagged["transaction_id"])]
    fig = go.Figure()
    fig.add_scattergl(x=normal["txn_date"], y=normal["amount"], mode="markers", name="Not flagged",
                      marker=dict(color=QUIET, size=5, opacity=0.55), customdata=normal["transaction_id"],
                      hovertemplate="%{customdata}<br>$%{y:,.2f}<br>%{x|%b %-d, %Y}<extra></extra>")

    def reasons(r):
        out = []
        if r["is_weekend"]:
            out.append("weekend posting")
        if not r["has_approver"]:
            out.append("no approver")
        if r["is_round_amount"]:
            out.append("round amount")
        return ", ".join(out) or "unusual amount"

    why = flagged.apply(reasons, axis=1) if len(flagged) else pd.Series(dtype=str)
    fig.add_scattergl(x=flagged["txn_date"], y=flagged["amount"], mode="markers", name="Flagged by the model",
                      marker=dict(color=RED, size=10, line=dict(color=WHITE, width=1.5)),
                      customdata=np.stack([flagged["transaction_id"], why], axis=-1) if len(flagged) else None,
                      hovertemplate="<b>%{customdata[0]}</b>, $%{y:,.2f}<br>%{x|%a %b %-d, %Y}<br>"
                                    "%{customdata[1]}<extra></extra>")
    _base(fig, 430, legend=True, top=36)
    fig.update_xaxes(showgrid=False, tickformat="%b %Y", nticks=8)
    fig.update_yaxes(type="log", tickvals=[10, 100, 1000, 5000, 10000, 100000],
                     ticktext=["$10", "$100", "$1k", "$5k", "$10k", "$100k"])
    return fig


def model_check(caught, missed, false_alarms):
    """Two bars sharing the same 'caught' segment: recall on top, precision below."""
    rows = [f"{caught + missed} planted anomalies", f"{caught + false_alarms} model flags"]
    fig = go.Figure()
    for name, vals, colour, ink in [("Caught", [caught, caught], TEAL, WHITE),
                                    ("Missed", [missed, 0], RED, WHITE),
                                    ("False alarm", [0, false_alarms], QUIET, INK)]:
        fig.add_bar(y=rows, x=vals, name=name, orientation="h", width=0.5,
                    marker=dict(color=colour, cornerradius=3, line=dict(color=WHITE, width=2)),
                    text=[f"{v} {name.lower()}{'s' if name == 'False alarm' and v != 1 else ''}" if v else ""
                          for v in vals],
                    textposition="inside", insidetextanchor="start", textangle=0,
                    textfont=dict(color=ink, size=14),
                    hovertemplate="%{y}<br>" + name + ": %{x}<extra></extra>")
    _base(fig, 190)
    fig.update_layout(barmode="stack")
    fig.update_xaxes(visible=False)
    fig.update_yaxes(autorange="reversed", showgrid=False, tickfont=dict(size=14, color=INK))
    return fig
