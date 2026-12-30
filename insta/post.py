"""하트루믹스 인스타 카드뉴스 자동 게시.

schedule.json(한국 시간)에서 시간이 된 카드를 한 번에 1개만 올리고 posted.json에 기록한다.
config.json의 username과 토큰의 계정이 다르면 아무것도 올리지 않는다.
MODE=check: 게시하지 않고 연결만 확인.  비밀 값: IG_TOKEN
"""
import json, os, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
KST = timezone(timedelta(hours=9))
IMG = "https://raw.githubusercontent.com/heartlugames/heartlugames.github.io/main/insta/cards/"
MAX_WAIT = 65 * 60      # 예약 시각 전에 실행되면 이만큼까지 기다림
MAX_LATE = 20 * 3600    # 이보다 늦으면 올리지 않음 (오래된 카드가 몰아서 올라가는 것 방지)


def log(m):
    print(f"[{datetime.now(KST):%Y-%m-%d %H:%M}] {m}", flush=True)


def load(n):
    with open(os.path.join(HERE, n), encoding="utf-8") as f:
        return json.load(f)


def http(method, url, **kw):
    q = urllib.parse.urlencode(kw)
    req = urllib.request.Request(url + ("?" + q if method == "GET" else ""),
                                 data=None if method == "GET" else q.encode(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"API 오류 {e.code}: {e.read().decode('utf-8', 'replace')}") from None


def account(token):
    """토큰 종류에 맞는 주소와 계정 번호. 이름이 config와 같을 때만 돌려준다."""
    want = load("config.json")["username"].lower().lstrip("@")
    if not want:
        raise RuntimeError("config.json에 인스타 아이디가 없습니다.")
    if token.startswith("IG"):      # 인스타그램 로그인 토큰
        base = "https://graph.instagram.com/v23.0"
        me = http("GET", base + "/me", fields="user_id,username", access_token=token)
        found = [(me["user_id"], me["username"])]
    else:                           # 통합 로그인(시스템 사용자) 토큰
        base = "https://graph.facebook.com/v23.0"
        r = http("GET", base + "/me/assigned_instagram_accounts", fields="id,username", access_token=token)
        found = [(a["id"], a.get("username", "")) for a in r.get("data", [])]
    for i, n in found:
        if n.lower() == want:
            return base, i, n
    raise RuntimeError(f"토큰의 계정이 {want}이 아닙니다: {[n for _, n in found]}")


def wait_ready(base, token, cid):
    for _ in range(40):
        s = http("GET", f"{base}/{cid}", fields="status_code,status", access_token=token)
        if s.get("status_code") == "FINISHED":
            return
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"준비 실패: {s}")
        time.sleep(5)
    raise RuntimeError("준비 시간 초과")


def publish(base, ig, token, card):
    kids = []
    for n in card["images"]:
        c = http("POST", f"{base}/{ig}/media", image_url=IMG + n, is_carousel_item="true", access_token=token)["id"]
        wait_ready(base, token, c)
        kids.append(c)
    c = http("POST", f"{base}/{ig}/media", media_type="CAROUSEL", children=",".join(kids),
             caption=card["caption"], access_token=token)["id"]
    wait_ready(base, token, c)
    return http("POST", f"{base}/{ig}/media_publish", creation_id=c, access_token=token)["id"]


def pick(cards, posted, now):
    """(카드, 기다릴 초). 올릴 것이 없으면 (None, 0)"""
    done = {p["id"] for p in posted}
    for c in sorted(cards, key=lambda c: c["time"]):
        left = (datetime.strptime(c["time"], "%Y-%m-%d %H:%M").replace(tzinfo=KST) - now).total_seconds()
        if c.get("hold") or c["id"] in done or left < -MAX_LATE:
            continue
        return (c, max(0, left)) if left <= MAX_WAIT else (None, 0)
    return None, 0


def main():
    token = os.environ.get("IG_TOKEN", "").strip()
    check = os.environ.get("MODE") == "check"
    posted = load("posted.json")
    card, wait = pick(load("schedule.json"), posted, datetime.now(KST))
    if not check and not card:
        return log("지금 올릴 카드가 없습니다.")
    if not token:
        raise RuntimeError("IG_TOKEN이 없습니다.")
    base, ig, name = account(token)
    log(f"연결 확인: {name}")
    if check:
        r = http("GET", f"{base}/{ig}/content_publishing_limit", fields="quota_usage", access_token=token)
        m = http("GET", f"{base}/{ig}/media", fields="media_type,timestamp,permalink", limit="5", access_token=token)
        for x in m.get("data", []):
            log(f"최근 게시물: {x.get('media_type')} {x.get('timestamp')} {x.get('permalink')}")
        return log(f"게시 한도 확인: {r.get('data')} (게시하지 않음)")
    log(f"{card['id']} {card['time']} 게시까지 {wait / 60:.0f}분 기다림")
    time.sleep(wait)
    recent = http("GET", f"{base}/{ig}/media", fields="id,caption,media_type", limit="25", access_token=token).get("data", [])
    same = [m["id"] for m in recent if m.get("media_type") == "CAROUSEL_ALBUM"
            and "".join((m.get("caption") or "").split()) == "".join(card["caption"].split())]
    if same:
        log(f"{card['id']} 같은 카드가 이미 올라가 있어 건너뜀")
    pid = same[0] if same else publish(base, ig, token, card)
    posted.append({"id": card["id"], "at": f"{datetime.now(KST):%Y-%m-%d %H:%M}", "post": pid})
    with open(os.path.join(HERE, "posted.json"), "w", encoding="utf-8") as f:
        json.dump(posted, f, ensure_ascii=False, indent=1)
    log(f"{card['id']} 완료")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        log(str(e))
        sys.exit(1)
