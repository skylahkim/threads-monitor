#!/usr/bin/env python3
"""
Threads 모니터 - 특정 사용자의 새 포스트를 감지하여 Slack으로 알림
매 15분마다 cron으로 실행하여 새 포스트를 확인합니다.

방식: Threads 프로필 페이지 HTML에서 내장된 JSON 데이터(data-sjs)를 파싱.
모바일 User-Agent 사용 시 서버가 SSR 데이터를 포함하여 응답함.
"""

import requests
import json
import os
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

# ==================== 설정 ====================
MONITOR_USERS = [
    # Add Threads usernames to monitor, e.g.:
    # "zuck",
    # "openai",
]

SLACK_WEBHOOK_URL = os.getenv("THREADS_SLACK_WEBHOOK", "")

STATE_FILE = Path(__file__).parent / "state.json"

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/16.6 Mobile/15E148 Safari/604.1"
)

KST = ZoneInfo("Asia/Seoul")


# ==================== 상태 관리 ====================
def load_state():
    if STATE_FILE.exists():
        try:
            with open(STATE_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, ValueError):
            print("  ⚠️  state.json 손상 - 초기화합니다")
    return {}


def save_state(state):
    state["_updated_at"] = datetime.now(KST).isoformat()
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)


# ==================== Threads 데이터 가져오기 ====================
def fetch_threads_posts(username):
    """프로필 페이지 HTML에서 포스트 데이터 추출"""
    resp = requests.get(
        f"https://www.threads.net/@{username}",
        headers={
            "User-Agent": MOBILE_UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
        timeout=15,
    )
    resp.raise_for_status()

    # <script data-sjs> 태그에서 JSON 추출
    scripts = re.findall(
        r"<script[^>]*data-sjs[^>]*>(.*?)</script>", resp.text, re.DOTALL
    )

    posts = []
    seen_ids = set()

    for script_text in scripts:
        try:
            data = json.loads(script_text)
        except json.JSONDecodeError:
            continue

        # nested 구조에서 thread_items 재귀 탐색
        for item in _find_thread_items(data):
            post = item.get("post", {})
            pk = str(post.get("pk", ""))
            if not pk or pk in seen_ids:
                continue
            seen_ids.add(pk)

            caption = post.get("caption") or {}
            code = post.get("code", "")

            posts.append(
                {
                    "id": pk,
                    "code": code,
                    "text": caption.get("text", ""),
                    "taken_at": post.get("taken_at", 0),
                    "like_count": post.get("like_count", 0),
                    "username": post.get("user", {}).get("username", username),
                    "permalink": (
                        f"https://www.threads.net/@{username}/post/{code}"
                        if code
                        else ""
                    ),
                }
            )

    # 최신순 정렬
    posts.sort(key=lambda p: p["taken_at"], reverse=True)
    return posts


def _find_thread_items(obj, depth=0):
    """JSON 객체를 재귀 탐색하여 thread_items 배열의 요소를 반환"""
    if depth > 50:
        return []
    results = []
    if isinstance(obj, dict):
        if "thread_items" in obj and isinstance(obj["thread_items"], list):
            results.extend(obj["thread_items"])
        for v in obj.values():
            results.extend(_find_thread_items(v, depth + 1))
    elif isinstance(obj, list):
        for item in obj:
            results.extend(_find_thread_items(item, depth + 1))
    return results


# ==================== Slack 알림 ====================
def send_slack_notification(posts, username):
    if not SLACK_WEBHOOK_URL:
        print("  ⚠️  SLACK_WEBHOOK_URL 미설정 - 콘솔 출력만 합니다")
        for p in posts:
            print(f"  📝 @{username}: {p['text'][:100]}")
        return

    for post in posts:
        text_preview = post["text"][:500] + ("..." if len(post["text"]) > 500 else "")
        taken_at_str = ""
        if post["taken_at"]:
            dt = datetime.fromtimestamp(post["taken_at"], tz=KST)
            taken_at_str = dt.strftime("%Y-%m-%d %H:%M")

        blocks = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Threads @{username}*\n{text_preview if text_preview else '(미디어 포스트)'}",
                },
            },
        ]

        context_parts = []
        if post["like_count"]:
            context_parts.append(f"likes {post['like_count']:,}")
        if taken_at_str:
            context_parts.append(taken_at_str)
        if post["permalink"]:
            context_parts.append(f"<{post['permalink']}|View>")

        if context_parts:
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": " · ".join(context_parts)}],
                }
            )

        payload = {
            "text": f"New thread from @{username}: {post['text'][:100]}",
            "blocks": blocks,
        }

        try:
            resp = requests.post(SLACK_WEBHOOK_URL, json=payload, timeout=10)
            resp.raise_for_status()
            print(f"  ✅ Slack 알림 전송: post {post['id']}")
        except requests.exceptions.RequestException as e:
            print(f"  ❌ Slack 전송 실패: {e}")


def send_error_notification(error_msg):
    if not SLACK_WEBHOOK_URL:
        return
    payload = {
        "text": f"Threads Monitor Error: {error_msg}",
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "Threads Monitor Error"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"```{error_msg}```"},
            },
        ],
    }
    try:
        requests.post(SLACK_WEBHOOK_URL, json=payload, timeout=10)
    except requests.exceptions.RequestException:
        pass


# ==================== 메인 로직 ====================
def check_user(username, state):
    print(f"  🔍 @{username} 확인 중...")

    posts = fetch_threads_posts(username)

    if not posts:
        print("  ℹ️  포스트 없음 또는 파싱 실패")
        return state

    print(f"  📊 {len(posts)}개 포스트 발견")

    # 새 포스트 필터링
    last_seen_id = state.get(f"{username}_last_id")
    if last_seen_id:
        # 마지막으로 본 포스트 이후의 것만 (최신순 정렬 기준)
        new_posts = []
        found_last = False
        for p in posts:
            if p["id"] == last_seen_id:
                found_last = True
                break
            new_posts.append(p)
        # last_seen_id가 페이지에 없으면 (오래됨) → 알림 폭탄 방지
        if not found_last and len(new_posts) > 5:
            print(f"  ⚠️  last_seen_id가 페이지에 없음 - 최신 3개만 알림")
            new_posts = new_posts[:3]
    else:
        # 첫 실행: 최신 1개만 알림 (알림 폭탄 방지)
        new_posts = posts[:1] if posts else []
        print("  ℹ️  첫 실행 - 최신 1개만 알림")

    # 짧은 포스트 필터 (번호 매기기용 등 30자 미만 제외)
    MIN_TEXT_LENGTH = 30
    notify_posts = [
        p
        for p in new_posts
        if len(re.sub(r"https?://\S+", "", p["text"]).strip()) >= MIN_TEXT_LENGTH
    ]

    if notify_posts:
        skipped = len(new_posts) - len(notify_posts)
        skip_msg = f" (짧은 포스트 {skipped}개 제외)" if skipped else ""
        print(f"  🆕 새 포스트 {len(notify_posts)}개 알림!{skip_msg}")
        send_slack_notification(list(reversed(notify_posts)), username)
    else:
        print("  ℹ️  새 포스트 없음")

    # 가장 최근 포스트 ID 저장
    if posts:
        state[f"{username}_last_id"] = posts[0]["id"]

    return state


def main():
    now = datetime.now(KST)
    print(f"🚀 Threads Monitor [{now.strftime('%Y-%m-%d %H:%M:%S')}]")

    try:
        state = load_state()

        for username in MONITOR_USERS:
            try:
                state = check_user(username, state)
            except Exception as e:
                print(f"  ❌ @{username} 오류: {e}")
                send_error_notification(f"@{username}: {e}")

        save_state(state)
        print("✅ 완료")

    except Exception as e:
        print(f"❌ 치명적 오류: {e}")
        send_error_notification(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
