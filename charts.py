from __future__ import annotations

import pandas as pd
import plotly.express as px

from analytics import AnalysisResult


CHART_CONFIG = {"displayModeBar": False, "responsive": True}


def build_charts(result: AnalysisResult) -> dict[str, str]:
    line = px.line(
        result.monthly,
        x="Месяц",
        y="Выручка",
        markers=True,
        title="Доход по месяцам",
        labels={"Выручка": "Выручка, ₽"},
    )
    top = result.products.head(10).sort_values("Количество")
    bar = px.bar(
        top,
        x="Количество",
        y="Товар",
        orientation="h",
        title="ТОП-10 товаров",
        color="Количество",
        color_continuous_scale=["#dbeafe", "#2563eb"],
    )
    pie = px.pie(
        result.categories.head(10),
        names="Категория",
        values="Выручка",
        hole=0.48,
        title="Доля выручки по категориям",
    )
    for figure in (line, bar, pie):
        figure.update_layout(
            template="plotly_white",
            font_family="Inter, Arial, sans-serif",
            margin=dict(l=35, r=25, t=65, b=35),
            paper_bgcolor="rgba(0,0,0,0)",
        )
    return {
        "monthly": line.to_html(full_html=False, include_plotlyjs=False, config=CHART_CONFIG),
        "products": bar.to_html(full_html=False, include_plotlyjs=False, config=CHART_CONFIG),
        "categories": pie.to_html(full_html=False, include_plotlyjs=False, config=CHART_CONFIG),
    }

