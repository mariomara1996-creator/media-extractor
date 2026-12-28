#!/usr/bin/env python3
"""Server lokal për nxjerrjen e audios dhe videos nga rrjetet sociale (yt-dlp + ffmpeg).

Vetëm biblioteka standarde, Python 3.9+. Dëgjon në 127.0.0.1;
pajisjet e tjera në Wi-Fi hyjnë vetëm kur përdoruesi e ndez vetë, me PIN.
"""
import argparse
import hmac
import hashlib
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

ROOT = Path(__file__).resolve().parent
# Aplikacioni i paketuar i ruan mjetet jashtë vetes, sepse .app është vetëm për lexim.
HOME = Path(os.environ.get("MX_HOME", ROOT))
BIN = HOME / "bin"
IDLE_EXIT = 15 * 60
WIN = os.name == "nt"
EXE = ".exe" if WIN else ""
NO_WINDOW = {"creationflags": 0x08000000} if WIN else {}
MAX_PIN_TRIES = 10
WEB_DIR = HOME / "web-files"      # skedarët e vizitorëve nga interneti
WEB_KEEP = 2 * 3600               # fshihen pas kësaj kohe
WEB_JOBS_EACH, WEB_JOBS_ALL = 3, 20
WEB_SITES = ("youtube.com", "youtu.be", "instagram.com", "tiktok.com", "facebook.com", "fb.watch",
             "x.com", "twitter.com", "reddit.com", "redd.it", "vimeo.com", "soundcloud.com",
             "pinterest.com", "pin.it", "dailymotion.com", "twitch.tv", "threads.net", "threads.com",
             "snapchat.com", "linkedin.com", "tumblr.com", "bandcamp.com")
info_slots = threading.Semaphore(4)
OUT = Path(os.environ.get("YT_OUT", Path.home() / "Downloads" / "Media Extractor"))
MAX_PARALLEL = 2

AUDIO = {"mp3", "m4a", "aac", "opus", "ogg", "flac", "wav", "alac"}
VIDEO = {"mp4", "webm", "mkv", "mov", "avi", "flv"}
LOSSLESS = {"flac", "wav", "alac"}
COVER_OK = {"mp3", "m4a", "opus", "ogg", "flac", "alac", "mp4", "mkv", "mov"}
BITRATES = {"320", "256", "192", "128"}
HEIGHTS = {"2160", "1440", "1080", "720", "480", "360"}

jobs = {}
lock = threading.Lock()
slots = threading.Semaphore(MAX_PARALLEL)
setup = {"running": False, "step": "", "error": ""}
LIVE = ("queued", "starting", "downloading", "converting")
last_seen = time.time()


class BadRequest(Exception):
    pass


def missing_tools():
    return [t for t in ("yt-dlp", "ffmpeg", "ffprobe", "deno") if not (BIN / (t + EXE)).is_file()]


def is_public(host):
    """Refuzon adresat lokale dhe private."""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".local", ".localhost", ".internal"))


def run_setup(mode):
    try:
        if WIN:
            cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                   str(ROOT / "setup.ps1")] + (["-" + mode] if mode else [])
        else:
            cmd = ["/bin/bash", str(ROOT / "setup.sh")] + (["--" + mode] if mode else [])
        p = subprocess.Popen(cmd,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, MX_HOME=str(HOME)), **NO_WINDOW)
        for raw in p.stdout:
            setup["step"] = raw.decode("utf-8", "replace").strip()
        if p.wait() != 0:
            setup["error"] = "Instalimi dështoi te: %s. Kontrollo internetin dhe provo sërish." % (setup["step"] or "nisja")
    except OSError as e:
        setup["error"] = "Instalimi nuk u nis dot: %s" % e
    finally:
        setup["running"] = False


def start_setup(mode):
    with lock:
        if setup["running"]:
            return
        if any(j["state"] in LIVE for j in jobs.values()):
            raise BadRequest("Prit të mbarojnë shkarkimet, pastaj përditëso.")
        setup.update(running=True, step="", error="")
    threading.Thread(target=run_setup, args=(mode,), daemon=True).start()


def show_in_folder(path, select):
    if WIN:
        if select:
            subprocess.Popen('explorer /select,"%s"' % path)
        else:
            os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.run(["open", "-R", str(path)] if select else ["open", str(path)])
    else:
        subprocess.run(["xdg-open", str(Path(path).parent if select else path)])


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # UDP: zgjedh ndërfaqen, nuk dërgon asgjë
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


class Lan:
    """Serveri i dytë, për telefonat në të njëjtin Wi-Fi. I fikur si parazgjedhje."""

    def __init__(self):
        self.srv = None

    def start(self, port):
        if self.srv:
            return
        self.ip = lan_ip()
        if not self.ip or self.ip.startswith("127."):
            raise BadRequest("Kompjuteri nuk është i lidhur me Wi-Fi.")
        self.pin = "%06d" % secrets.randbelow(10 ** 6)
        self.sessions = set()
        self.tries = 0
        for p in range(port, port + 10):
            try:
                self.srv = Server((self.ip, p), LanHandler)
                break
            except OSError:
                continue
        else:
            raise BadRequest("Nuk u hap dot lidhja për telefonin.")
        self.url = "http://%s:%d" % (self.ip, p)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        if self.srv:
            srv, self.srv = self.srv, None
            srv.shutdown()
            srv.server_close()

    def state(self):
        if not self.srv:
            return {"on": False}
        return {"on": True, "url": self.url, "pin": self.pin, "locked": self.tries >= MAX_PIN_TRIES}


    def allows_host(self, host):
        return bool(self.srv) and host == self.url[7:]

    def try_code(self, code):
        with lock:
            if self.tries >= MAX_PIN_TRIES:
                return "Shumë prova të gabuara. Fike dhe ndize përsëri lidhjen në kompjuter."
            if not secrets.compare_digest(code.encode(), self.pin.encode()):
                self.tries += 1
                return "Kod i gabuar."
        return None


def reachable(url):
    try:
        urllib.request.urlopen(url, timeout=15).close()
        return True
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError):
        return False


class Web:
    """Hyrja nga interneti përmes Cloudflare Tunnel. I fikur si parazgjedhje.

    Nëse web.json ka "site" dhe "secret", adresa e re i njoftohet faqes së përhershme.
    """

    def __init__(self):
        self.srv = self.proc = self.awake = None
        self.on, self.url, self.error, self.sessions = False, "", "", set()
        self.salt = secrets.token_hex(16)
        self.path = HOME / "web.json"
        try:
            self.cfg = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            self.cfg = {}

    def save(self):
        HOME.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=1)

    def new_code(self):
        raw = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(10))
        self.cfg["code"] = raw[:5] + "-" + raw[5:]
        self.sessions.clear()
        self.save()
        if self.url:  # linku i vjetër personal duhet të bjerë menjëherë
            threading.Thread(target=self.announce, args=(self.url,), daemon=True).start()

    def clean_code(self):
        return self.cfg.get("code", "").replace("-", "")

    def file_token(self, job_id):
        """Lejon marrjen e një skedari të vetëm nga shfletuesi; bie kur ndryshon kodi."""
        return hmac.new((self.salt + self.clean_code()).encode(), job_id.encode(), "sha256").hexdigest()

    def start(self, port):
        if self.on:
            return
        tool = BIN / ("cloudflared" + EXE)
        if not tool.is_file():
            raise BadRequest("Mungon cloudflared.")
        for p in range(port, port + 10):
            try:
                self.srv = Server(("127.0.0.1", p), WebHandler)
                break
            except OSError:
                continue
        else:
            raise BadRequest("Nuk u hap dot lidhja me internetin.")
        if not self.cfg.get("code"):
            self.new_code()
        self.on, self.url, self.error = True, "", ""
        self.cfg["on"] = True
        self.save()
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        threading.Thread(target=self.keep_tunnel, args=(str(tool), p), daemon=True).start()
        if sys.platform == "darwin":  # Mac-u nuk fle sa kohë linku është i ndezur
            self.awake = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])

    def keep_tunnel(self, tool, port):
        while self.on:
            try:
                proc = self.proc = subprocess.Popen(
                    [tool, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % port],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **NO_WINDOW)
            except OSError as e:
                self.error = "Lidhja nuk u nis dot: %s" % e
                return
            if not self.on:
                proc.terminate()
            found = ""
            for raw in proc.stderr:
                line = raw.decode("utf-8", "replace")
                m = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com", line)
                if m:
                    found = m.group(0)
                if found and not self.url and "Registered tunnel connection" in line:
                    self.url, self.error = found, ""
                    self.announce(found)
            proc.wait()
            self.url = ""
            if self.on:
                self.error = "Lidhja me internetin u ndërpre. Po provoj përsëri."
                time.sleep(10)

    def watch(self):
        """Pas gjumit të kompjuterit adresa mund të vdesë pa u mbyllur programi: atëherë merret një e re."""
        bad, since, last = 0, 0, ""
        while True:
            time.sleep(30)
            url, proc = self.url, self.proc
            if url != last:
                bad, since, last = 0, time.time(), url
            if not self.on or not url or time.time() - since < 90:  # adresa e re do pak kohë
                continue
            if reachable(url):
                bad = 0
            elif reachable(self.cfg.get("site") or "https://www.cloudflare.com"):  # interneti punon, adresa jo
                bad += 1
            if bad >= 3 and url == self.url and proc:
                bad = 0
                proc.kill()

    def announce(self, url):
        site, secret = self.cfg.get("site"), self.cfg.get("secret")
        if not site or not secret:
            return
        for wait in (0, 3, 10, 30):
            time.sleep(wait)
            if url and url != self.url:
                return
            try:
                req = urllib.request.Request(
                    site + "/api/register", data=json.dumps({"url": url, "key": hashlib.sha256(self.clean_code().encode()).hexdigest()}).encode(),
                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + secret})
                with urllib.request.urlopen(req, timeout=15):
                    self.error = ""
                    return
            except OSError as e:
                self.error = "Adresa e përhershme nuk u përditësua (%s)." % e

    def stop(self, forget=True):
        if not self.on:
            return
        self.on, self.url, self.error = False, "", ""
        if forget:
            self.cfg["on"] = False
            self.save()
        for p in (self.proc, self.awake):
            if p and p.poll() is None:
                p.terminate()
        srv, self.srv = self.srv, None
        srv.shutdown()
        srv.server_close()
        self.sessions.clear()

    def state(self):
        return {"on": self.on, "ready": bool(self.url), "url": self.cfg.get("site") or self.url,
                "link": "%s/#hyr=%s" % (self.cfg["site"], self.cfg.get("code", "")) if self.cfg.get("site") else "",
                "code": self.cfg.get("code", ""), "error": self.error,
                "installed": (BIN / ("cloudflared" + EXE)).is_file()}

    def allows_host(self, host):
        return bool(self.url) and host == self.url[8:]

    def try_code(self, code):
        # Rreth 49 bit: nuk gjendet me prova. Pa bllokim, që askush të mos i mbyllë derën të tjerëve.
        clean = re.sub(r"[^A-Z0-9]", "", code.upper())
        if secrets.compare_digest(clean.encode(), self.clean_code().encode()):
            return None
        time.sleep(0.5)
        return "Kod i gabuar."


lan = Lan()
web = Web()


def clean_web_files():
    """Fshin skedarët e vizitorëve kur u kalon koha."""
    now = time.time()
    with lock:
        old = [j for j in jobs.values() if j["web"] and j["state"] not in LIVE and now - j["created"] > WEB_KEEP]
        for j in old:
            del jobs[j["id"]]
    for j in old:
        shutil.rmtree(str(WEB_DIR / j["id"]), ignore_errors=True)


def quit_when_idle(srv):
    """Mbyllet vetë kur faqja është mbyllur prej kohësh dhe s'ka punë në vazhdim."""
    while True:
        time.sleep(30)
        clean_web_files()
        busy = web.on or setup["running"] or any(j["state"] in LIVE for j in list(jobs.values()))
        if not busy and time.time() - last_seen > IDLE_EXIT:
            srv.shutdown()
            return


def already_running(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/state" % port, timeout=2) as r:
            return json.load(r).get("app") == "media-extractor"
    except (OSError, ValueError):
        return False


def check_url(raw):
    url = (raw or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    try:
        p = urlparse(url)
        host = p.hostname
    except ValueError:
        host = None
    if not host or p.scheme not in ("http", "https") or not is_public(host.lower()):
        raise BadRequest("Ky nuk është link i vlefshëm. Kopjo linkun e plotë të videos dhe ngjite këtu.")
    return url


def is_playlist_only(url):
    p = urlparse(url)
    return p.path == "/playlist" and "list" in parse_qs(p.query)


def base_cmd():
    return [str(BIN / ("yt-dlp" + EXE)), "--ignore-config", "--no-colors", "--encoding", "utf-8",
            "--ffmpeg-location", str(BIN), "--js-runtimes", "deno:%s" % (BIN / ("deno" + EXE))]


def build_args(fmt, quality, playlist, folder=None, mute=False):
    """Argumentet e yt-dlp për një format dhe cilësi."""
    if fmt in AUDIO:
        source = {
            "m4a": "ba[ext=m4a]/ba/b", "aac": "ba[ext=m4a]/ba/b",
            "opus": "ba[acodec=opus]/ba/b",
        }.get(fmt, "ba/b")
        args = ["-f", source, "-x", "--audio-format", {"ogg": "vorbis"}.get(fmt, fmt)]
        if fmt not in LOSSLESS:
            if quality not in BITRATES:
                raise BadRequest("Cilësi audio e panjohur.")
            args += ["--audio-quality", quality + "K"]
        if fmt in ("opus", "ogg"):
            # Këta kodues e refuzojnë 320 kbps për zë mono ose frekuencë të ulët.
            args += ["--ppa", "ExtractAudio:-ac 2 -ar 48000"]
        elif fmt == "alac":
            args += ["--ppa", "ExtractAudio:-c:a alac"]
    elif fmt in VIDEO:
        if quality != "best" and quality not in HEIGHTS:
            raise BadRequest("Rezolucion i panjohur.")
        # "res" është përmasa më e vogël, ndaj 1080p vlen edhe për video vertikale.
        res = "res" if quality == "best" else "res:" + quality
        # Pa zë: vetëm pista e videos. Kur faqja i ka të bashkuara, zërin e heq strip_audio.
        generic = "bv/b" if mute else "bv*+ba/b"
        webm = "bv[ext=webm]/" if mute else "bv*[ext=webm]+ba[ext=webm]/"
        mov = "bv[vcodec^=avc1]/" if mute else "bv*[vcodec^=avc1]+ba[ext=m4a]/"
        if fmt == "webm":
            args = ["-f", webm + generic, "-S", res,
                    "--merge-output-format", "webm/mkv", "--recode-video", "webm"]
        elif fmt == "mov":
            args = ["-f", mov + "b[vcodec^=avc1]/" + generic, "-S", res,
                    "--merge-output-format", "mov/mkv", "--recode-video", "mov"]
        elif fmt == "avi":
            args = ["-f", generic, "-S", res + ",vcodec:h264", "--merge-output-format", "mkv",
                    "--recode-video", "avi",
                    "--ppa", "VideoConvertor:-c:v mpeg4 -vtag XVID -q:v 3 -c:a libmp3lame -b:a 192k"]
        elif fmt == "flv":
            args = ["-f", generic, "-S", res + ",vcodec:h264", "--merge-output-format", "mkv",
                    "--recode-video", "flv",
                    "--ppa", "VideoConvertor:-c:v libx264 -crf 20 -c:a aac -ar 44100"]
        else:
            # Rezolucioni më i lartë, pastaj H.264/AAC që hapen kudo.
            args = ["-f", generic, "-S", res + ",vcodec:h264,acodec:aac",
                    "--merge-output-format", fmt, "--remux-video", fmt]
    else:
        raise BadRequest("Format i panjohur.")

    if fmt not in ("aac", "wav"):
        args.append("--embed-metadata")
    if fmt in COVER_OK:
        args += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]

    label = fmt if fmt in LOSSLESS else quality
    if mute and fmt in VIDEO:
        label += " pa zë"
    name = "%(title).150B [%(id)s] " + label + ".%(ext)s"
    if playlist:
        name = "%(playlist_title,playlist_id|Playlist).100B/%(playlist_index|0)03d - " + name
    return args + ["--yes-playlist" if playlist else "--no-playlist",
                   "-P", str(folder or OUT), "-o", name]


def friendly_error(text):
    low = text.lower()
    rules = [
        ("private video", "Kjo video është private."),
        ("confirm your age", "Kjo video ka kufizim moshe dhe kërkon hyrje në llogari."),
        ("not a bot", "Faqja po kërkon verifikim. Prit pak dhe provo sërish."),
        ("unsupported url", "Kjo faqe nuk mbështetet, ose linku nuk çon te një video."),
        ("no video", "Nuk ka video në këtë postim."),
        ("requested format is not available", "Ky postim nuk e ka këtë lloj. Provo një format tjetër."),
        ("log in", "Ky postim kërkon hyrje në llogari. Punojnë vetëm postimet publike."),
        ("login", "Ky postim kërkon hyrje në llogari. Punojnë vetëm postimet publike."),
        ("cookies", "Ky postim kërkon hyrje në llogari. Punojnë vetëm postimet publike."),
        ("members-only", "Kjo video është vetëm për anëtarët e kanalit."),
        ("drm", "Kjo video është e mbrojtur me DRM dhe nuk mund të shkarkohet."),
        ("not available in your country", "Kjo video nuk lejohet në vendin tënd."),
        ("video unavailable", "Kjo video nuk është e disponueshme."),
        ("failed to resolve", "Nuk ka lidhje me internetin."),
        ("unable to obtain file audio codec", "Kjo video nuk ka zë, ndaj nuk nxirret audio. Zgjidh Video."),
        ("no space left", "Disku është plot."),
        ("403", "Faqja e refuzoi shkarkimin. Kliko Përditëso mjetet dhe provo sërish."),
    ]
    for key, msg in rules:
        if key in low:
            return msg
    errors = [l for l in text.splitlines() if "ERROR" in l]
    return (errors[-1] if errors else text.strip()[-300:] or "Gabim i panjohur.")[:300]


def fetch_info(url):
    cmd = base_cmd() + ["-J", "--flat-playlist", "--no-playlist", "--", url]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           stdin=subprocess.DEVNULL, timeout=120, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise BadRequest("Faqja nuk u përgjigj në kohë. Provo sërish.")
    if r.returncode != 0:
        raise BadRequest(friendly_error(r.stderr.decode("utf-8", "replace")))
    d = json.loads(r.stdout.decode("utf-8", "replace"))
    playlist = d.get("_type") == "playlist"
    thumbs = d.get("thumbnails") or []
    return {
        "url": url,
        "title": d.get("title") or "Pa titull",
        "site": (d.get("extractor_key") or "").replace("Tab", ""),
        "channel": d.get("channel") or d.get("uploader") or "",
        "duration": d.get("duration"),
        "thumbnail": d.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None),
        "heights": sorted({min(f["height"], f.get("width") or f["height"]) for f in d.get("formats") or []
                           if f.get("height") and f.get("vcodec") not in (None, "none")}, reverse=True),
        "isPlaylist": playlist,
        "count": len(d.get("entries") or []) if playlist else None,
        "inPlaylist": not playlist and "list" in parse_qs(urlparse(url).query),
    }


def number(s):
    try:
        return float(s)
    except ValueError:
        return None


def handle_line(job, line):
    if line.startswith("@@P|"):
        _, done, total, est, speed, eta = (line.split("|") + [""] * 6)[:6]
        done, total = number(done), number(total) or number(est)
        job["state"] = "downloading"
        job["percent"] = min(100, round(100 * done / total, 1)) if done and total else None
        job["speed"] = speed.strip()
        job["eta"] = eta.strip()
    elif line.startswith("@@C|"):
        job.update(state="converting", percent=None, speed="", eta="")
    elif line.startswith("@@F|"):
        job["files"].append(line[4:])
    elif line:
        job["log"] = (job["log"] + line + "\n")[-4000:]


def stop_process(proc):
    if WIN:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NO_WINDOW)
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def strip_audio(job):
    """Heq zërin pa rikoduar videon, nëse skedari ka ende zë."""
    for name in job["files"]:
        src = Path(name)
        probe = subprocess.run([str(BIN / ("ffprobe" + EXE)), "-v", "error", "-select_streams", "a",
                                "-show_entries", "stream=index", "-of", "csv=p=0", str(src)],
                               stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60, **NO_WINDOW)
        if probe.returncode == 0 and not probe.stdout.strip():
            continue
        tmp = src.with_name("pa-ze-" + job["id"] + src.suffix)
        try:
            subprocess.run([str(BIN / ("ffmpeg" + EXE)), "-v", "error", "-y", "-i", str(src), "-map", "0",
                            "-map", "-0:a", "-c", "copy", str(tmp)],
                           stdin=subprocess.DEVNULL, check=True, timeout=1800, **NO_WINDOW)
            os.replace(str(tmp), str(src))
        finally:
            if tmp.exists():
                tmp.unlink()


def run_job(job, args):
    with slots:
        with lock:
            if job["cancelled"]:
                return
            job["state"] = "starting"
        cmd = base_cmd() + args + [
            "--newline", "--progress", "--no-overwrites", "--no-mtime",
            "--progress-template",
            "download:@@P|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|"
            "%(progress.total_bytes_estimate)s|%(progress._speed_str)s|%(progress._eta_str)s",
            "--progress-template", "postprocess:@@C|%(progress.postprocessor)s",
            "--print", "after_move:@@F|%(filepath)s", "--", job["url"]]
        try:
            (WEB_DIR / job["id"] if job["web"] else OUT).mkdir(parents=True, exist_ok=True)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, start_new_session=True,
                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"), **NO_WINDOW)
        except OSError as e:
            job.update(state="error", error="Nuk u nis dot: %s" % e)
            return
        with lock:
            job["proc"] = proc
            if job["cancelled"]:
                stop_process(proc)
        for raw in proc.stdout:
            handle_line(job, raw.decode("utf-8", "replace").strip())
        code = proc.wait()
        if job["mute"] and job["files"] and not job["cancelled"]:
            job.update(state="converting", percent=None, speed="", eta="")
            try:
                strip_audio(job)
            except (OSError, subprocess.SubprocessError):
                code, job["files"], job["log"] = 1, [], "Zëri nuk u hoq dot nga videoja."
        with lock:
            job["proc"] = None
            job["speed"] = job["eta"] = ""
            if job["cancelled"]:
                job["state"] = "cancelled"
            elif code == 0 and job["files"]:
                job.update(state="done", percent=100)
            elif job["files"]:
                job.update(state="done", percent=100,
                           error="Disa video u anashkaluan.")
            else:
                job.update(state="error", error=friendly_error(job["log"]))


def check_web_url(url):
    host = urlparse(url).hostname.lower()
    if not any(host == s or host.endswith("." + s) for s in WEB_SITES):
        raise BadRequest("Kjo faqe nuk mbështetet nga linku publik.")
    return url


def start_job(data, owner="", is_web=False):
    url = check_url(data.get("url"))
    fmt, quality = str(data.get("format")), str(data.get("quality"))
    playlist = bool(data.get("playlist")) or is_playlist_only(url)
    job_id = uuid.uuid4().hex
    mute = bool(data.get("mute")) and fmt in VIDEO
    if is_web:
        check_web_url(url)
        if playlist:
            raise BadRequest("Nga ky link shkarkohet një video në herë, jo playlista.")
        args = build_args(fmt, quality, False, WEB_DIR / job_id, mute) + [
            "--max-filesize", "2G", "--match-filters", "!is_live & duration<=?10800"]
    else:
        args = build_args(fmt, quality, playlist, None, mute)
    job = {"id": job_id, "owner": owner, "web": is_web, "mute": mute, "url": url, "title": str(data.get("title") or url)[:300],
           "format": fmt, "quality": "" if fmt in LOSSLESS else quality,
           "state": "queued", "percent": None, "speed": "", "eta": "", "error": "",
           "files": [], "log": "", "cancelled": False, "proc": None, "created": time.time()}
    with lock:
        if is_web:
            live = [j for j in jobs.values() if j["web"] and j["state"] in LIVE]
            if len(live) >= WEB_JOBS_ALL or sum(j["owner"] == owner for j in live) >= WEB_JOBS_EACH:
                raise BadRequest("Prit të mbarojnë shkarkimet e tjera, pastaj provo sërish.")
        jobs[job_id] = job
    threading.Thread(target=run_job, args=(job, args), daemon=True).start()
    return public(job)


def public(job):
    out = {k: job[k] for k in ("id", "title", "format", "quality", "mute", "state",
                               "percent", "speed", "eta", "error")}
    out["files"] = [Path(f).name for f in job["files"]]
    return out


def cancel_job(job):
    with lock:
        if job["state"] in ("done", "error", "cancelled"):
            return
        job["cancelled"] = True
        job["state"] = "cancelled"
        if job["proc"]:
            stop_process(job["proc"])


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Në Windows ky opsion do të lejonte dy programe në të njëjtin port.
    allow_reuse_address = not WIN


class Handler(BaseHTTPRequestHandler):
    remote = False
    session = ""
    is_web = False

    def find_job(self, job_id):
        """Vizitori sheh vetëm shkarkimet e veta; kompjuteri i sheh të gjitha."""
        job = jobs.get(str(job_id))
        return job if job and (not self.remote or job["owner"] == self.session) else None

    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, query):
        """Dërgon një skedar të gatshëm te pajisja, me mbështetje për Range."""
        q = parse_qs(query)
        job = self.find_job(q.get("id", [""])[0])
        try:
            path = Path(job["files"][int(q.get("n", ["0"])[0])])
            f = path.open("rb")
        except (TypeError, IndexError, ValueError, OSError):
            return self.send(404, {"error": "Skedari nuk u gjet."})
        with f:
            size = os.fstat(f.fileno()).st_size
            start, end, code = 0, size - 1, 200
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes=") and "," not in rng:
                a, _, b = rng[6:].partition("-")
                try:
                    if a:
                        start, end = int(a), min(int(b), size - 1) if b else size - 1
                    else:
                        start = max(0, size - int(b))
                    code = 206
                except ValueError:
                    start, end, code = 0, size - 1, 200
                if code == 206 and not 0 <= start <= end:
                    return self.send(416, {"error": "Range"}, extra=[("Content-Range", "bytes */%d" % size)])
            self.send_response(code)
            self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            if code == 206:
                self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(path.name, safe=""))
            self.end_headers()
            f.seek(start)
            left = end - start + 1
            try:
                while left:
                    chunk = f.read(min(left, 262144))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except OSError:
                self.close_connection = True

    def local_only(self):
        """Mbron nga DNS rebinding: pranon vetëm adresa lokale."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0]
        if host in ("127.0.0.1", "localhost"):
            return True
        self.send(403, {"error": "Nuk lejohet."})
        return False

    def do_GET(self):
        if not self.local_only():
            return
        path = urlparse(self.path).path
        global last_seen
        last_seen = time.time()
        if path == "/":
            self.send(200, (ROOT / "static" / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            with lock:
                items = sorted(jobs.values(), key=lambda j: -j["created"])
                body = {"app": "media-extractor", "setup": dict(setup), "missing": missing_tools(), "folder": str(OUT).replace(str(Path.home()), "~", 1),
                        "jobs": [public(j) for j in items if self.find_job(j["id"])]}
            if self.is_web:
                for j in body["jobs"]:
                    j["token"] = web.file_token(j["id"])
            body["remote"] = self.remote
            body["finder"] = "Shfaq në Finder" if sys.platform == "darwin" else "Shfaq në dosje"
            if self.remote:
                body["folder"] = ""
            else:
                body["lan"] = lan.state()
                body["web"] = web.state()
            self.send(200, body)
        elif path == "/api/file":
            self.send_file(urlparse(self.path).query)
        else:
            self.send(404, {"error": "Nuk u gjet."})

    def do_POST(self):
        if not self.local_only():
            return
        # Kërkesat JSON nga faqe të tjera bllokohen nga CORS i shfletuesit.
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            return self.send(415, {"error": "Pritet JSON."})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 <= size <= 65536:
                raise BadRequest("Kërkesë shumë e madhe.")
            data = json.loads(self.rfile.read(size) or b"{}")
            if not isinstance(data, dict):
                raise BadRequest("Kërkesë e pavlefshme.")
            self.send(200, self.route(urlparse(self.path).path, data))
        except BadRequest as e:
            self.send(400, {"error": str(e)})
        except ValueError:
            self.send(400, {"error": "Kërkesë e pavlefshme."})

    def route(self, path, data):
        if self.remote and path not in ("/api/info", "/api/download", "/api/cancel"):
            raise BadRequest("Kjo bëhet vetëm nga kompjuteri.")
        if path == "/api/lan":
            if data.get("on"):
                lan.start(self.server.server_port + 100)
            else:
                lan.stop()
            return {}
        if path == "/api/web":
            if data.get("install"):
                start_setup("web")
            elif data.get("newCode"):
                web.new_code()
            elif data.get("on"):
                web.start(self.server.server_port + 200)
            else:
                web.stop()
                threading.Thread(target=web.announce, args=("",), daemon=True).start()
            return {}
        if path in ("/api/info", "/api/download") and missing_tools():
            raise BadRequest("Instalo mjetet fillimisht.")
        if path in ("/api/info", "/api/download") and setup["running"]:
            raise BadRequest("Prit të mbarojë instalimi i mjeteve.")
        if path == "/api/setup":
            start_setup("update" if data.get("update") else "")
            return {}
        if path == "/api/quit":
            threading.Timer(0.3, self.server.shutdown).start()
            return {}
        if path == "/api/info":
            url = check_url(data.get("url"))
            if self.is_web:
                check_web_url(url)
            with info_slots:
                return fetch_info(url)
        if path == "/api/download":
            return start_job(data, self.session, self.is_web)
        if path == "/api/clear":
            with lock:
                for k in [k for k, j in jobs.items() if j["state"] not in LIVE and not j["web"]]:
                    del jobs[k]
            return {}
        if path == "/api/folder":
            OUT.mkdir(parents=True, exist_ok=True)
            show_in_folder(OUT, False)
            return {}
        job = self.find_job(data.get("id"))
        if not job:
            raise BadRequest("Shkarkimi nuk u gjet.")
        if path == "/api/cancel":
            cancel_job(job)
            return {}
        if path == "/api/reveal":
            if not job["files"] or not Path(job["files"][-1]).exists():
                raise BadRequest("Skedari nuk është më aty.")
            show_in_folder(job["files"][-1], True)
            return {}
        raise BadRequest("Veprim i panjohur.")


class LanHandler(Handler):
    remote = True
    gate = lan
    cookie_extra = ""

    def local_only(self):
        if not self.gate.allows_host(self.headers.get("Host", "")):
            self.send(403, {"error": "Nuk lejohet."})
            return False
        for c in self.headers.get("Cookie", "").split(";"):
            name, _, value = c.strip().partition("=")
            if name == "mx" and value in self.gate.sessions:
                self.session = value
                return True
        path = urlparse(self.path).path
        if self.command == "GET" and path == "/":
            self.send(200, (ROOT / "static" / "pin.html").read_bytes(), "text/html; charset=utf-8")
        elif self.command == "POST" and path == "/api/pin":
            self.check_pin()
        else:
            self.send(401, {"error": "Shkruaj kodin përsëri."})
        return False

    def check_pin(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            pin = json.loads(self.rfile.read(size if 0 <= size < 1000 else 0))["pin"]
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "Kërkesë e pavlefshme."})
        problem = self.gate.try_code(str(pin).strip())
        if problem:
            return self.send(403, {"error": problem})
        session = secrets.token_urlsafe(24)
        self.gate.sessions.add(session)
        self.send(200, {}, extra=[("Set-Cookie", "mx=%s; HttpOnly; SameSite=Lax; Path=/%s" % (session, self.cookie_extra))])


class WebHandler(LanHandler):
    gate = web
    is_web = True
    cookie_extra = "; Secure; Max-Age=2592000"

    def local_only(self):
        """Faqja e përhershme hyn me kodin në kokë; skedarët merren me një çelës për secilin."""
        if self.gate.allows_host(self.headers.get("Host", "")):
            u = urlparse(self.path)
            who, key = self.headers.get("X-Who", ""), self.headers.get("X-Key", "")
            if key and re.fullmatch(r"[a-f0-9]{32}", who) and not self.gate.try_code(key):
                self.session = "w" + who
                return True
            if self.command == "GET" and u.path == "/api/file":
                q = parse_qs(u.query)
                job, token = jobs.get(q.get("id", [""])[0]), q.get("t", [""])[0]
                if job and job["web"] and hmac.compare_digest(token.encode(), self.gate.file_token(job["id"]).encode()):
                    self.session = job["owner"]
                    return True
        return super().local_only()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    if already_running(a.port):
        if not a.no_open:
            webbrowser.open("http://127.0.0.1:%d" % a.port)
        return
    for port in range(a.port, a.port + 10):
        try:
            srv = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    else:
        raise SystemExit("Nuk u gjet asnjë port i lirë.")
    url = "http://127.0.0.1:%d" % port
    print("Hapur në %s  (Ctrl+C për ta mbyllur)" % url, flush=True)
    if not a.no_open:
        webbrowser.open(url)
    shutil.rmtree(str(WEB_DIR), ignore_errors=True)  # mbetje nga hapja e mëparshme
    threading.Thread(target=web.watch, daemon=True).start()
    if web.cfg.get("on"):
        try:
            web.start(port + 200)
        except BadRequest as e:
            web.error = str(e)

    def on_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    threading.Thread(target=quit_when_idle, args=(srv,), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        lan.stop()
        web.stop(forget=False)
        for j in list(jobs.values()):
            cancel_job(j)


if __name__ == "__main__":
    main()
