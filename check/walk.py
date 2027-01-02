"""Uses the app on a pretend TV the way a person with a remote would, and leaves pictures in check/pictures."""
import base64
import json
import re
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

import websocket
from PIL import Image

HERE = Path(__file__).parent
PICTURES = HERE / "pictures"
PICTURES.mkdir(exist_ok=True)
MENU, BACK, SELECT, UP, DOWN, LEFT, RIGHT, TAB, HOME, PLAY, FORWARD, SLEEP, WAKE = 82, 4, 23, 19, 20, 21, 22, 61, 3, 85, 90, 223, 224
RED, GREEN, BLUE = (192, 24, 24), (24, 160, 48), (24, 56, 192)
wrong = []


def adb(*words, raw=False):
    out = subprocess.run(["adb", *words], capture_output=True, timeout=120).stdout
    return out if raw else out.decode(errors="replace")


def press(*keys):
    for key in keys:
        adb("shell", "input", "keyevent", str(key))
        time.sleep(.5)


def typed(words):
    adb("shell", "input", "text", words)
    time.sleep(.5)


def look(name):
    file = PICTURES / f"{name}.png"
    file.write_bytes(adb("exec-out", "screencap", "-p", raw=True))
    return Image.open(file).convert("RGB")


def near(a, b):
    return all(abs(x - y) < 45 for x, y in zip(a, b))


def expect(ok, what):
    print("ok  " if ok else "BAD ", what, flush=True)
    if not ok:
        wrong.append(what)


def until(name, where, colour, seconds=40):
    """Waits for a colour at a place, given as parts of the screen."""
    end = time.time() + seconds
    while True:
        picture = look(name)
        got = picture.getpixel((int(where[0] * picture.width), int(where[1] * picture.height)))
        if near(got, colour) or time.time() > end:
            expect(near(got, colour), f"{name}: {got} at {where}, wanted {colour}")
            return
        time.sleep(1)


def report():
    return json.load(urllib.request.urlopen("http://localhost:8091/report"))


def page(ask):
    """Asks the app's own screens something, through the door that only a copy made for checking leaves open."""
    global line
    for _ in range(3):
        try:
            if not line:
                pid = adb("shell", "pidof", "tv.sully").strip()
                adb("forward", "tcp:9222", f"localabstract:webview_devtools_remote_{pid}")
                found = json.load(urllib.request.urlopen("http://localhost:9222/json", timeout=10))
                line = websocket.create_connection(next(p for p in found if "sully.invalid" in p["url"])["webSocketDebuggerUrl"], timeout=15, suppress_origin=True)
            line.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": ask, "returnByValue": True}}))
            while "id" not in (answer := json.loads(line.recv())):
                pass
            return answer["result"]["result"].get("value")
        except Exception as error:
            print("     asking again:", type(error).__name__, error, flush=True)
            line = None
            time.sleep(2)
    return ""


line = None


def words():
    """Everything Sully's own screens say right now."""
    return page("[...document.querySelectorAll('#nav,#home,#back,#page,#strip,#card,#note,#year')].filter(e => !e.hidden).map(e => e.innerText).join('\\n')") or ""


def sees(what, why, seconds=20):
    end = time.time() + seconds
    while what not in (got := words()):
        if time.time() > end:
            look("missing-" + re.sub(r"\W+", "-", what))
            return expect(False, f"{why}: no “{what}” in {got[:300]!r}")
        time.sleep(1)
    expect(True, why)


def choose(what, seconds=25):
    """Goes down the list to a line and presses select."""
    end = time.time() + seconds
    while time.time() < end:
        at = page("(() => { const all = [...document.querySelectorAll('#page .line:not(.head),#page .set')], here = all.findIndex(e => e.classList.contains('on') || e.classList.contains('at')), to = all.findIndex(e => e.innerText.includes(%s)); return here < 0 ? null : to < 0 ? 'on' : to - here; })()" % json.dumps(what))
        if at == "on":  # further down than the lines on the screen
            press(DOWN)
        elif at is not None and at != "":
            press(*[DOWN if at > 0 else UP] * abs(at), SELECT)
            return
        time.sleep(1)
    look("no-line")
    expect(False, f"no line called {what}: {words()[:300]!r}")
    raise SystemExit("Lost the way, so the rest would mean nothing")


def pick(what, seconds=25):
    """The same for subtitles and sound, where the lists are side by side."""
    end = time.time() + seconds
    while time.time() < end:
        at = page("(() => { const cols = [...document.querySelectorAll('#page .cols > div')].map(c => [...c.querySelectorAll('.line')]), find = f => { for (const [c, all] of cols.entries()) { const i = all.findIndex(f); if (i >= 0) return [c, i]; } }; const here = find(e => e.classList.contains('on')), to = find(e => e.innerText.includes(%s)); return here && to ? [to[0] - here[0], to[1] - here[1]] : null; })()" % json.dumps(what))
        if at == [0, 0]:
            return press(SELECT)
        if at and at[0]:
            press(RIGHT if at[0] > 0 else LEFT)
        elif at:
            press(*[DOWN if at[1] > 0 else UP] * abs(at[1]))
        else:
            time.sleep(1)
    look("no-line")
    expect(False, f"no choice called {what}: {words()[:300]!r}")
    raise SystemExit("Lost the way, so the rest would mean nothing")


HOME_BARE = "!document.getElementById('home').hidden && document.getElementById('page').hidden && !document.querySelector('#home .hole')"


def home():
    """Back, until there's only Home, with nothing on."""
    for _ in range(9):
        if page(HOME_BARE):
            return
        press(BACK)
        time.sleep(.7)


def go(what, kind, seconds=20):
    """Moves along the tabs or the buttons to one of them."""
    end = time.time() + seconds
    while time.time() < end:
        at = page("(() => { const all = [...document.querySelectorAll('%s')], here = all.findIndex(e => e.classList.contains('at')), to = all.findIndex(e => e.innerText.trim().includes(%s)); return to < 0 || here < 0 ? null : to - here; })()" % (kind, json.dumps(what)))
        if at == 0:
            return
        if at not in (None, ""):
            press(*[RIGHT if at > 0 else LEFT] * abs(at))
        time.sleep(.5)
    look("no-place")
    expect(False, f"{what} isn't there: {words()[:300]!r}")
    raise SystemExit("Lost the way, so the rest would mean nothing")


def tab(what):
    """One of the tabs along the top, from Home."""
    home()
    press(UP, UP, UP)
    go(what, "#nav .nt")
    press(SELECT)
    time.sleep(1)


def button(what):
    """One of the buttons over what's on."""
    press(SELECT)
    go(what, "#page .btn")
    press(SELECT)


def settings_for(*lines):
    """Settings, from the menu button, then down the lists that follow."""
    home()
    press(MENU)
    choose("Settings for this TV")
    for one in lines:
        choose(one)


def channels():
    """The guide, on the pretend channels."""
    tab("Live TV")
    sees("Early show", "the guide says what's on")
    if "Broken channel" not in words():  # it's on the favourites
        press(UP, RIGHT, DOWN)
        sees("Broken channel", "another group is along the row above")


def shut():
    """Back, until none of our pages are open. What's playing carries on."""
    for _ in range(8):
        if page("document.getElementById('page').hidden"):
            return
        press(BACK)
        time.sleep(.5)


def nobody(why):
    """Waits until nothing's being watched."""
    end = time.time() + 20
    while report()["watching"] and time.time() < end:
        time.sleep(1)
    expect(report()["watching"] == 0, why)


def begin():
    adb("install", "-r", sys.argv[1])
    adb("logcat", "-c")
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(8)
    look("01-first-use")
    typed("10.0.2.2:8091")
    look("02-address-typed")
    press(TAB, SELECT)
    sees("Type your TV login", "Home opens, and asks for the login")
    until("03-home", TOP, DARK)


def sign_in(wrong_first):
    settings_for("TV login")
    time.sleep(1)
    typed("10.0.2.2:8090")
    press(TAB)
    typed("pretenduser")
    press(TAB)
    if wrong_first:
        typed("wrongone")
        press(TAB, SELECT)
        time.sleep(3)
        look("08-login-refused")
        press(UP)
        press(123, *[67] * 8)
    typed("pretendpass")
    look("09-login-typed")
    press(TAB, SELECT)
    sees("4 can watch at once", "signs in", 15)
    look("10-signed-in")
    shut()


def login_again():
    """The saved password isn't shown, and leaving its box empty keeps it."""
    settings_for("TV login")
    time.sleep(2)
    adb("shell", "uiautomator", "dump", "/sdcard/form.xml")
    form = adb("shell", "cat", "/sdcard/form.xml")
    expect("pretenduser" in form and "pretendpass" not in form, "the saved password isn't on the screen")
    look("10b-login-again")
    press(TAB, TAB, TAB, SELECT)
    sees("4 can watch at once", "an empty box keeps the saved password", 15)
    shut()


def colours(name):
    settings_for("If something", "Colour check")
    until(name, (.09, .5), RED)
    until(name, (.6, .5), BLUE)


def live():
    channels()
    look("12-guide")
    press(SELECT)
    until("14-live-full", TOP, RED)  # it fills the TV by itself
    until("14-live-full", IN_BOX, RED, 5)
    urllib.request.urlopen("http://localhost:8091/ring")
    until("14a-door", CORNER, YELLOW, 20)  # small, in the corner, with the channel still on
    until("14a-door", (.3, .6), RED, 5)
    expect(report()["watching"] == 1, "the channel carries on beside the door camera")
    press(SELECT)
    until("14a-door-bigger", (.5, .5), YELLOW, 15)
    press(BACK)
    until("14a-door-gone", (.5, .5), RED, 15)
    until("14a-door-gone", CORNER, RED, 5)
    urllib.request.urlopen("http://localhost:8091/unring")
    time.sleep(3)
    press(LEFT)
    sees("Subtitles and sound", "left has the buttons too, under the picture")
    look("14b-buttons")
    until("14b-buttons", (.8, .3), RED, 5)
    press(BACK)
    press(BACK)
    sees("Earlier or later", "back opens the guide")
    until("15-guide", IN_GUIDE, RED)
    expect(report()["watching"] == 1, "with the channel still on")
    press(BACK)
    sees("Fill the TV", "back again is Home")
    until("15a-on-home", TOP, DARK)
    until("15a-on-home", ON_HOME, RED)
    expect(report()["watching"] == 1, "with the channel on in its box")
    urllib.request.urlopen("http://localhost:8091/ring")
    until("15b-door-over-home", CORNER, YELLOW, 20)  # in front of our own screen
    urllib.request.urlopen("http://localhost:8091/unring")
    until("15b-door-gone", CORNER, RED, 20)
    press(SELECT)
    until("15d-select-fills", TOP, RED)
    press(DOWN)
    until("16-next-channel", IN_BOX, GREEN)
    time.sleep(6)
    urllib.request.urlopen("http://localhost:8091/cut")
    time.sleep(8)
    until("17-after-a-drop", IN_BOX, GREEN)
    end = time.time() + 20  # the last picture stays up while the channel comes back, so give it time
    while report()["watching"] != 1 and time.time() < end:
        time.sleep(1)
    expect(report()["watching"] == 1, f"one channel being watched after a drop: {report()['watching']}")


def fault(how):
    urllib.request.urlopen("http://localhost:8091/fault?" + how)


def drops():
    """A channel comes back by itself however the provider lets it down, and the last picture stays up meanwhile."""
    for name, how, bad in (("18a-lost", "drop", 25), ("18b-stuck", "hang", 25)):
        fault(how)
        sees("Getting it back", "it says what it's doing", 50)  # what was saved up plays out first, then it waits 15 seconds
        look(name)
        time.sleep(bad)
        fault("")
        until(name + "-back", IN_BOX, GREEN, 45)
        end = time.time() + 30
        while (report()["watching"] != 1 or "Getting it back" in words()) and time.time() < end:
            time.sleep(1)
        expect(report()["watching"] == 1 and "Getting it back" not in words(), f"{name}: it came back {time.time() - end + 30:.0f} seconds after the provider did")
        time.sleep(12)
    fault("drop")  # and one that can't be reached when it's chosen, for longer than the app used to try
    press(UP)
    time.sleep(45)
    look("18c-cant-start")
    expect("Trying again" in words(), f"still trying after 45 seconds: {words()[:200]!r}")
    fault("")
    until("18c-started", IN_BOX, RED, 45)
    heard(lambda m: len((m.get("health") or {}).get("drops", [])) >= 2, "the Pi hears when channels were lost", 70)


def order(**what):
    urllib.request.urlopen("http://localhost:8091/order?" + urllib.parse.quote(json.dumps(what)))


def heard(test, why, seconds=20):
    end = time.time() + seconds
    while not any(test(m) for m in report()["heard"]) and time.time() < end:
        time.sleep(1)
    expect(any(test(m) for m in report()["heard"]), why)


told = {"tv": True, "corner": True, "people": [], "who": "", "favs": None, "places": None, "newest": "0.32.2",
        "music": {"on": False, "playing": False, "name": "", "now": None, "ahead": [], "where": "", "here": False, "online": True, "playlists": [{"uri": "a", "name": "Pretend disco"}]}}


def panel():
    """What the admin panel asks for comes through the Pi's page, and what's on goes back the same way."""
    heard(lambda m: m.get("app") == "0.32.2", "the Pi hears which version this is")
    order(told=told)
    time.sleep(3)
    tab("Music")
    sees("Pretend disco", "the Music page has the Pi's playlists")
    look("40-music")
    press(SELECT)
    heard(lambda m: m.get("music", {}).get("uri") == "a", "select starts one")
    screens()
    order(todo=[{"do": "play", "kind": "live", "n": 11, "name": "Pretend One"}])
    until("41-from-the-panel", IN_BOX, RED)
    heard(lambda m: (m.get("on") or {}).get("name") == "Pretend One", "the Pi hears what's on")
    order(todo=[{"do": "full"}])
    until("42-panel-full", TOP, RED)
    order(gold=True)
    until("43-message", (.6, .04), (242, 182, 50))  # over the top of the channel, which carries on
    until("43-message", IN_BOX, RED, 5)
    order(gold=False)
    until("44-message-gone", (.6, .04), RED)
    order(todo=[{"do": "stop"}])
    nobody("and the panel can stop it")
    background()
    house()
    calmer_home()
    heard(lambda m: "health" in m, "the Pi hears how it's going", 70)


def background():
    """What's switched on shows over the Pi's picture, and a channel can be there too, without its sound."""
    back = {"clock": True, "home": True, "music": True, "count": True, "next": True, "code": False, "logo": True, "at": 0, "live": 2, "channel": {"n": 11, "name": "Pretend One"}, "place": {}}
    look_ = {"size": 1, "opens": "home", "shows": {}, "back": back}
    here = {"weather": {"now": 8, "condition": "rainy"}, "people": [], "bins": None, "news": ["Pretend news"], "dates": [{"name": "Pretend day", "days": 3}], "next": [], "codes": {}, "note": None, "notice": None}
    new = {**told, "show": "photos", "look": look_, "home": here, "screens": {"albums": [], "groups": [], "scenes": []}}
    order(told=new)
    time.sleep(3)
    tab("Background")  # it fills the TV straight away
    sees("3 days", "Background shows the countdowns")
    sees("Sound off", "and a channel in a box")
    where_ = page("(() => { const b = document.getElementById('gbox').getBoundingClientRect(); return [(b.left + b.width / 2) / innerWidth, (b.top + b.height / 2) / innerHeight]; })()")
    until("70-channel-in-a-box", where_, RED)
    until("70-channel-in-a-box", (.6, .17), PAGE, 5)  # with the Pi's picture round it
    expect(report()["watching"] == 1, "which is watched once")
    heard(lambda m: (m.get("on") or {}).get("back") is True and m["on"].get("quiet") is True, "the Pi hears that it's only the background, with no sound")
    middle = "(() => { const b = document.getElementById('%s').getBoundingClientRect(); return [(b.left + b.width / 2) / innerWidth, (b.top + b.height / 2) / innerHeight]; })()"
    order(told={**new, "look": {**look_, "back": {**back, "box": 0}}})
    sees("until", "a big channel says what's on it")
    until("70b-big-channel", page(middle % "gbox"), RED)
    order(told={**new, "look": {**look_, "back": {**back, "box": 1}}})
    for _ in range(20):
        if page("!!document.getElementById('gphoto')"):
            break
        time.sleep(.5)
    until("70c-with-pictures", page(middle % "gbox"), RED)
    until("70c-with-pictures", page(middle % "gphoto"), PAGE, 5)  # the Pi's page, in a box of its own
    expect(report()["watching"] == 1, "and it's still watched once")
    order(told={**new, "look": {**look_, "back": {**back, "live": 1}}})
    until("71-channel-fills", (.75, .5), RED)  # beyond where the box was
    order(told={**new, "look": {**look_, "back": {**back, "live": 0}}})
    until("72-only-the-picture", (.4, .5), PAGE)
    nobody("and it's let go when it's switched off")
    film = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='480' height='270'%3E%3Crect width='480' height='270' fill='%23c81e1e'/%3E%3C/svg%3E"
    cams = {**new, "look": {**look_, "back": {**back, "live": 0, "cams": True}}, "home": {**here, "cams": [{"name": "Pretend garden", "at": int(time.time() * 1000), "pic": film}]}}
    order(told=cams)
    sees("Pretend garden", "a Ring camera's last picture is a card")
    until("72b-camera-card", page("(() => { const b = document.querySelector('.k8[data-k=cams]').getBoundingClientRect(); return [(b.left + b.width / 2) / innerWidth, (b.top + b.height * .3) / innerHeight]; })()"), (200, 30, 30))
    order(told={**cams, "home": {**cams["home"], "notice": {"id": "m", "kind": "door", "text": "Movement outside", "small": "Pretend garden", "full": False}}})
    sees("Movement outside", "and what moved is said in the corner")
    expect(page("!document.querySelector('.k8[data-k=cams]')"), "with the old picture out of the way")
    look("72c-camera-moves")
    order(told={**new, "look": {**look_, "back": {**back, "live": 0}}, "home": {**here, "note": {"id": 1, "text": "Pretend dinner", "at": int(time.time() * 1000)}}})
    sees("Pretend dinner", "a message is a card")
    look("73-message-card")
    order(told={**new, "look": {**look_, "back": {**back, "live": 0}}})
    order(todo=[{"do": "key", "key": "hold"}])
    sees("What shows here", "select can be held from a phone, and opens the buttons")
    look("74-buttons")
    press(BACK)
    karaoke({**new, "look": {**look_, "back": {**back, "live": 0}}})
    # A get-together: its banner, what guests have said, and the plan's channel with its sound
    night = {**here, "gather": {"name": "Pretend night", "can": ["photos", "messages", "music"], "messages": [{"id": "a", "name": "Guest", "text": "Pretend message"}]}, "news": [], "dates": []}
    on = {**back, "home": False, "count": False, "next": False, "wel": True, "words": "Pretend night", "slides": True, "live": 0, "box": 0}
    order(told={**new, "home": night, "look": {**look_, "back": on}})
    order(todo=[{"do": "background"}])
    sees("Pretend message", "a get-together has what guests say")
    look("75-get-together")
    order(told={**new, "home": {**night, "gather": {**night["gather"], "shows": {"lyrics": False, "code": True}}}, "look": {**look_, "back": on}})
    press(SELECT)
    sees("What shows here", "the remote can change what shows for the night")
    press(RIGHT, SELECT)
    sees("until it stops", "and it says how long that lasts")
    look("75b-get-together-shows")
    press(SELECT)
    heard(lambda m: m.get("shows") == {"what": "lyrics", "on": True}, "the Pi hears what was changed")
    press(BACK, BACK)
    order(told={**new, "home": night, "look": {**look_, "loud": {"share": .354, "at": 20, "mute": False, "said": 0}, "back": {**on, "live": 2, "sound": True}}})
    sees("Sound on", "and the plan's channel, with its sound")
    until("76-get-together-channel", page(middle % "gbox"), RED)
    order(told={**new, "home": night, "look": {**look_, "back": on}})
    nobody("which goes when the plan moves on")
    new_year({**new, "look": {**look_, "back": on}}, night)
    press(BACK)
    order(told=told)
    time.sleep(2)


SUNG = "[...document.querySelectorAll('#page .sung .here i')].map(w => w.firstChild.data).join(' ')"
GOLD = "[...document.querySelectorAll('#page .sung .here i')].reduce((all, w) => all + 100 - (parseFloat((getComputedStyle(w.lastChild).clipPath.match(/inset\\(\\S+ (\\S+)%/) || [])[1]) || 0), 0)"


def still(quiet, why):
    """What the app last told the Pi about the sound of the channel that's on."""
    def last():
        said = [m["on"] for m in report()["heard"] if m.get("on")]
        return bool(said) and not said[-1].get("back") and said[-1].get("quiet") is quiet
    end = time.time() + 15
    while not last() and time.time() < end:
        time.sleep(1)
    expect(last(), why)


def new_year(new, night):
    """The countdown in seconds, by the pretend Pi's clock, which is five seconds ahead: on Background, and then on a channel that fills the TV, up to midnight."""
    def when(left):
        at = page("Date.now()") + 5000 + left * 1000
        order(told={**new, "home": {**night, "gather": {**night["gather"], "year": {"at": at, "until": at + 300000, "words": "Happy New Year 2027"}}}})
        return at
    shown = "(document.querySelector('#%s .yr') || {}).textContent"
    at = when(8049)
    sees("New Year in", "a get-together counts down to New Year")
    time.sleep(2)
    left, got = page(f"[({at} - 5000 - Date.now()) / 1000, {shown % 'back'}]")
    hours, minutes, seconds = map(int, got.split(":")) if re.fullmatch(r"2:1[34]:\d\d", got or "") else (0, 0, 0)
    expect(0 <= hours * 3600 + minutes * 60 + seconds - left <= 1.2, f"in hours, minutes and seconds, by the Pi's clock: {got!r} with {left:.2f} to go")
    look("76e-new-year")
    order(todo=[{"do": "play", "kind": "live", "n": 11, "name": "Pretend One"}])
    until("76f-new-year-channel", IN_BOX, RED)
    at = when(40)
    sees("New Year in", "and on a channel that fills the TV")
    time.sleep(2)
    left, got = page(f"[({at} - 5000 - Date.now()) / 1000, {shown % 'year'}]")
    expect((got or "").isdigit() and 0 <= int(got) - left <= 1.2, f"right to the second: {got!r} with {left:.2f} to go")
    until("76f-new-year-channel", IN_BOX, RED)
    time.sleep(max(0, left))
    sees("Happy New Year 2027", "and it says so at midnight, with the channel still on")
    until("76g-new-year-done", IN_BOX, RED)
    # Its sound can be off, so the music carries on. That's changed while it's on, and stays through the countdown
    order(told={**new, "home": {**night, "gather": {**night["gather"], "hush": 11}}})
    still(True, "the channel goes quiet, and says so, for the music")
    # The Pi's page has the whole screen for the last minute and the fireworks. The channel goes on underneath, and is straight back
    order(phase="minute")
    until("76h-new-year-whole", IN_BOX, (242, 182, 50), 15)
    expect(report()["watching"] == 1, "the channel goes on under the last minute")
    time.sleep(5)
    order(phase="")
    began = time.time()
    until("76i-new-year-back", IN_BOX, RED, 15)
    expect(time.time() - began < 8 and report()["watching"] == 1, f"and it's back in {time.time() - began:.1f} seconds")
    order(told={**new, "home": night})
    still(None, "and its sound can come back")
    order(told={**new, "home": night}, todo=[{"do": "background"}])
    nobody("the channel goes when the plan moves on")
    # The plan can put the channel on just as the last five minutes begin, so it starts under the countdown and is there when that's over
    order(told={**new, "home": {**night, "gather": {**night["gather"], "hush": 11}}}, phase="minute")
    time.sleep(3)
    order(todo=[{"do": "play", "kind": "live", "n": 11, "name": "Pretend One"}])
    still(True, "a channel can start quietly under the countdown")
    until("76j-new-year-over-it", IN_BOX, (242, 182, 50), 15)
    order(phase="")
    until("76k-new-year-then-channel", IN_BOX, RED, 15)
    order(told={**new, "home": night})
    still(None, "with its own sound when that's over")
    order(told={**new, "home": night}, todo=[{"do": "background"}])
    nobody("and it goes when the plan moves on")


def karaoke(new):
    """The big words, opened from Background with the remote. The place in the song is told once, and the words follow it from there by themselves."""
    lines = [{"words": w, "at": at} for w, at in (("Pretend first line of the song", 25), ("Pretend second line", 40), ("", 55), ("Pretend last line", 600))]
    song = {**told["music"], "on": True, "playing": True, "here": True, "finds": True, "now": {"name": "Pretend song", "by": "Pretend band", "art": ""}, "next": [{"id": "n", "name": "Pretend next", "by": "Pretend band"}], "lyrics": {}, "at": 0}
    order(told={**new, "music": song})
    time.sleep(2)
    button("Karaoke")
    heard(lambda m: m.get("music") == {"do": "lyrics", "on": True}, "karaoke asks the Pi for the words")
    sees("Looking for the words", "and waits for them")
    order(told={**new, "music": {**song, "at": 10, "lyrics": {"lines": lines}}})
    sees("Pretend next", "it says what's next")
    end = time.time() + 20
    while not page(SUNG) and time.time() < end:  # what's next is there before the words are
        time.sleep(.3)
    expect(page(SUNG) == "Pretend first line of the song" and page("document.querySelectorAll('#page .dots i').length") == 3, f"the first line waits with its dots: {page(SUNG)!r}")
    look("76b-karaoke-count-in")
    end, golds = time.time() + 40, []
    while page(SUNG) == "Pretend first line of the song" and time.time() < end:
        golds.append(page(GOLD))
        if len([g for g in golds if g]) == 2:
            look("76c-karaoke")
        time.sleep(.5)
    expect(page(SUNG) == "Pretend second line", f"the next line comes by itself: {page(SUNG)!r}")
    seen = [g for g in golds if g]
    expect(len(set(seen)) > 3 and seen == sorted(seen) and seen[-1] > 550, f"after the first turned gold a bit at a time: {seen}")
    press(SELECT)
    sees("Start again", "select opens the buttons")
    look("76d-karaoke-buttons")
    go("Next song", "#page .btn")
    press(SELECT)
    heard(lambda m: m.get("music") == {"do": "next"}, "and one of them is the next song")
    press(BACK)
    expect(page("document.getElementById('page').hidden && !document.getElementById('back').hidden"), "back is Background again")
    heard(lambda m: m.get("music") == {"do": "lyrics", "on": False}, "and the Pi stops looking for words")
    # The words on Background itself, at their largest
    order(told={**new, "music": {**song, "at": 42, "lyrics": {"lines": lines}}, "look": {**new["look"], "back": {**new["look"]["back"], "lyrics": True, "sung": 2}}})
    sees("Pretend second line", "lyrics can be extra large on Background")
    look("76e-extra-large-lyrics")
    order(told=new)
    time.sleep(2)


def house():
    """The House tab: what the Pi says, a room's day, and the front door's camera filling the TV."""
    look_ = {"size": 1, "opens": "home", "shows": {}, "back": None}
    here = {"weather": {"now": 8, "condition": "rainy"}, "people": [], "bins": None, "news": [], "dates": [], "next": [], "codes": {}, "note": None, "notice": None}
    page_ = {"ours": True, "weather": here["weather"], "people": [{"name": "Pretend", "id": "", "word": "Gym", "out": False}], "rooms": [{"id": "r", "name": "Pretend room", "now": 19}],
             "next": [], "dinner": None, "door": {"rang": None, "camera": True}, "line": {"download": 540, "upload": 70, "ping": 9, "working": True, "tested": None}}
    heard(lambda m: m.get("house") == 1, "the Pi hears that this app has a House page")
    order(told={**told, "show": "photos", "look": look_, "home": here, "house": page_})
    time.sleep(3)
    tab("House")
    sees("Pretend room", "House has the rooms")
    sees("Working well", "and the broadband")
    look("77-house")
    press(SELECT)
    heard(lambda m: (m.get("inside") or {}).get("history") == "r", "select asks how a room has been")
    press(BACK)
    press(RIGHT, SELECT)
    heard(lambda m: (m.get("inside") or {}).get("door") is True, "the front door asks for its camera")
    urllib.request.urlopen("http://localhost:8091/ring")
    until("78-house-door", (.5, .5), YELLOW, 15)  # big straight away
    press(BACK)
    until("79-house-again", (.5, .5), (23, 23, 26), 15)
    sees("Pretend room", "back is House again")
    urllib.request.urlopen("http://localhost:8091/unring")
    time.sleep(3)
    order(told=told)
    time.sleep(2)


def screens():
    """Photos, animations and scenes from the remote, and the same buttons from a phone."""
    news = {**told, "show": "photos", "screens": {"albums": [], "groups": [], "scenes": [{"what": "scene:fire", "name": "Pretend fire"}, {"what": "scene:snow", "name": "Pretend snow"}]}}
    order(told=news)
    time.sleep(3)
    tab("Background")
    sees("Moving scenes", "the pictures to choose from")
    look("40a-pictures")
    press(SELECT)
    until("40b-photos", (.3, .6), PAGE)  # the Pi's own page
    press(DOWN)
    heard(lambda m: (m.get("page") or {}).get("step") == 1, "down asks for the next photo")
    tab("Background")
    press(DOWN, SELECT)
    heard(lambda m: m.get("show") == "scene:fire", "a scene can be put on")
    order(told={**news, "show": "scene:fire"})
    time.sleep(2)
    order(todo=[{"do": "key", "key": "down"}])
    heard(lambda m: m.get("show") == "scene:snow", "down from a phone is the next one")
    order(told={**news, "show": "scene:snow"})
    time.sleep(2)
    order(todo=[{"do": "key", "key": "back"}])
    sees("Films & series", "back from a phone is Home")
    press(UP, UP, UP)  # the tabs, as Home may have only a card or two
    slow, spot = [], "[...document.querySelectorAll('#nav .nt')].findIndex(e => e.classList.contains('at'))"
    for name in ("right", "right", "left"):  # one press soon after another doesn't wait for the next whole second
        was = page(spot)
        order(todo=[{"do": "key", "key": name}])
        began = time.time()
        while page(spot) == was and time.time() - began < 10:
            time.sleep(.05)
        slow.append(round(time.time() - began, 1))
    print("     seconds for each press from a phone:", slow)
    expect(max(slow) < 10, "each press from a phone moves along the tabs")
    press(BACK)
    order(todo=[{"do": "key", "key": "quieter"}, {"do": "key", "key": "louder"}])
    time.sleep(2)
    expect("press" in report()["said"], "the Pi's page gets a press too, so its music can start")
    order(told=told)


def calmer_home():
    """Home with tonight's dinner, the weather and a photo behind it, as the Pi sends them."""
    home()
    new = {**told, "look": {"size": 1, "logo": 0, "opens": "home", "shows": {"dinner": True}, "back": None, "behind": "photos"},
                "home": {"weather": {"now": 8, "high": 10, "low": 4, "condition": "rainy"}, "people": [], "dates": [], "news": [], "next": [], "codes": {}, "dinner": {"what": "Pretend pie", "cook": "Alex"}, "behind": "photo:1"}}
    order(told=new)
    sees("Pretend pie. Alex is cooking", "Home says what's for dinner")
    sees("high 10°, low 4°", "and the weather")
    expect("New film" not in words(), "with no new films")
    heard(lambda m: (m.get("page") or {}).get("pic") == "behind", "a photo to go behind it is asked for")
    row = b"\0" + bytes(YELLOW) * 64
    part = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    photo = b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 64, 36, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(row * 36)) + part(b"IEND", b"")
    order(todo=[{"do": "pic", "what": "behind", "data": "data:image/png;base64," + base64.b64encode(photo).decode()}])
    end = time.time() + 20
    while not page("(document.querySelector('#home .wide.dimmed img') || {}).naturalWidth === 64") and time.time() < end:
        time.sleep(1)
    expect(page("(document.querySelector('#home .wide.dimmed img') || {}).naturalWidth") == 64, "and it's there")
    look("45-calmer-home")
    # The song that's on, with its bars moving by themselves
    song = {**told["music"], "on": True, "playing": True, "here": True, "now": {"name": "Pretend song", "by": "Pretend band", "art": ""}}
    order(told={**new, "music": song})
    sees("Pretend song", "Home says which song is on")
    heights = set()
    for _ in range(6):  # a pretend TV draws slowly, so there's time for a new picture between two looks
        heights.add(page("getComputedStyle(document.querySelector('#home .tune .bars u')).transform"))
        time.sleep(.4)
    expect(len(heights) > 1, f"and its bars move: {heights}")
    look("45b-music-on-home")
    order(told={**new, "music": {**song, "playing": False}})
    sees("Paused. Pretend band", "and says when it's paused")
    order(told=told)
    time.sleep(2)


def settings():
    """How it plays, changed from the admin panel."""
    heard(lambda m: (m.get("set") or {}).get("player") == "GOOGLE" and m["set"]["shape"] == "WHOLE", "the Pi hears how it's set")
    order(todo=[{"do": "play", "kind": "live", "n": 11, "name": "Pretend One"}, {"do": "full"}])
    until("46-before-a-change", TOP, RED)
    order(todo=[{"do": "set", "key": "shape", "value": "FILL"}, {"do": "set", "key": "pi", "value": "http://elsewhere.example"}])
    heard(lambda m: (m.get("set") or {}).get("shape") == "FILL", "the panel's changes are made")
    until("47-after-a-change", TOP, RED)
    before = len(report()["heard"])
    order(todo=[{"do": "set", "key": "shape", "value": "WHOLE"}])
    end = time.time() + 20
    while not any((m.get("set") or {}).get("shape") == "WHOLE" for m in report()["heard"][before:]) and time.time() < end:
        time.sleep(1)
    expect(any((m.get("set") or {}).get("shape") == "WHOLE" for m in report()["heard"][before:]), "and put back")
    order(todo=[{"do": "groups", "kind": "live", "id": "g1"}])
    heard(lambda m: m.get("id") == "g1" and [g["name"] for g in m.get("groups", [])] == ["Pretend channels"], "the panel gets the groups")
    order(todo=[{"do": "find", "id": "f1", "words": "pretend"}])
    heard(lambda m: m.get("id") == "f1" and {"live", "films", "series"} == {f["kind"] for f in m.get("found", [])}, "the panel's search finds channels, films and series")
    heard(lambda m: (m.get("art") or {}).get("n") == 51 and base64.b64decode(m["art"]["data"]).startswith(b"\xff\xd8\xff"), "and a small poster follows")
    expect("8091" not in json.dumps([m for m in report()["heard"] if "found" in m or "art" in m]), "with no address in it")
    order(told={**told, "favs": {"list": [{"n": 11, "name": "Pretend One"}]}})
    time.sleep(3)
    order(todo=[{"do": "onnow"}])
    heard(lambda m: [(p["n"], p["name"]) for p in m.get("nows", [])] in ([(11, "Early show")], [(11, "Later show")]), "the panel hears what's on the favourite channels")
    order(told=told)
    order(todo=[{"do": "episodes", "id": "e1", "n": 71}])
    heard(lambda m: m.get("id") == "e1" and m.get("episodes", [{}])[0] == {"season": "Series 1", "n": 711, "name": "The First"}, "the panel gets a series' episodes")
    order(todo=[{"do": "stop"}])
    nobody("and stops when it's told to")


def saved_lists():
    """The lists stay on the stick, so they're there when the app opens again with the provider down."""
    settings_for("Channels and films", "Update now")
    sees("are up to date", "the lists can be fetched on the spot", 40)
    sees("3 channels, 1 film, 1 series", "and Settings says what's saved")
    look("48-saved-lists")
    shut()
    fault("lists")
    adb("shell", "am", "force-stop", "tv.sully")
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(15)
    sees("Live TV", "the app opens with the provider down", 40)
    channels()  # with the guide, too
    look("49-provider-down")
    fault("")
    settings_for("Channels and films", "Clear saved")
    sees("are up to date", "clearing gets them all again", 40)
    sees("3 channels, 1 film, 1 series", "and they're all back")
    channels()
    home()


def version():
    return re.search(r"versionName=(\S+)", adb("shell", "dumpsys", "package", "tv.sully")).group(1)


def tap_words(*choices, seconds=30):
    """Presses a button on one of Android's own screens."""
    end = time.time() + seconds
    while time.time() < end:
        adb("shell", "uiautomator", "dump", "/sdcard/screen.xml")
        screen = adb("shell", "cat", "/sdcard/screen.xml")
        for words in choices:
            found = re.search(rf'text="{words}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', screen, re.I)
            if found:
                a, b, c, d = map(int, found.groups())
                adb("shell", "input", "tap", str((a + c) // 2), str((b + d) // 2))
                return True
        time.sleep(1)
    print("     on the screen:", re.findall(r'text="([^"]+)"', screen), flush=True)
    return False


def update():
    """Update now, from the menu: the permission, Android's question, then the newer app with its login kept."""
    settings_for("Look for an update")
    sees("This is the newest", "says when there's nothing newer")
    shut()
    order(newest="9.9")
    settings_for("Look for an update")
    heard(lambda m: (m.get("update") or {}).get("stage") == "allow", "it needs to be allowed first")
    time.sleep(3)
    look("50-allow")
    expect(not front(), "Android's own page for it opens")
    adb("shell", "appops", "set", "tv.sully", "REQUEST_INSTALL_PACKAGES", "allow")
    press(BACK)
    if not front():
        adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(8)
    look("51-asks")
    if version() != "9.9" and not tap_words("update", "install"):
        print("     Android didn't ask, as this app is the same one, updating itself", flush=True)
    end = time.time() + 60
    while version() != "9.9" and time.time() < end:
        time.sleep(2)
    expect(version() == "9.9", f"the newer one is on: {version()}")
    time.sleep(5)
    print("     back by itself" if front() else "     opened again by hand", flush=True)
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(10)
    look("52-updated")
    global line
    line = None
    heard(lambda m: "now version 9.9" in (m.get("update") or {}).get("words", ""), "it says it has been updated")
    tab("Live TV")
    sees("Pretend One", "the login is still there")
    shut()


def late():
    """The sound can be moved, and what's on carries on. Google's player shows the picture early, so where it is jumps ahead by as much."""
    for _ in range(3):  # a busy pretend TV can stop to catch up while this is being timed, which says nothing about the sound
        for _ in range(10):
            before, began = where(), time.time()
            time.sleep(2)
            if abs(where() - before - (time.time() - began)) < .4:
                break
        before, began = where(), time.time()
        page("window.sully.postMessage(JSON.stringify({do: 'late', by: 2000}))")
        time.sleep(4)
        moved = where() - before - (time.time() - began)
        if moved > .8:
            break
        page("window.sully.postMessage(JSON.stringify({do: 'late', by: 0}))")
        time.sleep(3)
    expect(.8 < moved < 3.2 if sys.argv[2] == "google" else -1.6 < moved < 3.2, f"the sound can be two seconds later: {moved:.1f}")
    page("window.sully.postMessage(JSON.stringify({do: 'late', by: -100}))")
    button("Subtitles and sound")
    sees("Sound delay", "and has a line of its own")
    time.sleep(3)  # a picture that was early waits for the sound
    pick("Sound delay")
    press(SELECT)  # which puts it back
    press(RIGHT, RIGHT)
    sees("0.1 seconds later", "which the remote moves")
    look("21b-sound-delay")
    press(SELECT)
    sees("Not moved", "and select puts it back")
    shut()


def dim():
    """Everything gets darker, what's playing and the menus, and it lasts until it's put back."""
    button("Brightness")
    press(*[LEFT] * 5)
    sees("50%", "the brightness goes down")
    until("21c-dim-film", IN_BOX, tuple(c // 2 for c in BLUE))
    press(SELECT)
    until("21d-bright-film", IN_BOX, BLUE)
    shut()


def dim_menus():
    settings_for()
    light = lambda name: sum(look(name).convert("L").resize((64, 36)).getdata())
    before = light("05b-bright-menu")
    page("window.sully.postMessage(JSON.stringify({do: 'bright', to: 50}))")
    time.sleep(2)
    after = light("05c-dim-menu")
    expect(.35 < after / max(1, before) < .65, f"the menus are half as bright: {after / max(1, before):.2f}")
    page("window.sully.postMessage(JSON.stringify({do: 'bright', to: 100}))")
    shut()


def film():
    tab("Films & series")
    sees("Nothing happens, in blue.", "films say what they're about")
    until("19-films", (.081, .48), (208, 128, 32))  # its poster
    press(SELECT)
    sees("Add to favourites", "a film has a page of its own")
    until("19b-film-page", (.78, .5), (208, 128, 32))
    sees("7.4 out of 10", "with how good it is")
    sees("Pretend Star", "who's in it")
    go("Trailer", "#page .btn")
    press(SELECT)
    sees("YouTube app", "and its trailer says it needs YouTube, which this TV hasn't got")
    press(LEFT, LEFT, LEFT, SELECT)
    until("20-film", IN_BOX, BLUE)
    expect(report()["watching"] == 0, "the channel was let go when the film started")
    time.sleep(3)
    press(RIGHT, RIGHT)
    time.sleep(2)
    at = where()
    expect(at and 60 <= at < 100, f"right skips on a minute: {at}")
    press(PLAY)
    time.sleep(1)
    before = where()
    time.sleep(4)
    expect(before is not None and where() == before, f"play pauses it: {before}, then {where()}")
    look("21-paused")
    press(PLAY)
    dim()
    late()
    button("Subtitles and sound")
    sees("Subtitles", "the buttons have its subtitles")
    sees("English", "with the film's own languages")
    sees("French", "and its sound")
    look("22-choices")
    expect(page("[...document.querySelectorAll('#page .line')].filter(e => e.innerText.includes('✓')).length") == 2, "a tick by the sound that's on, and by no subtitles")
    pick("English")
    time.sleep(2)
    shut()
    end = time.time() + 20  # until the words along the bottom have gone, as they're bright too
    while page("document.getElementById('strip').hidden") is not True and time.time() < end:
        time.sleep(1)
    shown, end = 0, time.time() + 30  # a slow pretend TV can take a while to draw them
    while shown <= 300 and time.time() < end:
        time.sleep(4)
        shown = sum(look("23-subtitles").convert("L").crop((400, 760, 1520, 1080)).histogram()[200:])
    expect(shown > 300, "subtitles show over the picture")
    press(BACK)
    sees("Select carries on", "back from a film opens its page")
    look("23a-film-page")
    press(BACK)
    sees("Your place is kept", "and back again stops it")
    tab("Films & series")
    press(UP, RIGHT, DOWN)
    sees("It goes on.", "series say what they're about")
    press(SELECT)
    sees("The First", "episodes have names")
    look("24-episodes")
    press(SELECT)
    until("25-episode", IN_BOX, BLUE)
    press(*[RIGHT] * 5)  # to its end
    sees("Next in", "the next episode counts down", 40)
    look("25b-next")
    until("25c-next-by-itself", IN_BOX, BLUE, 30)
    sees("Episode 2", "and starts by itself")
    time.sleep(8)
    expect("Next in" not in words(), "and nothing is left over it")
    look("25d-episode-2")


def where():
    """How far into the film the screens say it is, in seconds."""
    found = re.search(r"(\d+):(\d\d) of", words())
    if not found:
        press(UP)  # brings the strip back. Pausing would too, but then the time it's paused is counted as the film being behind
        found = re.search(r"(\d+):(\d\d) of", words())
    return int(found[1]) * 60 + int(found[2]) if found else None


def guide_and_search():
    channels()
    named = "document.querySelector('#page h3').innerText"
    expect("show" in page(named), "the guide names the programme you're on")
    was = page(named)
    press(RIGHT)
    time.sleep(1)
    expect(page(named) != was, "and right goes on to what's next")
    look("26-guide")
    tab("Search")
    time.sleep(2)
    press(*[RIGHT] * 3, *[DOWN] * 2, SELECT, RIGHT, RIGHT, SELECT)  # p, then r
    sees("Pretend Two", "search finds channels")
    look("27-search")
    press(RIGHT, SELECT)
    until("27b-found", IN_BOX, RED)


def catch_up():
    """Going back in the guide, moving through what was on, and the shape of the picture, which is kept."""
    channels()
    for _ in range(3):
        if "Pretend One," not in words():
            press(UP)
    end = time.time() + 40
    while not page("!!document.querySelector('.gr .ago')") and time.time() < end:
        time.sleep(1)
    expect(page("document.querySelectorAll('.gr .ago').length") == 1, "the channel that keeps past programmes has a mark")
    press(LEFT)
    sees("Past show", "left goes back to what has been on")
    if "Select plays it" not in words():
        press(LEFT)
    sees("Select plays it", "which can be played")
    expect("Lost show" not in words(), "and one the provider doesn't have isn't there")
    look("80-back-in-the-guide")
    press(SELECT)
    until("81-past", IN_BOX, BLUE)
    until("81-past", TOP, BLACK, 5)
    now = report()
    expect(now["asked"][-1][1] == now["past"], f"it's asked for by the provider's own clock: {now['asked'][-1:]}, {now['past']}")
    at = where()
    expect(at is not None and at < 60, f"from its start: {at}")
    before = len(now["asked"])
    press(RIGHT, RIGHT)
    time.sleep(4)
    until("82-further-on", IN_BOX, BLUE)
    now, at = report(), where()
    expect(len(now["asked"]) > before and now["asked"][-1][1] >= now["past1"] and at and 60 <= at < 200, f"right goes on, though the provider can't: {now['asked'][-1:]}, {at}")
    button("Picture shape")
    press(RIGHT, RIGHT)
    sees("all the way round", "the shapes say what they do")
    until("83-zoom", TOP, BLUE, 15)
    press(RIGHT, RIGHT)
    until("84-narrow", (.15, .4), BLACK, 15)
    until("84-narrow", (.5, .4), BLUE, 5)
    press(LEFT, LEFT)
    shut()
    button("Watch live")
    until("85-live-again", TOP, RED)
    press(BACK, BACK)
    until("86-zoom-in-its-box", ON_HOME, RED)
    until("86-zoom-in-its-box", (.2, .5), DARK, 5)  # what's over the edge of the box isn't seen
    page("window.sully.postMessage(JSON.stringify({do: 'shape', shape: 'WHOLE'}))")
    home()
    settings_for("Your TV service")
    sees("runs out in 10 days", "the TV service says when it ends")
    sees("4 TVs can watch at once", "and how many can watch")
    look("87-service")
    shut()
    home()
    sees("Your TV service runs out in 10 days", "and Home warns that it's near")
    expect("exp_date" not in json.dumps(report()["heard"]) and not any("ends" in m for m in report()["heard"]), "the Pi isn't told")


def front():
    return "tv.sully" in "".join(l for l in adb("shell", "dumpsys", "activity", "activities").splitlines() if "ResumedActivity" in l)


def logo():
    """The logo in the corner of a full screen, only when it's turned on."""
    shown = lambda: page("!document.getElementById('mark').hidden")
    settings_for("Logo on", "On, for")
    channels()
    press(SELECT)
    end = time.time() + 20
    while not shown() and time.time() < end:
        time.sleep(1)
    expect(shown() is True, "the logo shows on a full screen")
    time.sleep(3)  # the pretend TV is slow to draw
    look("14c-logo")
    press(BACK, BACK)
    expect(shown() is False, "and not while the picture is in its box")
    settings_for("Logo on", "Off")
    home()


def who():
    """Who's watching is asked when the stick has been asleep, but not after popping out to another app."""
    asked = "Who’s watching?"
    order(told={**told, "people": [{"id": "a", "name": "Alex"}], "asks": {"usual": "ask", "owner": "a", "party": False, "pins": {}}, "faces": {"a": {"pic": "lakes"}}})
    sees(asked, "asks who's watching")
    look("29b-who")
    press(BACK)
    time.sleep(6)
    expect(asked not in words(), "back goes in as a guest")
    press(HOME)
    time.sleep(2)
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(6)
    expect(asked not in words(), "another app for a moment doesn't ask again")
    press(SLEEP)
    time.sleep(4)
    press(WAKE)
    sees(asked, "asks again when the stick wakes")
    look("29c-who-after-sleep")
    press(BACK)
    time.sleep(6)
    order(told={**told, "asks": None, "faces": None})
    time.sleep(3)


def child():
    """A child's own screen: only what was picked for them, whatever is pressed, until a grown-up types the PIN."""
    theirs = "Mia’s TV"
    mia = {**told, "show": "scene:logo", "people": [{"id": "a", "name": "Alex"}, {"id": "m", "name": "Mia", "kid": True}], "faces": {"m": {"pic": "lakes"}}, "leave": "2580",
           "asks": {"usual": "ask", "owner": "a", "party": False, "pins": {}},
           "kids": {"m": {"live": [{"n": 11, "name": "Pretend One"}], "films": [{"n": 51, "name": "A Pretend Film"}], "series": [], "videos": [{"id": "v1", "name": "Counting"}]}}}
    order(told=mia)
    sees("Who’s watching?", "asks again when there's a child")
    press(LEFT, LEFT, LEFT, RIGHT)
    look("60-who-with-a-child")
    press(SELECT)
    sees(theirs, "a child has their own screen")
    order(told={**mia, "who": "m"})
    time.sleep(3)
    look("61-child")
    press(BACK, BACK, LEFT, PLAY)
    expect(theirs in words(), "back and the rest stay on it")
    press(SELECT)
    until("62-child-channel", TOP, RED)
    press(DOWN)
    time.sleep(4)
    until("62b-still-theirs", TOP, RED, 5)
    order(gold=True)
    until("63-message-over-theirs", (.6, .04), (242, 182, 50))
    order(gold=False)
    press(BACK)
    sees(theirs, "back from a channel is their screen")
    order(todo=[{"do": "play", "kind": "live", "n": 12, "name": "Pretend Two"}])
    time.sleep(5)
    expect(theirs in words() and report()["watching"] == 0, "a channel that isn't theirs can't be sent to it")
    press(DOWN, RIGHT, SELECT)  # the films and then the videos are under the channels
    heard(lambda m: m.get("video") == "v1", "a video goes to the Pi's page")
    look("64-child-video")
    press(BACK)
    press(SLEEP)
    time.sleep(4)
    press(WAKE)
    sees(theirs, "it's still theirs when the stick wakes")
    press(HOME)
    time.sleep(2)
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    sees(theirs, "and after leaving with the Home button")
    press(MENU)
    sees("Grown-ups only", "the menu button asks for the PIN")
    look("65-child-pin")
    press(SELECT, SELECT, SELECT, SELECT)
    sees("That isn’t it", "a wrong one doesn't let them out")
    press(RIGHT, SELECT, DOWN, SELECT, DOWN, SELECT, DOWN, SELECT)
    sees("Who’s watching?", "the right one does")
    press(BACK)
    time.sleep(6)
    order(told={**told, "asks": None, "faces": None})
    time.sleep(3)


def opens():
    """Opens by itself when the stick wakes, and when it starts, but only when that's turned on."""
    settings_for("Open by itself")
    sees("needs a permission", "says when the stick won't let it open itself")
    adb("shell", "appops", "set", "tv.sully", "SYSTEM_ALERT_WINDOW", "allow")
    choose("On, when")
    time.sleep(1)
    look("29-opens")
    shut()
    press(HOME)
    time.sleep(2)
    expect(not front(), "Home leaves Sully")
    press(SLEEP)
    time.sleep(4)
    press(WAKE)
    time.sleep(8)
    expect(front(), "opens by itself when the stick wakes")
    music = lambda: [s for s in report()["said"] if s.startswith("music-")][-1:]
    expect(music() == ["music-on"], f"the Pi's music is back with the app: {music()}")
    press(HOME)
    time.sleep(2)
    expect(music() == ["music-null"], f"and stops when the app is left: {music()}")
    adb("root")
    adb("wait-for-device")
    print("     as if starting up:", adb("shell", "am", "broadcast", "-a", "android.intent.action.BOOT_COMPLETED", "-n", "tv.sully/.Started").strip()[-60:])
    time.sleep(10)
    expect(front(), "opens by itself when the stick starts")
    who()
    child()
    settings_for("Open by itself", "Off")
    shut()
    press(HOME)
    time.sleep(2)
    press(SLEEP)
    time.sleep(4)
    press(WAKE)
    time.sleep(6)
    expect(not front(), "stays away when it's off")
    adb("shell", "am", "start", "-n", "tv.sully/.MainActivity")
    time.sleep(3)


def without_pi():
    """Home without the Pi, when it stops answering, and with it again when it's back."""
    home()
    urllib.request.urlopen("http://localhost:8091/off")
    sees("will be back soon", "Home says so when the Pi is off", 120)
    until("28b-without-the-pi", TOP, DARK, 10)
    press(SELECT)  # the series from before, which opens on its next episode or carries on with this one
    time.sleep(3)
    if "The First" in words():
        press(SELECT)
    until("28c-playing-without-the-pi", (.9, .5), BLUE)
    home()
    sees("will be back soon", "back ends on Home")
    urllib.request.urlopen("http://localhost:8091/on")
    end = time.time() + 90
    while "will be back soon" in words() and time.time() < end:
        time.sleep(2)
    expect("will be back soon" not in words(), "and that goes when the Pi is back")
    look("28d-the-pi-is-back")


def broken():
    channels()
    press(DOWN, DOWN, SELECT)
    sees("isn’t playing", "a broken channel says so", 60)
    look("28-broken-channel")
    home()


def google():
    look("04-start")
    press(MENU)
    look("05-menu")
    press(MENU)
    colours("06-colours")
    sign_in(True)
    login_again()
    live()
    drops()
    press(BACK)  # the guide, and then Home, with the channel still on
    time.sleep(2)
    press(BACK)
    time.sleep(2)
    press(MENU)
    for one in ("Settings for this TV", "If something", "How it"):
        choose(one)
    sees("Without a stop", "says how it's going")
    look("18-how-its-going")
    shut()
    logo()
    dim_menus()
    panel()
    settings()
    saved_lists()
    film()
    guide_and_search()
    catch_up()
    broken()
    without_pi()
    opens()
    update()


def vlc():
    settings_for("If something", "Player", "VLC’s player")
    shut()
    colours("31-colours")
    sign_in(False)
    live()
    drops()
    film()
    catch_up()
    settings_for("If something", "Player", "without the video chip")
    shut()
    channels()
    press(SELECT)
    until("38-without-the-chip", IN_BOX, RED)
    shut()
    broken()


IN_BOX, TOP = (.3, .3), (.5, .02)  # inside a picture that fills the TV, and at the very top, above the tabs
ON_HOME, IN_GUIDE = (.7, .5), (.883, .21)  # where a channel carries on, on Home and in the guide
CORNER = (.84, .22)  # where the door camera shows over a full screen
YELLOW = (224, 192, 32)
DARK, PAGE, BLACK = (7, 7, 8), (122, 90, 154), (0, 0, 0)
try:
    begin()
    google() if sys.argv[2] == "google" else vlc()
    press(HOME)
    time.sleep(3)
    expect(report()["watching"] == 0, "leaving the app lets go of the channel")
    expect(report()["most"] == 1, f"never more than one at once: {report()['most']}")
    print("The Pi's page heard:", report()["said"])
    expect("music-null" in report()["said"] and "main" in report()["said"], "the Pi's music stops for a channel and comes back")
finally:
    log = adb("logcat", "-d")
    (PICTURES / "log.txt").write_text(log)
    print(*[line for line in log.splitlines() if "Sully" in line or "E AndroidRuntime" in line or "UnsatisfiedLink" in line][:40], sep="\n")
    expect("pretendpass" not in log and "pretenduser" not in log, "the login is not in the stick's log")
    # Android's own tool for reading the screen can crash too, which has nothing to do with the app.
    crashed = [k for k in re.findall(r"FATAL EXCEPTION: (.*)", log) if k.strip() != "UiAutomation"]
    expect(not crashed and "Fatal signal" not in log, f"nothing crashed {crashed or ''}")
print("\n".join(["", "WRONG:", *wrong] if wrong else ["", "All good"]))
sys.exit(bool(wrong))
