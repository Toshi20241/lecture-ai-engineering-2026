"""第8回宿題: 全出典ページが実際に検索されたかを確かめる（APIキー不要）。"""

import pytest

from app import gate


@pytest.mark.parametrize(
    ("answer", "retrieved", "expected"),
    [
        pytest.param("固定します（第2回・PDF p.52）", {(2, 52)}, True, id="retrieved-page"),
        pytest.param("固定します（第2回・PDF p.99）", {(2, 52)}, False, id="unretrieved-page"),
        pytest.param("第2回・PDF p.51, p.52", {(2, 51), (2, 52)}, True, id="all-listed-pages"),
        pytest.param("第2回・PDF p.51, p.52", {(2, 51)}, False, id="second-page-missing"),
        pytest.param("第2回・PDF p.51, p.52", {(2, 52)}, False, id="first-page-missing"),
        pytest.param("第2回 PDF p.51、52", {(2, 51), (2, 52)}, True, id="short-page-list"),
        pytest.param("第 2 回 ･ PDF p 51, p. 52", {(2, 51), (2, 52)}, True, id="existing-format-variants"),
        pytest.param("第1回・PDF p.52", {(2, 52)}, False, id="same-page-wrong-lecture"),
        pytest.param("第2回・PDF p.52 と第3回・PDF p.12", {(2, 52), (3, 12)}, True, id="multiple-lectures"),
        pytest.param("第2回・PDF p.52 と第3回・PDF p.12", {(2, 52)}, False, id="later-citation-missing"),
        pytest.param("第2回・PDF p.52 と第2回・PDF p.99", {(2, 52)}, False, id="mixed-valid-invalid"),
        pytest.param("第2回・PDF p.52、再掲は第2回・PDF p.52", {(2, 52)}, True, id="duplicate-citation"),
        pytest.param("出典のない回答です。", {(2, 52)}, False, id="no-citation"),
        pytest.param("", set(), False, id="empty-answer"),
        pytest.param("第2回・PDF p.52", set(), False, id="empty-retrieval"),
        pytest.param("第2回・PDF p.51-53", {(2, 51), (2, 52), (2, 53)}, True, id="inclusive-range"),
        pytest.param("第2回・PDF p.51-53", {(2, 51), (2, 53)}, False, id="range-middle-missing"),
        pytest.param("第2回・PDF p.51〜p.52, p.54", {(2, 51), (2, 52), (2, 54)}, True, id="range-and-list"),
        pytest.param("第2回・PDF p.52-51", {(2, 51), (2, 52)}, False, id="reversed-range"),
        pytest.param("第2回・PDF p.0", {(2, 0)}, False, id="zero-page"),
        pytest.param("第2回・PDF p.1-999999999999", {(2, 1)}, False, id="oversized-range"),
    ],
)
def test_citation_pages_checks_every_reference(answer, retrieved, expected):
    checks = gate.check_answer(answer, ["search_materials"], [], 2, retrieved)
    assert checks["citation_pages"] is expected


def test_unretrieved_page_stops_gate_without_weakening_original_rules():
    checks = gate.check_answer("固定します（第2回・PDF p.99）", ["search_materials"], [], 2, {(2, 52)})
    assert {key: value for key, value in checks.items() if key != "citation_pages"} == {
        "citation": True,
        "searched": True,
        "no_search_error": True,
        "expected_lecture": True,
    }
    assert not all(checks.values())
    assert gate.CHECK_NAMES["citation_pages"] == "出典のページ"


def test_matching_pages_do_not_override_search_failure():
    checks = gate.check_answer("第2回・PDF p.52", [], ["検索に失敗しました"], 2, {(2, 52)})
    assert checks["citation_pages"]
    assert not checks["searched"]
    assert not checks["no_search_error"]
    assert not all(checks.values())
