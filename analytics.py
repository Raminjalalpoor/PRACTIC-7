from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd


REQUIRED_COLUMNS = ["Дата", "Товар", "Количество", "Цена"]
COLUMN_ALIASES = {
    "date": "Дата",
    "product": "Товар",
    "quantity": "Количество",
    "qty": "Количество",
    "price": "Цена",
    "category": "Категория",
}


class DataValidationError(ValueError):
    """Raised when an uploaded sales file cannot be analysed."""


@dataclass
class AnalysisResult:
    metrics: dict
    monthly: pd.DataFrame
    products: pd.DataFrame
    categories: pd.DataFrame
    forecast: dict
    seasonality: dict


def load_sales_file(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            try:
                frame = pd.read_csv(path, sep=None, engine="python", encoding="utf-8-sig")
            except UnicodeDecodeError:
                frame = pd.read_csv(path, sep=None, engine="python", encoding="cp1251")
        elif suffix == ".xlsx":
            frame = pd.read_excel(path, engine="openpyxl")
        else:
            raise DataValidationError("Поддерживаются только файлы CSV и XLSX.")
    except DataValidationError:
        raise
    except Exception as exc:
        raise DataValidationError(f"Не удалось прочитать файл: {exc}") from exc

    frame.columns = [str(column).strip() for column in frame.columns]
    aliases = {name.lower(): replacement for name, replacement in COLUMN_ALIASES.items()}
    frame = frame.rename(columns={column: aliases.get(column.lower(), column) for column in frame.columns})

    missing = [column for column in REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        raise DataValidationError("Отсутствуют обязательные столбцы: " + ", ".join(missing))

    frame = frame.copy()
    frame["Дата"] = pd.to_datetime(frame["Дата"], errors="coerce", dayfirst=True)
    frame["Количество"] = _russian_number(frame["Количество"])
    frame["Цена"] = _russian_number(frame["Цена"])
    frame["Товар"] = frame["Товар"].astype("string").str.strip()

    invalid = frame[["Дата", "Товар", "Количество", "Цена"]].isna().any(axis=1)
    invalid |= (frame["Товар"] == "") | (frame["Количество"] < 0) | (frame["Цена"] < 0)
    if invalid.any():
        rows = ", ".join(str(index + 2) for index in frame.index[invalid][:8])
        raise DataValidationError(f"Некорректные данные в строках: {rows}.")
    if frame.empty:
        raise DataValidationError("Файл не содержит данных о продажах.")

    if "Категория" not in frame.columns:
        frame["Категория"] = frame["Товар"]
    else:
        frame["Категория"] = frame["Категория"].fillna("Без категории").astype(str).str.strip()
        frame.loc[frame["Категория"] == "", "Категория"] = "Без категории"

    frame["Выручка"] = frame["Количество"] * frame["Цена"]
    return frame.sort_values("Дата").reset_index(drop=True)


def _russian_number(series: pd.Series) -> pd.Series:
    """Convert both 1 234,50 and 1,234.50 style values to numbers."""
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    values = series.astype("string").str.replace("\u00a0", "", regex=False).str.replace(" ", "", regex=False)
    values = values.str.replace("₽", "", regex=False).str.replace("руб.", "", regex=False)
    has_comma = values.str.contains(",", regex=False, na=False)
    has_dot = values.str.contains(".", regex=False, na=False)
    both = has_comma & has_dot
    # For mixed separators, the rightmost one is assumed to be decimal.
    comma_decimal = both & (values.str.rfind(",") > values.str.rfind("."))
    values.loc[comma_decimal] = values.loc[comma_decimal].str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    dot_decimal = both & ~comma_decimal
    values.loc[dot_decimal] = values.loc[dot_decimal].str.replace(",", "", regex=False)
    only_comma = has_comma & ~has_dot
    values.loc[only_comma] = values.loc[only_comma].str.replace(",", ".", regex=False)
    return pd.to_numeric(values, errors="coerce")


def filter_sales(
    frame: pd.DataFrame,
    date_from: str | None = None,
    date_to: str | None = None,
    product: str | None = None,
) -> pd.DataFrame:
    filtered = frame.copy()
    if date_from:
        filtered = filtered[filtered["Дата"] >= pd.Timestamp(date_from)]
    if date_to:
        filtered = filtered[filtered["Дата"] <= pd.Timestamp(date_to)]
    if product:
        filtered = filtered[filtered["Товар"] == product]
    return filtered.reset_index(drop=True)


def analyse_sales(frame: pd.DataFrame) -> AnalysisResult:
    if frame.empty:
        return AnalysisResult(
            metrics={"revenue": 0, "sales_count": 0, "unique_products": 0, "average_check": 0,
                     "popular_product": "—", "top_revenue_product": "—"},
            monthly=pd.DataFrame(columns=["Месяц", "Выручка"]),
            products=pd.DataFrame(columns=["Товар", "Количество", "Выручка"]),
            categories=pd.DataFrame(columns=["Категория", "Выручка"]),
            forecast={"value": 0, "month": "—", "available": False},
            seasonality={"peak_month": "—", "recommendation": "Недостаточно данных для рекомендации."},
        )

    products = (
        frame.groupby("Товар", as_index=False)
        .agg(Количество=("Количество", "sum"), Выручка=("Выручка", "sum"))
        .sort_values("Количество", ascending=False)
    )
    categories = (
        frame.groupby("Категория", as_index=False)["Выручка"].sum()
        .sort_values("Выручка", ascending=False)
    )
    monthly = (
        frame.assign(Месяц=frame["Дата"].dt.to_period("M").dt.to_timestamp())
        .groupby("Месяц", as_index=False)["Выручка"].sum()
        .sort_values("Месяц")
    )
    total_revenue = float(frame["Выручка"].sum())
    metrics = {
        "revenue": total_revenue,
        "sales_count": float(frame["Количество"].sum()),
        "unique_products": int(frame["Товар"].nunique()),
        "average_check": total_revenue / len(frame),
        "popular_product": str(products.iloc[0]["Товар"]),
        "top_revenue_product": str(products.sort_values("Выручка", ascending=False).iloc[0]["Товар"]),
    }
    return AnalysisResult(metrics, monthly, products, categories, _forecast(monthly), _seasonality(frame))


def _forecast(monthly: pd.DataFrame) -> dict:
    if len(monthly) < 2:
        return {"value": 0, "month": "—", "available": False}
    x = np.arange(len(monthly), dtype=float)
    slope, intercept = np.polyfit(x, monthly["Выручка"].to_numpy(dtype=float), 1)
    next_month = monthly.iloc[-1]["Месяц"] + pd.offsets.MonthBegin(1)
    return {
        "value": max(0, float(slope * len(monthly) + intercept)),
        "month": next_month.strftime("%m.%Y"),
        "available": True,
    }


def _seasonality(frame: pd.DataFrame) -> dict:
    by_calendar_month = frame.assign(month=frame["Дата"].dt.month).groupby("month")["Выручка"].mean()
    peak_number = int(by_calendar_month.idxmax())
    month_names = ["январе", "феврале", "марте", "апреле", "мае", "июне",
                   "июле", "августе", "сентябре", "октябре", "ноябре", "декабре"]
    peak_product = str(
        frame[frame["Дата"].dt.month == peak_number]
        .groupby("Товар")["Количество"].sum().idxmax()
    )
    return {
        "peak_month": month_names[peak_number - 1].capitalize(),
        "recommendation": f"Рекомендуется увеличить запас товара «{peak_product}» перед пиком спроса в {month_names[peak_number - 1]}.",
    }
