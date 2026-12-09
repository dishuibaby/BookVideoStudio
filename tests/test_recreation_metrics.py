"""Unit and performance tests for backend/recreation_metrics.py."""
import sys
import time
from pathlib import Path

workspace = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(workspace / "backend"))

import recreation_metrics


def test_metrics_detect_all_seven_signals():
    source = (
        "1985年冬天，张老师带着50个孩子翻过三座山。\n"
        "那时候条件非常艰苦，大家每天只吃两顿饭。"
    )
    draft = (
        "值得一提的是，张老师在1986年冬天带着孩子们翻过山。\n"
        "那时候条件非常艰苦，大家每天只吃两顿饭。\n"
        "这是一句没有任何停顿并且故意写得非常非常长用来测试单气口超过二十五个字的句子。\n"
        + "这是一段故意写得很长很长用来测试超过一百个字的分镜自然段提醒的内容。" * 4
    )
    res = recreation_metrics.analyze_recreation(
        source,
        draft,
        polyphone_watchlist=["重担", "长辈"],
    )
    assert res["effective_characters"]["source"] > 0
    assert res["effective_characters"]["draft"] > 0
    assert res["estimated_ai_voice_seconds"] > 0
    assert res["literal_overlap"]["character_4gram_jaccard_hint"] > 0
    assert res["literal_overlap"]["longest_common_effective_span_length"] >= 8
    assert any("那时候条件非常艰苦" in s for s in res["literal_overlap"]["repeated_full_sentences"])
    assert "1985年" in res["number_tokens"]["missing_from_draft"]
    assert "1986年" in res["number_tokens"]["new_in_draft"]
    assert "值得一提的是" in res["voice_and_rhythm_hints"]["ai_cliche_hits"]
    assert len(res["voice_and_rhythm_hints"]["long_breath_clauses"]) >= 1
    assert len(res["voice_and_rhythm_hints"]["long_paragraphs"]) >= 1


def test_metrics_polyphone_and_approved_spans():
    source = "《年轮》讲的是知青挑起家庭重担的故事。"
    draft = "《年轮》讲的是知青挑起家庭重担的故事，长辈们都记在心里。"
    res = recreation_metrics.analyze_recreation(
        source,
        draft,
        approved=["《年轮》"],
        polyphone_watchlist=["重担", "长辈", "曾国藩"],
    )
    assert res["voice_and_rhythm_hints"]["polyphone_hits"] == ["重担", "长辈"]
    assert "年轮" not in res["literal_overlap"]["longest_common_effective_span"]


def test_metrics_performance_under_5ms_for_2000_chars():
    chunk = "张奶奶五十八岁那年退休后，每周坚持在灯下写读书笔记，记录生活里最实在的道理。"
    source = (chunk + "\n") * 55  # ~2100 chars
    draft = ("李爷爷六十岁以后也养成了每天翻几页书的习惯，遇到不明白的事先对照书里讲的分寸。" + "\n") * 55

    # Warm up once
    recreation_metrics.analyze_recreation(source, draft, polyphone_watchlist=["重担", "长辈"])

    t0 = time.perf_counter()
    res = recreation_metrics.analyze_recreation(source, draft, polyphone_watchlist=["重担", "长辈"])
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert res["effective_characters"]["source"] >= 1800
    assert elapsed_ms < 5.0, f"Expected < 5ms, got {elapsed_ms:.2f}ms"
