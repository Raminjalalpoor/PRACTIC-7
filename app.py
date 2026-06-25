from __future__ import annotations

import io
import os
from pathlib import Path
from uuid import uuid4

import pandas as pd
from flask import Flask, flash, redirect, render_template, request, send_file, url_for
from werkzeug.utils import secure_filename

from analytics import DataValidationError, analyse_sales, filter_sales, load_sales_file
from charts import build_charts


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
ALLOWED_EXTENSIONS = {"csv", "xlsx"}

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-change-me"),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
    UPLOAD_FOLDER=str(UPLOAD_DIR),
)
UPLOAD_DIR.mkdir(exist_ok=True)


def _stored_file(dataset_id: str) -> Path | None:
    if not dataset_id or any(character not in "0123456789abcdef" for character in dataset_id):
        return None
    matches = list(UPLOAD_DIR.glob(f"{dataset_id}.*"))
    return matches[0] if matches else None


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/upload")
def upload():
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        flash("Выберите файл для анализа.", "danger")
        return redirect(url_for("index"))

    filename = secure_filename(uploaded.filename)
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in ALLOWED_EXTENSIONS:
        flash("Допустимы только файлы CSV и XLSX.", "danger")
        return redirect(url_for("index"))

    dataset_id = uuid4().hex
    path = UPLOAD_DIR / f"{dataset_id}.{extension}"
    uploaded.save(path)
    try:
        load_sales_file(path)
    except DataValidationError as exc:
        path.unlink(missing_ok=True)
        flash(str(exc), "danger")
        return redirect(url_for("index"))
    return redirect(url_for("dashboard", dataset_id=dataset_id))


@app.get("/dashboard/<dataset_id>")
def dashboard(dataset_id: str):
    path = _stored_file(dataset_id)
    if path is None:
        flash("Набор данных не найден. Загрузите файл снова.", "warning")
        return redirect(url_for("index"))

    try:
        source = load_sales_file(path)
        selected_product = request.args.get("product", "")
        date_from = request.args.get("date_from", "")
        date_to = request.args.get("date_to", "")
        frame = filter_sales(source, date_from, date_to, selected_product)
    except (DataValidationError, ValueError) as exc:
        flash(str(exc), "danger")
        return redirect(url_for("index"))

    result = analyse_sales(frame)
    table = frame.copy()
    table["Дата"] = table["Дата"].dt.strftime("%d.%m.%Y")
    products_table = result.products.copy()
    return render_template(
        "dashboard.html",
        dataset_id=dataset_id,
        result=result,
        charts=build_charts(result),
        sales=table.head(100).to_dict("records"),
        products_table=products_table.head(10).to_dict("records"),
        all_products=sorted(source["Товар"].unique()),
        selected_product=selected_product,
        date_from=date_from,
        date_to=date_to,
        min_date=source["Дата"].min().strftime("%Y-%m-%d"),
        max_date=source["Дата"].max().strftime("%Y-%m-%d"),
        row_count=len(frame),
    )


@app.get("/export/<dataset_id>")
def export_report(dataset_id: str):
    path = _stored_file(dataset_id)
    if path is None:
        flash("Набор данных не найден.", "warning")
        return redirect(url_for("index"))

    source = load_sales_file(path)
    frame = filter_sales(
        source,
        request.args.get("date_from"),
        request.args.get("date_to"),
        request.args.get("product"),
    )
    result = analyse_sales(frame)
    metrics = pd.DataFrame([
        ["Общая выручка", result.metrics["revenue"]],
        ["Количество продаж", result.metrics["sales_count"]],
        ["Уникальных товаров", result.metrics["unique_products"]],
        ["Средний чек", result.metrics["average_check"]],
        ["Популярный товар", result.metrics["popular_product"]],
        ["Товар с максимальной выручкой", result.metrics["top_revenue_product"]],
    ], columns=["Показатель", "Значение"])

    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        metrics.to_excel(writer, sheet_name="Показатели", index=False)
        frame.to_excel(writer, sheet_name="Продажи", index=False)
        result.products.to_excel(writer, sheet_name="По товарам", index=False)
        result.monthly.to_excel(writer, sheet_name="По месяцам", index=False)
        for sheet in writer.book.worksheets:
            sheet.freeze_panes = "A2"
            for column in sheet.columns:
                width = min(max(len(str(cell.value or "")) for cell in column) + 2, 35)
                sheet.column_dimensions[column[0].column_letter].width = width
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name="shop_analytics_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.errorhandler(413)
def too_large(_error):
    flash("Файл слишком большой. Максимальный размер — 16 МБ.", "danger")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
