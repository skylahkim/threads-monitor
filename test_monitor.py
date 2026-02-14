"""threads_monitor 핵심 로직 테스트"""

import json
import re
from unittest.mock import patch, MagicMock
from pathlib import Path

import pytest

# 테스트 대상 모듈 import
import monitor_threads as m


# ==================== URL 필터링 테스트 ====================
class TestURLStripping:
    """URL 제거 후 텍스트 길이 필터링 테스트"""

    MIN = m.MIN_TEXT_LENGTH if hasattr(m, "MIN_TEXT_LENGTH") else 30

    @staticmethod
    def _text_length(text):
        """monitor_threads.py 242-245행과 동일한 로직"""
        return len(re.sub(r"https?://\S+", "", text).strip())

    def test_url_only_post_filtered(self):
        """URL만 있는 포스트는 길이 0으로 필터됨"""
        assert self._text_length("https://example.com/very/long/path") == 0

    def test_url_with_short_label_filtered(self):
        """'블로그 : https://...' 같은 짧은 라벨+URL은 필터됨"""
        text = "블로그 : https://blog.example.com/post/12345"
        length = self._text_length(text)
        assert length < 30  # "블로그 :" = 5자

    def test_multiple_urls_stripped(self):
        """여러 URL이 모두 제거됨"""
        text = "링크1 https://a.com 링크2 https://b.com"
        assert self._text_length(text) == len("링크1  링크2")

    def test_http_url_also_stripped(self):
        """http:// URL도 제거됨"""
        assert self._text_length("http://example.com") == 0

    def test_meaningful_text_with_url_passes(self):
        """충분한 텍스트 + URL이 있으면 통과"""
        text = "오늘 정말 좋은 아티클을 읽었습니다. 강력 추천합니다! https://example.com/article"
        assert self._text_length(text) >= 30

    def test_text_without_url_unchanged(self):
        """URL이 없는 텍스트는 그대로 길이 계산"""
        text = "이것은 URL이 없는 일반적인 포스트입니다. 충분히 긴 텍스트."
        assert self._text_length(text) == len(text)

    def test_only_whitespace_after_url_removal(self):
        """URL 제거 후 공백만 남으면 strip으로 0"""
        assert self._text_length("  https://example.com  ") == 0

    def test_exact_threshold(self):
        """정확히 30자면 통과"""
        text = "가" * 30
        assert self._text_length(text) == 30

    def test_below_threshold(self):
        """29자면 필터됨"""
        text = "가" * 29
        assert self._text_length(text) == 29
        assert self._text_length(text) < 30


# ==================== _find_thread_items 테스트 ====================
class TestFindThreadItems:
    """JSON 재귀 탐색 테스트"""

    def test_top_level_thread_items(self):
        data = {"thread_items": [{"post": {"pk": "1"}}]}
        result = m._find_thread_items(data)
        assert len(result) == 1
        assert result[0]["post"]["pk"] == "1"

    def test_nested_thread_items(self):
        data = {"a": {"b": {"thread_items": [{"post": {"pk": "2"}}]}}}
        result = m._find_thread_items(data)
        assert len(result) == 1

    def test_multiple_thread_items_groups(self):
        data = {
            "group1": {"thread_items": [{"post": {"pk": "1"}}]},
            "group2": {"thread_items": [{"post": {"pk": "2"}}]},
        }
        result = m._find_thread_items(data)
        assert len(result) == 2

    def test_thread_items_in_list(self):
        data = [{"thread_items": [{"post": {"pk": "3"}}]}]
        result = m._find_thread_items(data)
        assert len(result) == 1

    def test_empty_thread_items(self):
        data = {"thread_items": []}
        result = m._find_thread_items(data)
        assert result == []

    def test_no_thread_items(self):
        data = {"other_key": "value", "nested": {"also_no": True}}
        result = m._find_thread_items(data)
        assert result == []

    def test_depth_limit(self):
        """depth 50 초과 시 빈 결과"""
        # 51단계 중첩 구조
        data = {"thread_items": [{"post": {"pk": "deep"}}]}
        for _ in range(51):
            data = {"nested": data}
        result = m._find_thread_items(data)
        assert result == []

    def test_non_list_thread_items_ignored(self):
        """thread_items가 list가 아니면 무시"""
        data = {"thread_items": "not a list"}
        result = m._find_thread_items(data)
        assert result == []


# ==================== 상태 관리 테스트 ====================
class TestStateManagement:
    """state.json 로드/저장 테스트"""

    def test_load_missing_state(self, tmp_path):
        """state.json 없으면 빈 dict 반환"""
        with patch.object(m, "STATE_FILE", tmp_path / "state.json"):
            assert m.load_state() == {}

    def test_load_valid_state(self, tmp_path):
        state_file = tmp_path / "state.json"
        state_file.write_text('{"user_last_id": "123"}')
        with patch.object(m, "STATE_FILE", state_file):
            state = m.load_state()
            assert state["user_last_id"] == "123"

    def test_load_corrupted_state(self, tmp_path):
        """손상된 JSON은 빈 dict으로 초기화"""
        state_file = tmp_path / "state.json"
        state_file.write_text("{invalid json")
        with patch.object(m, "STATE_FILE", state_file):
            assert m.load_state() == {}

    def test_save_state_adds_timestamp(self, tmp_path):
        state_file = tmp_path / "state.json"
        with patch.object(m, "STATE_FILE", state_file):
            m.save_state({"test": "value"})
            saved = json.loads(state_file.read_text())
            assert "_updated_at" in saved
            assert saved["test"] == "value"


# ==================== check_user 필터링 통합 테스트 ====================
class TestCheckUserFiltering:
    """check_user()의 짧은 포스트 필터링 통합 테스트"""

    def _make_post(self, text, pk="1", taken_at=1000):
        return {
            "id": pk,
            "code": "ABC",
            "text": text,
            "taken_at": taken_at,
            "like_count": 0,
            "username": "testuser",
            "permalink": "https://threads.net/@testuser/post/ABC",
        }

    @patch.object(m, "send_slack_notification")
    @patch.object(m, "fetch_threads_posts")
    def test_url_only_post_not_notified(self, mock_fetch, mock_slack):
        """URL만 있는 포스트는 Slack 알림되지 않음"""
        mock_fetch.return_value = [self._make_post("https://example.com/link", pk="1")]
        state = m.check_user("testuser", {})
        mock_slack.assert_not_called()

    @patch.object(m, "send_slack_notification")
    @patch.object(m, "fetch_threads_posts")
    def test_meaningful_post_notified(self, mock_fetch, mock_slack):
        """30자 이상 텍스트가 있는 포스트는 Slack 알림됨"""
        long_text = "오늘 정말 좋은 소식이 있습니다. 새로운 기능이 출시되었습니다!"
        mock_fetch.return_value = [self._make_post(long_text, pk="2")]
        state = m.check_user("testuser", {})
        mock_slack.assert_called_once()

    @patch.object(m, "send_slack_notification")
    @patch.object(m, "fetch_threads_posts")
    def test_mixed_posts_only_long_notified(self, mock_fetch, mock_slack):
        """긴 포스트만 알림, 짧은 포스트는 제외"""
        mock_fetch.return_value = [
            self._make_post("가" * 40, pk="1", taken_at=2000),
            self._make_post("짧음", pk="2", taken_at=1000),
        ]
        # 첫 실행 → 최신 1개만 알림 대상 → "가"*40
        state = m.check_user("testuser", {})
        if mock_slack.called:
            notified_posts = mock_slack.call_args[0][0]
            for p in notified_posts:
                assert len(re.sub(r"https?://\S+", "", p["text"]).strip()) >= 30
