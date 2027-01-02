"""A pretend TV provider and a pretend Pi, with made-up channels, for checking the app. Run it, then point the app at ports 8090 and 8091."""
import base64
import json
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

STARTED = int(time.time()) // 1800 * 1800  # the first show began then, and lasts long enough that a check never runs past its end
MEDIA = Path(__file__).parent / "media"
USER, PASSWORD = "pretenduser", "pretendpass"
watching, most, cut, fault, lock = 0, 0, False, "", threading.Lock()
CLOCK = 5 * 3600  # this provider's own clock is five hours ahead, and its addresses for past programmes go by it
asked = []  # the past programmes that were asked for: how many minutes, and from when

PAGE = """<!doctype html><meta name="viewport" content="width=device-width"><style>
body{margin:0;background:#10302f;color:#fff4e0;font:4vh sans-serif;overflow:hidden}
#main{position:fixed;left:0;top:12vh;right:25vw;bottom:9vh;background:#7a5a9a}
h1{margin:0;text-align:center;line-height:12vh;font-size:7vh}aside{position:fixed;right:0;width:23vw;top:14vh}
footer{position:fixed;bottom:0;line-height:9vh;left:2vw}</style>
<h1>Pretend Pi screen</h1><div id="main">Photos go here</div><aside>Everyone's home</aside><div id="notice" class="line door" hidden style="position:fixed;inset:0;background:#fff4e0;color:#10302f"><b>Someone is at the door</b></div><canvas id="door" hidden width="16" height="9" style="position:fixed;inset:0"></canvas><p id="gold" data-over hidden style="position:fixed;margin:0;left:0;right:0;top:0;height:8vh;background:#f2b632;color:#10302f">Dinner’s ready</p><footer>Pretend news</footer>
<script>var state={mode:'day',music:'on'},heard=[];function say(w){heard.push(w);fetch('/said?'+w)}
addEventListener('keydown',e=>e.key==='Enter'&&say('press'));function drawMusic(m){say('music-'+m)}function drawLive(l){say('live-'+l)}function drawMain(){say('main')}function stayAwake(){say('awake')}
let ring=null;state.door=null;const camera=document.getElementById('door'),paint=camera.getContext('2d');paint.fillStyle='#e0c020';paint.fillRect(0,0,16,9)
function drawDoor(d){camera.hidden=!d;say('door-'+!!d)}
const last=document.body.appendChild(document.createElement('div'));last.hidden=true;last.textContent='59';last.style='position:fixed;inset:0;background:#f2b632;color:#10302f;font-size:10vh;text-align:center'; // the last minute, over everything
const clock={offset:0,now:()=>Date.now()+5000}; // the Pi's clock is five seconds ahead of the TV's
let known=false,count=0,news=null,todo=[]; // the line to the app, as the real page has it in stick.js
const oHome={trade(list,had){for(const m of list||[]){if(m.app)known=true;fetch('/heard?'+encodeURIComponent(JSON.stringify(m)))}const next=todo;todo=[];return{todo:next,count,hello:!known,...(had===count?{}:{told:news||{}})}}}
setInterval(async()=>{const o=await(await fetch('/orders')).json();todo.push(...o.todo);if(o.told&&JSON.stringify(o.told)!==JSON.stringify(news)){news=o.told;count++}document.getElementById('gold').hidden=!o.gold;last.hidden=!o.phase;o.phase?document.body.dataset.phase=o.phase:delete document.body.dataset.phase},700)
setInterval(async()=>{const now=await(await fetch('/door')).text()=='yes';if(now===ring)return;ring=now;const n=document.getElementById('notice');n.hidden=!now;n.dataset.id=now?String(Date.now()):'';state.door=now?{id:1}:null;drawDoor(state.door)},700)</script>"""
said, heard, orders = [], [], {"todo": [], "told": None, "gold": False, "phase": ""}


def face(at, form="%Y-%m-%d %H:%M:%S"):
    return time.strftime(form, time.gmtime(at + CLOCK))


def wrap(words):
    return base64.b64encode(words.encode()).decode()


class Site(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def give(self, body, kind="application/json", code=200, **headers):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(body)), **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)


class Pi(Site):
    door = "no"
    off = False

    def do_GET(self):
        where = urlparse(self.path)
        if where.path in ("/off", "/on"):  # a Pi that has stopped working
            Pi.off = where.path == "/off"
            return self.give("ok")
        if where.path == "/tv":
            return self.give(PAGE, "text/html") if not Pi.off else self.give("", code=503)
        if where.path in ("/door", "/ring", "/unring"):  # a pretend doorbell
            Pi.door = {"/ring": "yes", "/unring": "no"}.get(where.path, Pi.door)
            return self.give(Pi.door)
        if where.path == "/download/version.txt":  # the download page: first what the app has, then a newer one
            return self.give(orders.get("newest", "0.32.2"))
        if where.path == "/download/sully.apk":
            return self.give((MEDIA / "newer.apk").read_bytes(), "application/vnd.android.package-archive")
        if where.path == "/poster.png":
            return self.give((MEDIA / "poster.png").read_bytes(), "image/png")
        if where.path == "/heard":  # what the app told the Pi
            heard.append(json.loads(unquote(where.query)))
            return self.give("ok")
        if where.path == "/orders":
            now = json.dumps(orders)
            orders["todo"] = []
            return self.give(now)
        if where.path == "/order":  # what the check wants the Pi to tell the app
            orders.update(json.loads(unquote(where.query)))
            return self.give("ok")
        if where.path == "/said":
            said.append(where.query)
            return self.give("ok")
        if where.path == "/report":
            return self.give(json.dumps({"most": most, "watching": watching, "said": said, "heard": heard, "asked": asked, "past": face(STARTED - 3600, "%Y-%m-%d:%H-%M"), "past1": face(STARTED - 3540, "%Y-%m-%d:%H-%M")}))
        if where.path == "/fault":  # how the pretend provider lets people down: drop, hang or nothing
            global fault
            fault = where.query
            return self.give("ok")
        if where.path == "/cut":  # drops everyone's channel, as a provider might
            global cut
            cut = True
            time.sleep(1.5)
            cut = False
            return self.give("ok")
        self.give("", code=404)


class Provider(Site):
    def do_GET(self):
        where, ask = urlparse(self.path), {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if where.path == "/player_api.php":
            if (ask.get("username"), ask.get("password")) != (USER, PASSWORD):
                return self.give(json.dumps({"user_info": {"auth": 0}}))
            if fault == "lists":  # it's down altogether
                return self.give("", code=503)
            action = ask.get("action")
            answers = {
                None: {"user_info": {"auth": 1, "status": "Active", "max_connections": "4", "active_cons": "1", "is_trial": "0", "exp_date": str(int(time.time()) + 10 * 86400)}},
                "get_live_categories": [{"category_id": "1", "category_name": "Pretend channels"}],
                "get_live_streams": [{"stream_id": 11, "name": "Pretend One", "category_id": "1", "tv_archive": 1, "tv_archive_duration": "3"}, {"stream_id": 12, "name": "Pretend Two", "category_id": "1"}, {"stream_id": 13, "name": "Broken channel", "category_id": "1"}],
                "get_vod_categories": [{"category_id": "5", "category_name": "Pretend films"}],
                "get_vod_streams": [{"stream_id": 51, "name": "A Pretend Film", "category_id": "5", "container_extension": "mkv", "stream_icon": "http://10.0.2.2:8091/poster.png"}],
                "get_vod_info": {"info": {"plot": "Nothing happens, in blue.", "rating": "7.4", "cast": "Pretend Star, Other Star", "youtube_trailer": "pretendid-1", "duration_secs": 150}, "movie_data": {"container_extension": "mkv"}},
                "get_series_categories": [{"category_id": "7", "category_name": "Pretend series"}],
                "get_series": [{"series_id": 71, "name": "A Pretend Series", "category_id": "7", "cover": "", "plot": "It goes on."}],
                "get_series_info": {"info": {}, "episodes": {"1": [{"id": "711", "episode_num": 1, "title": "A Pretend Series - S01E01 - The First", "container_extension": "mkv", "info": {"duration_secs": 150}},
                                                                 {"id": "712", "episode_num": 2, "title": "", "container_extension": "mkv", "info": []}]}},
                "get_simple_data_table": {"epg_listings": [{"title": wrap(f"{name} show"), "description": wrap("It was on."), "start": face(start), "end": face(start + 3600), "start_timestamp": str(start), "stop_timestamp": str(start + 3600), "now_playing": 0, "has_archive": kept}
                                                           for name, start, kept in (("Lost", STARTED - 7200, 0), ("Past", STARTED - 3600, 1))]},
                "get_short_epg": {"epg_listings": [{"title": wrap(f"{name} show"), "description": wrap("It’s on."), "start_timestamp": str(start), "stop_timestamp": str(start + 5400)}
                                                   for name, start in (("Early", STARTED), ("Later", STARTED + 5400))]},
            }
            return self.give(json.dumps(answers[action]))
        parts = where.path.strip("/").split("/")
        if parts[0] in ("live", "movie", "series", "timeshift") and parts[1:3] != [USER, PASSWORD]:
            return self.give("", code=403)
        if parts[0] == "live" and fault == "hang":
            time.sleep(60)
        if parts[0] == "live" and fault:
            return self.hang_up()
        if parts[0] == "live" and parts[3] in ("11.ts", "12.ts"):  # real providers send you on to another address
            return self.give("", code=302, Location=f"/stream/{parts[3]}")
        if parts[0] == "timeshift":  # as it comes from most: no length, and no way to move through it
            asked.append(parts[3:5])
            return self.live(MEDIA / "past.ts") if parts[5] == "11.ts" else self.give("", code=404)
        if parts[0] == "stream":
            return self.live(MEDIA / parts[1])
        if parts[0] in ("movie", "series") and parts[3] in ("51.mkv", "711.mkv", "712.mkv"):
            return self.film((MEDIA / "film.mkv").read_bytes())
        self.give("", code=404)

    def hang_up(self):
        """Ends the connection as a lost one would, with no answer."""
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        self.close_connection = True
        self.connection.close()

    def film(self, data):
        start, end = 0, len(data) - 1
        asked = self.headers.get("Range")
        if asked:
            a, b = asked.removeprefix("bytes=").split("-")
            start, end = int(a), int(b) if b else end
        self.give(data[start:end + 1], "video/x-matroska", 206 if asked else 200, Accept_Ranges="bytes", Content_Range=f"bytes {start}-{end}/{len(data)}")

    def live(self, file):
        global watching
        with lock:
            watching += 1
        feed = subprocess.Popen(["ffmpeg", "-v", "quiet", "-re", "-stream_loop", "-1", "-i", str(file), "-c", "copy", "-f", "mpegts", "-"], stdout=subprocess.PIPE)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Connection", "close")
            self.end_headers()
            while not cut and (some := feed.stdout.read1(65536)):
                while fault == "hang":
                    time.sleep(.2)
                if fault == "drop":
                    return self.hang_up()
                self.wfile.write(some)
        except OSError:
            pass
        finally:
            feed.kill()
            self.close_connection = True
            with lock:
                watching -= 1


def keep_count():
    """Remembers the most watching at once. Two for under a second is only the last channel hanging up, so it doesn't count."""
    global most
    before = [0] * 10
    while True:
        time.sleep(.1)
        before = before[1:] + [watching]
        most = max(most, min(before))


def make_media():
    MEDIA.mkdir(exist_ok=True)
    for name, colour, form in (("11.ts", "0xC01818", "mpegts"), ("12.ts", "0x18A030", "mpegts")):
        if not (MEDIA / name).exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=1280x720:r=25:d=40", "-f", "lavfi", "-i", "sine=frequency=300:duration=40",
                            "-vf", "drawbox=x=mod(t*200\\,1280):y=600:w=60:h=60:color=white:t=fill", "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-shortest", "-f", form, str(MEDIA / name)], check=True)

    if not (MEDIA / "past.ts").exists():  # blue, with black bars all the way round
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x1838C0:s=1280x720:r=25:d=40", "-f", "lavfi", "-i", "sine=frequency=300:duration=40",
                        "-vf", "drawbox=x=0:y=0:w=1280:h=72:color=black:t=fill,drawbox=x=0:y=648:w=1280:h=72:color=black:t=fill,drawbox=x=0:y=0:w=128:h=720:color=black:t=fill,drawbox=x=1152:y=0:w=128:h=720:color=black:t=fill",
                        "-c:v", "libx264", "-preset", "veryfast", "-g", "25", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "-f", "mpegts", str(MEDIA / "past.ts")], check=True)

    if not (MEDIA / "film.mkv").exists():  # with two lots of sound, and subtitles
        (MEDIA / "film.srt").write_text("".join(f"{k + 1}\n00:{k * 3 // 60:02}:{k * 3 % 60:02},000 --> 00:{k * 3 // 60:02}:{k * 3 % 60 + 2:02},900\nPretend subtitles\n\n" for k in range(50)))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x1838C0:s=1280x720:r=25:d=150", "-f", "lavfi", "-i", "sine=frequency=300:duration=150",
                        "-f", "lavfi", "-i", "sine=frequency=500:duration=150", "-i", str(MEDIA / "film.srt"), "-map", "0", "-map", "1", "-map", "2", "-map", "3",
                        "-c:v", "libx264", "-preset", "veryfast", "-g", "50", "-pix_fmt", "yuv420p", "-c:a", "aac", "-c:s", "srt", "-disposition:s:0", "0",
                        "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=fre", "-metadata:s:s:0", "language=eng", str(MEDIA / "film.mkv")], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xD08020:s=1000x1500", "-frames:v", "1", str(MEDIA / "poster.png")], check=True)


if __name__ == "__main__":
    make_media()
    if "--media" not in sys.argv:
        threading.Thread(target=keep_count, daemon=True).start()
        threading.Thread(target=ThreadingHTTPServer(("", 8091), Pi).serve_forever, daemon=True).start()
        ThreadingHTTPServer(("", 8090), Provider).serve_forever()
