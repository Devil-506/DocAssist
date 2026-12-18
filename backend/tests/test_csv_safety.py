import pytest
from app.security import spreadsheet_safe

@pytest.mark.parametrize("value", ["=1+1", "+1", "-1", "@SUM(A1)", "  =1", "\ttext", "\rtext", "\ntext", "＝1+1"])
def test_neutralizes_formula_like_text(value):
    assert spreadsheet_safe(value) == "'" + value

@pytest.mark.parametrize("value", ["normal question", "", 3, None, "2026-12-18"])
def test_preserves_normal_values(value):
    assert spreadsheet_safe(value) == value
