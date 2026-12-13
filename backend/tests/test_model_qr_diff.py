from app.modules.catalog.model_qr_diff import compare_qr_snapshots


def test_diff_keeps_empty_public_fields_distinct_from_hidden_fields_and_identifies_attachment_revisions():
    attachment = {"display_name": "安全报告", "slot_key": "report-1", "version_label": "正式版"}
    common_field = {"key": "rated_voltage", "label": "Rated voltage", "value": "9 V"}

    def snapshot(rows, version):
        return {"approved": {
            "page_content": {"sections": [{
                "key": "specifications", "title": "电池特性数据表", "rows": rows,
            }]},
            "attachments": [{**attachment, "file_version_id": version}],
        }}

    current = snapshot([common_field, {"key": "rated_capacity", "label": "Rated capacity", "value": ""}], "old")
    proposed = snapshot([{**common_field, "value": "12 V"}], "new")

    assert compare_qr_snapshots(current, proposed) == [
        {"section": "电池特性数据表", "field": "额定电压", "before": "9 V", "after": "12 V"},
        {"section": "电池特性数据表", "field": "额定容量", "before": "", "after": None},
        {"section": "公开附件", "field": "安全报告",
         "before": "安全报告\n版本 正式版\n版本标识 old", "after": "安全报告\n版本 正式版\n版本标识 new"},
    ]
