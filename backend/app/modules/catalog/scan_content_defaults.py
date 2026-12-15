from typing import Annotated
from uuid import UUID

from pydantic import Field, StrictBool, ValidationError

from app.errors import ApiError
from app.modules.catalog.entry_schemas import EntryInput
from app.modules.catalog.product_content import ContentText, LabelText, ProductContent, SECTIONS


class DefaultItem(EntryInput):
    id: UUID
    label: LabelText
    value: ContentText
    visible: StrictBool = True


class SectionDefaults(EntryInput):
    title: LabelText
    items: Annotated[list[DefaultItem], Field(max_length=40)]
    field_values: dict[str, ContentText] = Field(default_factory=dict, exclude_if=lambda values: not values)


CATEGORY_VALUES = {
    "name": "Removability and replaceability – not applicable (Article 11, Regulation (EU) 2023/1542)",
    "category": (
        "Portable battery within the meaning of Article 3(1)(10); sealed, 5 kg or less, not designed specifically "
        "for industrial use, not an LMT, EV or SLI battery; rechargeable lithium-ion."
    ),
    "replaceable": (
        "Not applicable. This product is a portable battery placed on the market as such and is not a product "
        "incorporating a portable battery. Article 11(1) applies to products incorporating portable batteries, "
        "therefore no end-user or independent-professional removal and replacement obligation arises for this product. "
        "The battery is a sealed unit; the individual cells inside it are not intended to be removed or replaced."
    ),
    "permitted": (
        "No end-user removal or replacement procedure is foreseen. Any intervention on the sealed battery assembly "
        "is carried out only by the manufacturer or an authorised service partner, in accordance with the service documentation."
    ),
    "prohibited": (
        "Opening, disassembling, crushing, puncturing, short-circuiting, heating or immersing the product is prohibited. "
        "Disassembly using proprietary tools, thermal energy or solvents is not permitted and is not supported."
    ),
    "instructions": (
        "Charging, use, storage, safety and end-of-life handling instructions are set out in the user manual supplied "
        "with the product, in the language or languages required by the Member State in which the battery is placed "
        "on the market. No user battery replacement procedure applies to this product; all handling instructions "
        "are to be taken from the user manual."
    ),
    "exemption": (
        "No derogation under Article 11(2) and no exemption under Article 11(3) is claimed. Article 11 is not applicable "
        "for the reason stated in “Removability and replaceability”; accordingly, the spare-part obligation in Article "
        "11(7) and the software-lock prohibition in Article 11(8) are not triggered."
    ),
}


def preset(number: int, label: str, value: str, *, visible: bool = True) -> dict:
    return {"id": f"65c1ef3d-d8bf-48b2-8a05-{number:012d}", "label": label, "value": value, "visible": visible}


def initial_content_defaults(locale: str = "zh-CN") -> dict:
    zh = locale == "zh-CN"
    return {
        "specifications": {
            "title": "标签上的符号" if zh else "Symbols on the label",
            "items": [
                preset(12, "可充电" if zh else "Rechargeable",
                       "可重复充电，请使用适配的充电设备。" if zh else "Rechargeable. Use compatible charging equipment."),
                preset(13, "CE 标志" if zh else "CE marking",
                       "制造商声明符合适用的欧盟要求" if zh else "The manufacturer declares conformity with applicable EU requirements."),
                preset(14, "单独收集" if zh else "Separate collection",
                       "单独收集，请勿混入生活垃圾" if zh else "Collect separately. Do not dispose of with household waste."),
                preset(15, "电池回收" if zh else "Battery recycling",
                       "请交至电池回收渠道，勿投入生活垃圾或普通包装回收箱。" if zh else
                       "Take batteries to a battery recycling point. Do not put them in household waste or ordinary packaging recycling bins."),
            ],
        },
        "composition": {
            "title": "化学成分" if zh else "Chemical composition",
            "items": [
                preset(1, "关键原材料（>0.1% w/w）" if zh else "Critical raw materials (>0.1% w/w)", "Lithium, Graphite, Copper, Nickel"),
            ],
        },
        "extinguishing": {
            "title": "灭火剂" if zh else "Extinguishing agents",
            "items": [
                preset(2, "可用灭火剂" if zh else "Suitable extinguishing agents", "Water, CO2, Dry powder, Foam"),
            ],
        },
        "substances": {
            "title": "有害物质声明" if zh else "Hazardous substance statement",
            "items": [
                preset(3, "Hg（汞）" if zh else "Hg (Mercury)", "≤0.0005%"),
                preset(4, "Cd（镉）" if zh else "Cd (Cadmium)", "≤0.002%"),
                preset(5, "Pb（铅）" if zh else "Pb (Lead)", "≤0.01%"),
            ],
        },
        "safety": {
            "title": "警告与安全使用" if zh else "Warnings and safe use",
            "items": [
                preset(16, "远离儿童" if zh else "Keep away from children",
                       "将电池放在儿童接触不到的地方。切勿让儿童接触或吞食电池。" if zh else
                       "Keep batteries out of the reach of children. Do not allow children to handle or swallow batteries."),
                preset(17, "安全使用" if zh else "Safe use",
                       "警告：请勿短路、刺破、挤压、拆解、过度充电或将电池暴露于高温或火焰中。若电池出现鼓包、漏液、散发异味或其他异常情况，请立即停止使用。远离儿童。仅可搭配指定充电器和设备使用。处理不当可能引发火灾、爆炸或造成化学灼伤。"
                       if zh else "Warning: Do not short-circuit, puncture, crush, disassemble, overcharge or expose the battery to high temperatures or fire. Stop use immediately if the battery swells, leaks, emits odour or shows other abnormalities. Keep away from children. Use only with specified chargers and equipment. Improper handling may result in fire, explosion or chemical burns."),
            ],
        },
        "waste": {
            "title": "废物预防与管理" if zh else "Waste prevention and management",
            "items": [
                preset(
                    6, "废物预防" if zh else "Role in waste prevention",
                    "避免深度放电、过充、短路、穿刺、挤压以及高温环境暴露。请使用标称电压与电流范围内的指定充电器。电池宜存放在阴凉干燥处并保持适宜电量，以减缓容量衰减、延长使用寿命。"
                    if zh else "Avoid deep discharge, overcharging, short circuit, physical puncture, extrusion and exposure to high temperature. Use specified chargers within the rated voltage and current range. Store the battery in a cool, dry place with proper state of charge to slow capacity degradation and extend service life.",
                ),
                preset(
                    7, "分类收集" if zh else "Role in separate collection",
                    "请勿将本电池与未分类的城市生活垃圾一同丢弃。终端用户应将废电池送至指定的分类收集点或授权的回收渠道，以便妥善回收。"
                    if zh else "Do not discard this battery together with unsorted municipal household waste. End users shall deliver waste batteries to designated separate collection points or authorised take-back channels for proper recycling.",
                ),
                preset(
                    8, "回收、再利用、改作他用与处理" if zh else "Collection, reuse, repurposing and treatment",
                    "废电池可交至当地经授权的电池收集点、经销商回收点或经认证的废电池处理机构。收集后的电池将依适用法规进行拆解、材料回收与无害化处理。"
                    if zh else "Waste batteries may be handed over to local authorised battery collection points, distributor take-back points or certified waste battery treatment operators. Collected batteries will undergo dismantling, material recovery and environmentally sound treatment in compliance with applicable regulations.",
                ),
                preset(
                    9, "废电池安全处理" if zh else "Safety in handling waste batteries",
                    "请勿拆解、挤压、焚烧或加热废电池。如发生泄漏、鼓胀或破损，请避免直接接触电解液。应将异常电芯隔离存放，防止短路与起火风险。送交收集前，请对破损电池作妥善包装。"
                    if zh else "Do not disassemble, crush, incinerate or heat waste batteries. If leakage, swelling or damage occurs, avoid direct contact with electrolyte. Isolate defective cells to prevent short circuit and fire risk. Pack damaged batteries properly before sending for collection.",
                ),
                preset(
                    10, "对环境和人类健康的影响" if zh else "Impact on the environment and health",
                    "不当处置可能导致电池物质泄漏，污染土壤与水体。热分解或燃烧可能释放有害气体，危害人体健康与环境。"
                    if zh else "Improper disposal may lead to leakage of battery substances, contaminating soil and water. Thermal decomposition or burning can release harmful gases and endanger human health and the environment.",
                ),
                preset(
                    11, "德国市场专用补充说明" if zh else "Additional information for Germany",
                    "在德国，请将废电池交至零售门店的电池收集箱或市政回收点，与生活垃圾分开投放。"
                    if zh else "Return used batteries to a battery collection box at a retailer or a municipal collection point in Germany. Keep them separate from household waste.",
                    visible=False,
                ),
            ],
        },
        "category": {
            "title": SECTIONS["category"]["zh" if zh else "en"],
            "field_values": dict(CATEGORY_VALUES),
            "items": [],
        },
        "declaration": {
            "title": "相关合规文件" if zh else "Related compliance documents",
            "items": [],
        },
    }


def template_defaults(layout: dict) -> dict:
    original = initial_content_defaults()
    defaults = layout.get("content_defaults")
    if defaults is None:
        return original
    if not defaults:
        return {}
    category = defaults.get("category", original["category"])
    return {
        **{key: original[key] for key in ("specifications", "safety")},
        **defaults,
        "category": {**category, "field_values": {**CATEGORY_VALUES, **category.get("field_values", {})}},
    }


def localized_defaults(layout: dict, locale: str) -> dict:
    defaults = template_defaults(layout)
    if locale != "en":
        return defaults
    original = initial_content_defaults()
    english = initial_content_defaults("en")
    result = dict(defaults)
    for key in defaults.keys() & original.keys():
        section = defaults[key]
        title = section["title"]
        if title == original[key]["title"]:
            title = english[key]["title"]
        pairs = {a["id"]: (a, b) for a, b in zip(original[key]["items"], english[key]["items"], strict=True)}
        items = []
        for item in section["items"]:
            row = dict(item)
            if item["id"] in pairs:
                zh, en = pairs[item["id"]]
                for name in ("label", "value"):
                    if item[name] == zh[name]:
                        row[name] = en[name]
            items.append(row)
        result[key] = {**section, "title": title, "items": items}
    return result


def native_overrides(key: str, section: dict, presets: list[dict]) -> set[str]:
    fields = {name for name, field in section.get("fields", {}).items() if field.get("value", "").strip()}
    groups = {name for name, rows in section.get("groups", {}).items()
              if any(any(value.strip() for value in row["values"].values()) for row in rows)}
    if key == "composition" and ("description" in fields or "components" in groups):
        return {presets[0]["id"]}
    if key == "extinguishing" and "agents" in groups:
        return {presets[0]["id"]}
    if key == "substances" and "limits" in groups:
        return {item["id"] for item in presets}
    if key == "waste":
        names = ("prevention", "collection", "recovery", "safe_handling", "impact")
        return {item["id"] for name, item in zip(names, presets) if name in fields}
    return set()


def with_content_defaults(document: dict, layout: dict, locale: str) -> dict:
    content = document.get("product_content") or {}
    sections = dict(content.get("sections", {}))
    presets = initial_content_defaults()
    for key, defaults in localized_defaults(layout, locale).items():
        if key in content.get("removed_sections", []):
            continue
        section = dict(sections.get(key, {}))
        if not section.get("title", "").strip():
            section["title"] = defaults["title"]
        existing = section.get("custom", [])
        ids = {item["id"] for item in existing}
        labels = {item["label"].strip().casefold() for item in existing if item.get("label")}
        if key in presets:
            ids.update(native_overrides(key, section, presets[key]["items"]))
            fields = dict(section.get("fields", {}))
            for definition in SECTIONS[key]["fields"]:
                name = definition["key"]
                if not fields.get(name, {}).get("value", "").strip():
                    if name in defaults.get("field_values", {}):
                        fields[name] = {"value": defaults["field_values"][name],
                                        "visible": fields.get(name, {}).get("visible", True)}
                        continue
                    has_symbols = name == "symbols" and bool(section.get("groups", {}).get("symbols"))
                    fields[name] = {"value": "", "visible": bool(has_symbols and fields.get(name, {}).get("visible", True))}
            section["fields"] = fields
        additions = [
            {**item, "kind": "textarea" if len(item["value"]) > 80 or "\n" in item["value"] else "text"}
            for item in defaults["items"]
            if item["id"] not in ids and item["label"].strip().casefold() not in labels
        ]
        section["custom"] = [*additions, *existing]
        sections[key] = section
    result = {**content, "sections": sections}
    try:
        validated = ProductContent.model_validate(result)
    except ValidationError as error:
        raise ApiError(422, "SCAN_CONTENT_DEFAULTS_CONFLICT", "模板默认内容与已有资料冲突或超出容量限制，请检查字段和明细。") from error
    return {**document, "product_content": validated.model_dump(mode="json")}
