import ast
from pathlib import Path


SOURCE = (
    Path(__file__).resolve().parents[1] / "ui" / "quotation_tab_component.py"
).read_text(encoding="utf-8")


def _literal_keyword(call, name):
    for keyword in call.keywords:
        if keyword.arg == name:
            return ast.literal_eval(keyword.value)
    raise AssertionError(f"missing keyword: {name}")


def test_customer_header_rows_and_width_cannot_overlap():
    tree = ast.parse(SOURCE)
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]

    column_config = next(
        call
        for call in calls
        if isinstance(call.func, ast.Attribute)
        and call.func.attr == "grid_columnconfigure"
        and call.args
        and isinstance(call.args[0], ast.Constant)
        and call.args[0].value == 0
        and any(keyword.arg == "minsize" for keyword in call.keywords)
    )
    assert _literal_keyword(column_config, "minsize") >= 112

    attn_label = next(
        call
        for call in calls
        if isinstance(call.func, ast.Attribute)
        and call.func.attr == "CTkLabel"
        and any(
            keyword.arg == "text"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value == "联系人 (Attn):"
            for keyword in call.keywords
        )
    )
    assert _literal_keyword(attn_label, "width") >= 108

    source_grid = next(
        call
        for call in calls
        if isinstance(call.func, ast.Attribute)
        and call.func.attr == "grid"
        and isinstance(call.func.value, ast.Attribute)
        and call.func.value.attr == "customer_source_label"
    )
    assert _literal_keyword(source_grid, "row") == 2

    # The read-only customer-detail hint follows the source row.
    assert ").grid(row=3, column=0, columnspan=3" in SOURCE
