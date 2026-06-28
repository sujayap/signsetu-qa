import time
import threading
import requests
import pytest

# ── Config ──────────────────────────────────────────────────────────────────
BASE_URL = "https://qa-testing-navy.vercel.app"
CANDIDATE_ID = f"sujaya-{int(time.time())}"   # fresh every run, no manual change needed

VALID_USER = "testuser"
VALID_PASS = "testpassword"

VALID_VIDEO = {
    "title": "Pytest Demo Video",
    "url": "https://example.com/sample.mp4",
    "duration": 120,
    "language": "en",
}

print(f"\n>>> Using Candidate ID: {CANDIDATE_ID}\n")


# ── HTTP helpers ─────────────────────────────────────────────────────────────
def make_headers(token=None, candidate_id=CANDIDATE_ID):
    h = {"Content-Type": "application/json", "X-Candidate-ID": candidate_id}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h

def do_auth(user=VALID_USER, password=VALID_PASS):
    return requests.post(f"{BASE_URL}/api/auth",
                         json={"username": user, "password": password},
                         headers=make_headers())

def do_create_video(token, payload=None):
    return requests.post(f"{BASE_URL}/api/videos",
                         json=payload or VALID_VIDEO,
                         headers=make_headers(token))

def do_list_videos(token, limit=None):
    params = {"limit": limit} if limit is not None else {}
    return requests.get(f"{BASE_URL}/api/videos",
                        params=params, headers=make_headers(token))

def do_get_video(token, video_id):
    return requests.get(f"{BASE_URL}/api/videos/{video_id}",
                        headers=make_headers(token))

def do_delete_video(token, video_id):
    return requests.delete(f"{BASE_URL}/api/videos/{video_id}",
                           headers=make_headers(token))

def do_process_captions(token, video_id):
    return requests.post(f"{BASE_URL}/api/videos/{video_id}/process-captions",
                         headers=make_headers(token))

def do_get_captions(token, video_id):
    return requests.get(f"{BASE_URL}/api/captions",
                        params={"videoId": video_id},
                        headers=make_headers(token))

def poll_status(token, video_id, target="completed", timeout=90, interval=3):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = do_get_video(token, video_id)
        if r.status_code == 200 and r.json().get("status") == target:
            return r.json()
        time.sleep(interval)
    raise TimeoutError(f"Video {video_id} never reached '{target}'")


# ── Session-level token ───────────────────────────────────────────────────────
@pytest.fixture(scope="session")
def token():
    r = do_auth()
    assert r.status_code in (200, 201), f"Auth failed: {r.status_code} {r.text}"
    data = r.json()
    t = data.get("token") or data.get("accessToken") or data.get("access_token")
    assert t, f"No token in response: {data}"
    return t


@pytest.fixture
def video(token):
    """Create a video, yield it, then delete it."""
    r = do_create_video(token)
    assert r.status_code in (200, 201), f"Could not create video: {r.text}"
    v = r.json()
    vid_id = str(v.get("id") or v.get("videoId"))
    yield v
    do_delete_video(token, vid_id)


def vid_id(v):
    return str(v.get("id") or v.get("videoId"))


# ════════════════════════════════════════════════════════════════════════════
# HAPPY PATH
# ════════════════════════════════════════════════════════════════════════════

class TestLifecycle:

    def test_auth_returns_token(self, token):
        assert len(token) > 5

    def test_create_video_returns_id(self, token):
        r = do_create_video(token)
        assert r.status_code in (200, 201)
        v = r.json()
        assert v.get("id") or v.get("videoId")
        do_delete_video(token, vid_id(v))

    def test_get_video_after_create(self, token, video):
        r = do_get_video(token, vid_id(video))
        assert r.status_code == 200
        assert str(r.json().get("id") or r.json().get("videoId")) == vid_id(video)

    def test_list_videos_includes_created(self, token, video):
        r = do_list_videos(token)
        assert r.status_code == 200
        videos = r.json()
        if isinstance(videos, dict):
            videos = videos.get("videos") or videos.get("data") or []
        ids = [str(v.get("id") or v.get("videoId")) for v in videos]
        assert vid_id(video) in ids

    def test_process_captions_accepted(self, token, video):
        r = do_process_captions(token, vid_id(video))
        assert r.status_code in (200, 202), f"Got {r.status_code}: {r.text}"

    def test_caption_processing_completes(self, token, video):
        do_process_captions(token, vid_id(video))
        final = poll_status(token, vid_id(video), target="completed")
        assert final["status"] == "completed"

    def test_captions_content_non_empty(self, token, video):
        do_process_captions(token, vid_id(video))
        poll_status(token, vid_id(video), target="completed")
        r = do_get_captions(token, vid_id(video))
        assert r.status_code == 200
        data = r.json()
        text = data.get("captions") or data.get("text") or data.get("content") or ""
        assert len(text.strip()) > 0

    def test_delete_removes_video(self, token):
        r = do_create_video(token)
        v = r.json(); i = vid_id(v)
        del_r = do_delete_video(token, i)
        assert del_r.status_code in (200, 204)
        get_r = do_get_video(token, i)
        assert get_r.status_code == 404, f"Deleted video still returns {get_r.status_code}"

    def test_list_limit_param(self, token):
        r = do_list_videos(token, limit=1)
        assert r.status_code == 200
        videos = r.json()
        if isinstance(videos, dict):
            videos = videos.get("videos") or videos.get("data") or []
        assert len(videos) <= 1


# ════════════════════════════════════════════════════════════════════════════
# BUG HUNTING
# ════════════════════════════════════════════════════════════════════════════

class TestBrokenAuth:
    """BUG-01: Broken Authentication"""

    def test_empty_credentials_rejected(self):
        r = do_auth("", "")
        assert r.status_code not in (200, 201), \
            f"[BUG-01a] Empty creds accepted! {r.text}"

    def test_missing_password_rejected(self):
        r = requests.post(f"{BASE_URL}/api/auth",
                          json={"username": VALID_USER},
                          headers=make_headers())
        assert r.status_code not in (200, 201), \
            f"[BUG-01b] Missing password accepted! {r.text}"

    def test_wrong_password_rejected(self):
        r = do_auth(VALID_USER, "TOTALLY_WRONG_PASSWORD")
        assert r.status_code == 401, \
            f"[BUG-01c] Wrong password returned {r.status_code}: {r.text}"

    def test_sql_injection_rejected(self):
        r = do_auth("' OR '1'='1", "anything")
        assert r.status_code not in (200, 201), \
            f"[BUG-01d] SQL injection accepted! {r.text}"


class TestMissingAuthGuard:
    """BUG-02: Endpoints work without any token"""

    def test_list_videos_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/videos",
                         headers=make_headers(token=None))
        assert r.status_code == 401, \
            f"[BUG-02a] No-token list returned {r.status_code}"

    def test_create_video_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/videos",
                          json=VALID_VIDEO,
                          headers=make_headers(token=None))
        assert r.status_code == 401, \
            f"[BUG-02b] No-token create returned {r.status_code}"

    def test_get_video_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/videos/1",
                         headers=make_headers(token=None))
        assert r.status_code in (401, 404), \
            f"[BUG-02c] No-token get returned {r.status_code}"


class TestWeakTokenValidation:
    """BUG-03: Garbage tokens are accepted"""

    def test_random_token_rejected(self):
        r = requests.get(f"{BASE_URL}/api/videos",
                         headers=make_headers("fake_garbage_token_xyz"))
        assert r.status_code == 401, \
            f"[BUG-03a] Garbage token accepted! {r.status_code}"

    def test_empty_bearer_rejected(self):
        r = requests.get(f"{BASE_URL}/api/videos",
                         headers={**make_headers(), "Authorization": "Bearer "})
        assert r.status_code == 401, \
            f"[BUG-03b] Empty bearer accepted! {r.status_code}"

    def test_wrong_scheme_rejected(self):
        r = requests.get(f"{BASE_URL}/api/videos",
                         headers={**make_headers(), "Authorization": "Basic dXNlcjpwYXNz"})
        assert r.status_code == 401, \
            f"[BUG-03c] Basic auth scheme accepted! {r.status_code}"


class TestGhostJob:
    """BUG-04: process-captions works on non-existent video"""

    def test_process_nonexistent_returns_404(self, token):
        r = do_process_captions(token, "nonexistent-video-99999")
        assert r.status_code == 404, \
            f"[BUG-04a] Ghost job accepted! {r.status_code}: {r.text}"

    def test_get_captions_nonexistent_returns_404(self, token):
        r = do_get_captions(token, "nonexistent-video-99999")
        assert r.status_code == 404, \
            f"[BUG-04b] Got captions for ghost video! {r.status_code}"


class TestSoftDeleteLeak:
    """BUG-05: Deleted videos are still accessible"""

    def test_deleted_video_returns_404(self, token):
        r = do_create_video(token)
        i = vid_id(r.json())
        do_delete_video(token, i)
        get_r = do_get_video(token, i)
        assert get_r.status_code == 404, \
            f"[BUG-05a] Deleted video GET returned {get_r.status_code}"

    def test_deleted_video_not_in_list(self, token):
        r = do_create_video(token)
        i = vid_id(r.json())
        do_delete_video(token, i)
        list_r = do_list_videos(token)
        videos = list_r.json()
        if isinstance(videos, dict):
            videos = videos.get("videos") or videos.get("data") or []
        ids = [str(v.get("id") or v.get("videoId")) for v in videos]
        assert i not in ids, f"[BUG-05b] Deleted video {i} still in list!"

    def test_double_delete_returns_404(self, token):
        r = do_create_video(token)
        i = vid_id(r.json())
        do_delete_video(token, i)
        r2 = do_delete_video(token, i)
        assert r2.status_code == 404, \
            f"[BUG-05c] Second delete returned {r2.status_code} not 404"


class TestInputSanitisation:
    """BUG-06: Malicious input crashes the server"""

    @pytest.mark.parametrize("bad_title", [
        "'; DROP TABLE videos; --",
        "<script>alert('xss')</script>",
        "A" * 5000,
        "../../../etc/passwd",
    ])
    def test_malicious_title_does_not_crash(self, token, bad_title):
        r = do_create_video(token, {**VALID_VIDEO, "title": bad_title})
        assert r.status_code != 500, \
            f"[BUG-06] Server crashed on: {repr(bad_title[:50])}"
        if r.status_code in (200, 201):
            do_delete_video(token, vid_id(r.json()))


class TestIDOR:
    """BUG-07: Insecure Direct Object Reference"""

    def test_attacker_cannot_delete_your_video(self, token, video):
        attacker_headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Candidate-ID": "attacker-000",   # different candidate
        }
        r = requests.delete(f"{BASE_URL}/api/videos/{vid_id(video)}",
                            headers=attacker_headers)
        assert r.status_code in (403, 404), \
            f"[BUG-07] IDOR! Attacker deleted your video. Status: {r.status_code}"

    def test_attacker_cannot_read_your_video(self, token, video):
        attacker_headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "X-Candidate-ID": "attacker-000",
        }
        r = requests.get(f"{BASE_URL}/api/videos/{vid_id(video)}",
                         headers=attacker_headers)
        assert r.status_code in (403, 404), \
            f"[BUG-07b] IDOR! Attacker read your video. Status: {r.status_code}"


class TestEdgeCases:
    """Validation and boundary checks"""

    def test_missing_title_rejected(self, token):
        r = do_create_video(token, {"url": "https://example.com/v.mp4", "duration": 10})
        assert r.status_code == 400, f"Missing title accepted: {r.status_code}"

    def test_missing_url_rejected(self, token):
        r = do_create_video(token, {"title": "No URL", "duration": 10})
        assert r.status_code == 400, f"Missing url accepted: {r.status_code}"

    def test_empty_body_rejected(self, token):
        r = do_create_video(token, {})
        assert r.status_code == 400, f"Empty body accepted: {r.status_code}"

    def test_nonexistent_video_returns_404(self, token):
        r = do_get_video(token, "does-not-exist-xyz")
        assert r.status_code == 404

    def test_double_caption_trigger_is_safe(self, token, video):
        r1 = do_process_captions(token, vid_id(video))
        r2 = do_process_captions(token, vid_id(video))
        assert r1.status_code in (200, 202)
        assert r2.status_code in (200, 202, 409), \
            f"Second trigger returned unexpected {r2.status_code}"