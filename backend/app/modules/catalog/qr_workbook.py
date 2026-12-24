from collections.abc import Iterable
from datetime import timedelta, timezone
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU


COLUMNS = (
    ("品牌", 18), ("品牌型号", 22), ("颜色", 16), ("实际批号", 24), ("制造年月", 14),
    ("二维码", 22), ("完整 URL", 57), ("核验结果", 16), ("PNG 文件", 42), ("SVG 文件", 42), ("PDF 文件", 42),
)


MODEL_COLUMNS = (
    ("品牌", 18), ("品牌型号", 22), ("二维码", 22),
    ("完整 URL", 57), ("申请数量", 14), ("PO 号", 26), ("S/N 码", 30),
    ("二维码创建时间", 24), ("PNG 文件", 42), ("SVG 文件", 42), ("PDF 文件", 42),
)
SHANGHAI = timezone(timedelta(hours=8))


def write_qr_workbook(path: Path, items: list[dict], images: Iterable[bytes], *, model_qrs: bool = False) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "二维码清单"
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "A2"
    sheet.print_title_rows = "1:1"
    sheet.row_dimensions[1].height = 24

    font_name = "微软雅黑"
    header_fill = PatternFill("solid", fgColor="244360")
    header_font = Font(name=font_name, size=10, bold=True, color="FFFFFF")
    text_font = Font(name=font_name, size=10, color="24354B")
    link_font = Font(name=font_name, size=10, color="185797", underline="single")
    alternate_fill = PatternFill("solid", fgColor="F3F7FB")
    row_border = Border(bottom=Side(style="thin", color="DFE8F1"))
    aligned = Alignment(vertical="center", wrap_text=True, indent=1)
    centered = Alignment(horizontal="center", vertical="center", wrap_text=True)

    columns = MODEL_COLUMNS if model_qrs else COLUMNS
    qr_column = 3 if model_qrs else 6
    url_column = 4 if model_qrs else 7
    centered_columns = (qr_column, 5, 8) if model_qrs else (5, 6, 8)

    for column, (label, width) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
        cell = sheet.cell(1, column, label)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = centered

    for row_number, (item, png) in enumerate(zip(items, images, strict=True), 2):
        sheet.row_dimensions[row_number].height = 111
        if model_qrs:
            values = (
                item["brand"], item["model"], None, item["url"], item["requested_quantity"],
                item["po_number"], item["sn_code"], item["created_at"].astimezone(SHANGHAI).replace(tzinfo=None, microsecond=0),
                item["png_file"], item["svg_file"], item["pdf_file"],
            )
        else:
            status = "测试包\n码图通过" if item["test_only"] else "码图通过"
            if item.get("purpose") == "preprint":
                status += "\n线上待核验"
            values = (
                item["brand"], item["model"], item["color"], item["batch_code"], item["manufacture_month"],
                None, item["url"], status, item["png_file"], item["svg_file"], item["pdf_file"],
            )
        for column, value in enumerate(values, 1):
            cell = sheet.cell(row_number, column, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.font = text_font
            cell.alignment = centered if column in centered_columns else aligned
            cell.border = row_border
            if row_number % 2 == 0:
                cell.fill = alternate_fill
        if model_qrs:
            sheet.cell(row_number, 6).number_format = "@"
            sheet.cell(row_number, 7).number_format = "@"
            sheet.cell(row_number, 8).number_format = "yyyy-mm-dd hh:mm"
        else:
            sheet.cell(row_number, 4).number_format = "@"
        url_cell = sheet.cell(row_number, url_column)
        url_cell.hyperlink = item["url"]
        url_cell.font = link_font

        image = Image(BytesIO(png))
        image.anchor = TwoCellAnchor(
            editAs="twoCell",
            _from=AnchorMarker(col=qr_column - 1, row=row_number - 1, colOff=pixels_to_EMU(12), rowOff=pixels_to_EMU(8)),
            to=AnchorMarker(col=qr_column - 1, row=row_number - 1, colOff=pixels_to_EMU(144), rowOff=pixels_to_EMU(140)),
        )
        sheet.add_image(image)

    sheet.auto_filter.ref = sheet.dimensions
    book.save(path)
