# SignSetu Video Caption Pipeline — QA Test Suite

**Candidate:** Sujaya  
**Stack:** Python 3 · pytest · requests

---

## Setup & Run

```bash
pip install -r requirements.txt
pytest main.py -v
```

> Note: Each run uses a auto-generated unique `X-Candidate-ID` via timestamp,
> so no manual changes are needed between runs.

---

## Testing Strategy

### How I structured the suite

The suite is one self-contained file (`main.py`) with 6 test classes:

| Class                     | Purpose                                                 |
| ------------------------- | ------------------------------------------------------- |
| `TestLifecycle`           | Happy-path end-to-end: auth → create → process → delete |
| `TestBrokenAuth`          | Attack the login endpoint                               |
| `TestMissingAuthGuard`    | Hit endpoints with no token                             |
| `TestWeakTokenValidation` | Send garbage/empty tokens                               |
| `TestGhostJob`            | Trigger captions on non-existent videos                 |
| `TestSoftDeleteLeak`      | Verify deletes actually remove records                  |
| `TestInputSanitisation`   | Send malicious input in video title                     |
| `TestIDOR`                | Impersonate another candidate to access their videos    |
| `TestEdgeCases`           | Missing fields, empty body, boundary checks             |

### How I handled async caption processing

`process-captions` is asynchronous. After triggering it, the suite polls
`GET /api/videos/{id}` every 3 seconds until status becomes `"completed"`,
with a 180 second timeout. If it times out, the test fails with a clear message.

---

## Bugs Found

### 🔴 Critical

**BUG-01 — Missing Authentication Guard**  
`GET /api/videos` and `POST /api/videos` return 200/201 with no Authorization
header at all. Unauthenticated users can list and create videos freely.  
_Confirmed by:_ `test_list_videos_requires_auth`, `test_create_video_requires_auth`

---

**BUG-02 — Token Not Validated**  
Any string in the `Authorization: Bearer` header is accepted. A fake token
like `"fake_garbage_token_xyz"`, an empty bearer `"Bearer "`, and even
`Basic` auth scheme all return 200. The server never verifies the token.  
_Confirmed by:_ `test_random_token_rejected`, `test_empty_bearer_rejected`,
`test_wrong_scheme_rejected`

---

**BUG-03 — IDOR (Insecure Direct Object Reference)**  
A request with a different `X-Candidate-ID` can delete another candidate's
video and receives 204 (success). No ownership check is performed.  
_Confirmed by:_ `test_attacker_cannot_delete_your_video`

---

**BUG-04 — No Input Validation on Video Creation**  
`POST /api/videos` accepts and creates a video record even when required
fields (`title`, `url`) are missing or when an empty `{}` body is sent.
All return 201.  
_Confirmed by:_ `test_missing_title_rejected`, `test_missing_url_rejected`,
`test_empty_body_rejected`

---

**BUG-05 — Soft Delete Leak**  
`DELETE /api/videos/{id}` returns 204 twice when called on the same video.
The second delete should return 404 since the resource no longer exists.
This indicates the record is not fully removed from the data store.  
_Confirmed by:_ `test_double_delete_returns_404`

---

**BUG-06 — Ghost Captions**  
`GET /api/captions?videoId=nonexistent` returns 200 instead of 404.
The API returns a response for a video that does not exist.  
_Confirmed by:_ `test_get_captions_nonexistent_returns_404`

---

### Observations

- Caption processing never reached `"completed"` status within 90 seconds
  in multiple test runs, suggesting the async job pipeline may be broken
  or extremely slow in the sandbox environment.
- `DELETE` on a resource returns 401 on subsequent `GET`, rather than 404.
  The resource appears to become inaccessible but not truly removed.
