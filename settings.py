"""Local owner setup. No external scripts or cloud accounts."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
import json
import os
from pathlib import Path
import secrets
import hashlib
import re
import socket
import subprocess
import threading
import time
from zoneinfo import available_timezones
from urllib.request import urlopen
from urllib.parse import urlencode

import launches
import webpanel
from server import atomic,OUTLOOK_KM

ROOT = Path(__file__).parent
ZONES = sorted(z for z in available_timezones() if not z.startswith(("posix/","right/")))
DEFAULT = dict(title="Space Coast Launches", sites="12,27", zone="America/New_York",
               weather=True, visibility=True, place="South Vero Beach", lat=27.61, lon=-80.43,
               units="F",hour24=False,range_km=OUTLOOK_KM,dashboard=True,port=80,days=7,
               approach=True,minutes=10,night=True,nightStart="22:00",nightEnd="07:00",
               brightness=80,dayOnApproach=False)
NIGHT_KEYS=("night","nightStart","nightEnd","brightness","dayOnApproach")
CATALOG = "https://ll.thespacedevs.com/2.3.0/locations/"
NETWORKS = ("127.0.0.1","localhost","launchpi.local",socket.gethostname().lower(),
            socket.gethostname().lower()+".local")


def hardware():
    """Read only the Pi thermal sensor and documented firmware flags."""
    try:
        temp=int(Path("/sys/class/thermal/thermal_zone0/temp").read_text())/1000
        if not -50<=temp<=150:
            temp=None
    except (OSError,ValueError):
        temp=None
    flags=None
    try:
        response=subprocess.check_output(["/usr/bin/vcgencmd","get_throttled"],
                  stderr=subprocess.DEVNULL,text=True,timeout=2).strip()
        if response.startswith("throttled=0x"):
            flags=int(response.split("=")[1],16)
    except (OSError,subprocess.SubprocessError,ValueError):
        pass
    labels=["Undervoltage","CPU frequency capped","Throttling","Soft temperature limit"]
    def alerts(shift):
        if flags is None:
            return None
        return [label for i,label in enumerate(labels) if flags & (1<<(i+shift))]
    return dict(temp=temp,active=alerts(0),history=alerts(16))


def clean(options, choices):
    result = {}
    port=options.get("port",80)
    if not webpanel.valid_port(port):
        raise webpanel.PortError("Use port 80 or a browser-compatible port from 1024 to 65535.")
    if type(options.get("dashboard",True))!=bool:
        raise ValueError("Invalid dashboard setting")
    result.update(port=port,dashboard=options.get("dashboard",True))
    days=options.get("days",7)
    if type(days)!=int or not 4<=days<=16:
        raise ValueError("Forecast must span 4 to 16 days")
    result["days"]=days
    enabled=options.get("approach",True)
    minutes=options.get("minutes",10)
    if type(enabled)!=bool or type(minutes)!=int or not 1<=minutes<=60:
        raise ValueError("Choose a countdown start from 1 to 60 whole minutes.")
    result.update(approach=enabled,minutes=minutes)
    for key in NIGHT_KEYS:
        result[key]=options.get(key,DEFAULT[key])
    if any(type(result[k])!=bool for k in ("night","dayOnApproach")):
        raise ValueError("Invalid night mode switch.")
    if type(result["brightness"])!=int or not 10<=result["brightness"]<=100:
        raise ValueError("Choose night brightness from 10 to 100 percent.")
    for k in ("nightStart","nightEnd"):
        if not isinstance(result[k],str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",result[k]):
            raise ValueError("Choose valid start and end times.")
    if result["nightStart"]==result["nightEnd"]:
        raise ValueError("Choose different night start and end times.")
    for key,limit in (("title",38),("place",32)):
        value=options[key]
        if not isinstance(value,str) or not value.strip() or len(value)>limit or not value.isprintable():
            raise ValueError("Check display title and viewing location name.")
        result[key]=value.strip()
    result["sites"]=launches.locations(options["sites"])
    if not set(result["sites"].split(","))<=set(choices):
        raise ValueError("Select locations from the list.")
    if options["zone"] not in ZONES or type(options["weather"])!=bool:
        raise ValueError("Check time zone or weather setting.")
    if type(options["visibility"])!=bool or type(options["hour24"])!=bool or options["units"] not in ("F","C"):
        raise ValueError("Invalid preferences")
    result.update(zone=options["zone"],weather=options["weather"],visibility=options["visibility"],
                  hour24=options["hour24"],units=options["units"])
    radius=options.get("range_km",OUTLOOK_KM)
    if type(radius) not in (int,float) or not 1<=radius<=20016:
        raise ValueError("Invalid viewing range.")
    result["range_km"]=round(radius,6)
    for field,limit in (("lat",90),("lon",180)):
        n=options[field]
        if type(n) not in (int,float) or not -limit<=n<=limit:
            raise ValueError("Enter valid coordinates.")
        result[field]=round(n,8)
    return result


class LoginError(ValueError):
    """Safe error text for the local settings login."""


class SettingsConflict(ValueError):
    pass


def read_catalog(path):
    try:
        data=json.loads(path.read_text("utf8"))
        if (isinstance(data["items"],dict) and data["items"] and type(data["at"])==int
                and all(k.isdigit() and isinstance(v,str) and v for k,v in data["items"].items())):
            return data
    except (OSError,ValueError,KeyError,TypeError,RecursionError):
        pass
    return None


def password_key(password,salt):
    return hashlib.scrypt(password.encode("utf8"),salt=salt,n=32768,r=8,p=3,
                          maxmem=64*1024*1024,dklen=32)


class Settings:
    def __init__(self, folder):
        self.folder=folder
        self.changed=threading.Event()
        self.lock=threading.Lock()
        self.expiry=self.attempts=0
        self.pin=""
        self.sessions=set()
        self.login_file=folder/"login.json"
        self.mode="locked"
        self.failures=0
        self.wait_until=0
        try:
            login=json.loads(self.login_file.read_text("utf8"))
            if login=={"mode":"pin"}:
                self.mode="pin"
            elif login["mode"]=="password" and login["format"]=="scrypt-v1":
                self.salt=bytes.fromhex(login["salt"])
                self.digest=bytes.fromhex(login["digest"])
                if len(self.salt)==16 and len(self.digest)==32:
                    self.mode="password"
        except FileNotFoundError:
            self.mode="pin"
        except (OSError,ValueError,KeyError,TypeError,RecursionError):
            pass
        if self.mode=="locked":
            print("Settings login record unreadable. Local recovery required.",flush=True)
        self.options=DEFAULT.copy()
        self.health=lambda:None
        self.listener=None
        self.board=None
        self.initial_revision=self.revision=secrets.randbits(48)
        self.recovery=""
        self.catalog=(read_catalog(folder/"locations.json") or read_catalog(ROOT/"locations.json")
                      or {"at":0,"items":{"12":"Cape Canaveral SFS","27":"Kennedy Space Center"}})
        self.next_page=CATALOG+"?format=json&limit=100&ordering=name"
        self.pending={}
        self.retry=0
        self.lookup_after=0
        try:
            retry=json.loads((folder/"catalog.retry").read_text("utf8"))["until"]
            if type(retry)==int and 0<retry<4102444800:
                self.retry=retry
        except (OSError,ValueError,KeyError,TypeError,RecursionError):
            pass
        data=None
        try:
            data=json.loads((folder/"options.json").read_text("utf8"))
            for key in launches.locations(data["sites"]).split(","):
                if key not in self.catalog["items"]:
                    self.catalog["items"][key]="Location "+key+" (unlisted)"
                    self.recovery="A saved launch site is missing from the catalog. Its ID is still selected."
            self.options=clean(data,self.catalog["items"])
        except FileNotFoundError:
            pass
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError,OverflowError):
            # Recover independent preferences without silently opting back into sharing.
            if isinstance(data,dict):
                for key in DEFAULT:
                    if key in data and key not in ("nightStart","nightEnd"):
                        try:
                            self.options=clean(dict(self.options,**{key:data[key]}),self.catalog["items"])
                        except (ValueError,TypeError,AttributeError,OverflowError):
                            pass
                try:
                    times={k:data[k] for k in ("nightStart","nightEnd") if k in data}
                    self.options=clean(dict(self.options,**times),self.catalog["items"])
                except (ValueError,TypeError):
                    pass
            self.options.update(dashboard=False,weather=False,visibility=False)
            self.recovery="Some settings could not be restored. Sharing and weather are off. Review and save your settings."
            print(self.recovery,flush=True)

    def update_catalog(self,feed):
        # At most one page per 15 minutes, shared rate-limit state with LL2.
        now=time.time()
        if now-self.catalog["at"]<604800 or now<self.retry or time.monotonic()<feed.block:
            return
        self.retry=now+900
        try:
            atomic(self.folder/"catalog.retry",{"until":int(self.retry)+1})
            page=feed.get(self.next_page)
            for site in page["results"]:
                key=str(int(site["id"]))
                self.pending[key]=site["name"] or "Location "+key
            nxt=page.get("next")
            if nxt:
                if not nxt.startswith(CATALOG+"?"):
                    raise ValueError("Unexpected location link")
                self.next_page=nxt
                return
            if not self.pending or len(self.pending)!=int(page["count"]):
                raise ValueError("Incomplete location list")
            items=self.pending.copy()
            with self.lock:
                for key in self.options["sites"].split(","):
                    if key not in items:
                        items[key]=self.catalog["items"].get(key,key).removesuffix(" (unlisted)")+" (unlisted)"
                catalog={"at":int(now),"items":items}
                atomic(self.folder/"locations.json",catalog)
                self.catalog=catalog
            self.pending={}
            self.next_page=CATALOG+"?format=json&limit=100&ordering=name"
        except Exception as exc:
            print("Catalog refresh deferred",type(exc).__name__,flush=True)
            self.pending={}
            self.next_page=CATALOG+"?format=json&limit=100&ordering=name"

    def code(self):
        return self.pin if time.monotonic()<self.expiry else ""

    def issue_session(self):
        if len(self.sessions)>=16:
            self.sessions.clear()
        token=secrets.token_urlsafe(32)
        self.sessions.add(token)
        return {"token":token,"mode":self.mode}

    def verify_password(self,password):
        if time.monotonic()<self.wait_until:
            raise LoginError("Too many attempts. Wait one minute before trying again.")
        if (not isinstance(password,str) or not 1<=len(password)<=256 or
                not secrets.compare_digest(password_key(password,self.salt),self.digest)):
            self.failures+=1
            if self.failures>=5:
                self.failures=0
                self.wait_until=time.monotonic()+60
                raise LoginError("Too many attempts. Wait one minute before trying again.")
            raise LoginError("Incorrect dashboard password.")
        self.failures=0

    def change_login(self,data):
        # Called under the settings lock, after checking the owner session.
        mode=data.get("mode")
        if mode not in ("pin","password") or self.mode=="locked":
            raise LoginError("Select a login method.")
        if self.mode=="password":
            self.verify_password(data.get("current"))
        record={"mode":mode}
        if mode=="password":
            password=data.get("password")
            if data.get("ack") is not True:
                raise LoginError("Confirm the HTTP warning first.")
            if not isinstance(password,str) or not 15<=len(password)<=256 or not password.strip():
                raise LoginError("Use a unique password of 15 to 256 characters.")
            if password!=data.get("confirm"):
                raise LoginError("The two new passwords must match.")
            salt=secrets.token_bytes(16)
            digest=password_key(password,salt)
            record.update(format="scrypt-v1",salt=salt.hex(),digest=digest.hex())
        atomic(self.login_file,record)
        self.mode=mode
        self.salt,self.digest=(salt,digest) if mode=="password" else (None,None)
        self.expiry=self.attempts=self.failures=self.wait_until=0
        self.pin=""
        self.sessions.clear()
        return self.issue_session()

    def post(self,path,data,session):
        if path=="/login-mode":
            return {"mode":self.mode}
        if path=="/health":
            if session not in self.sessions:
                raise PermissionError
            return dict(pi={**hardware(),**webpanel.usage(),**webpanel.system_info(self.folder)},health=self.health())
        if path=="/search":
            if session not in self.sessions:
                raise PermissionError
            term=data["name"].strip()
            if not 2<=len(term)<=80 or time.monotonic()<self.lookup_after:
                raise ValueError("Enter a city and wait one second between searches.")
            self.lookup_after=time.monotonic()+1
            url="https://geocoding-api.open-meteo.com/v1/search?"+urlencode({"name":term,"count":8})
            with urlopen(url,timeout=7) as response:
                return {"places":json.loads(response.read(150000)).get("results",[])}
        with self.lock:
            if path=="/logout":
                self.sessions.discard(session)
                return {"ok":True}
            if path=="/pair":
                if self.mode!="pin":
                    raise LoginError("Display PIN is disabled. Reload to use the current login method.")
                if not self.code() and time.monotonic()>=self.expiry:
                    self.pin=f"{secrets.randbelow(1000000):06}"
                    self.expiry=time.monotonic()+120
                    self.attempts=0
                return {"ok":True}
            if path=="/unlock":
                if self.mode=="password":
                    self.verify_password(data.get("password"))
                    return self.issue_session()
                if self.mode!="pin":
                    raise LoginError("Login unavailable. Use local recovery on the Pi.")
                self.attempts+=1
                if not self.code() or self.attempts>6 or data.get("code")!=self.pin:
                    raise ValueError("Check the code on your display. Codes expire after two minutes.")
                self.expiry=0
                return self.issue_session()
            if session not in self.sessions:
                raise PermissionError
            if path=="/access":
                return self.change_login(data)
            if path=="/save":
                if data.get("revision",self.initial_revision)!=self.revision:
                    raise SettingsConflict("Settings changed in another tab or device. Your edits are still here. Reload before saving.")
                data.setdefault("port",self.options["port"])
                data.setdefault("dashboard",self.options["dashboard"])
                data.setdefault("days",self.options["days"])
                for key in ("approach","minutes",*NIGHT_KEYS):
                    data.setdefault(key,self.options[key])
                options=clean(data,self.catalog["items"])
                next_http=self.listener.prepare(options["port"]) if self.listener else None
                try:
                    atomic(self.folder/"options.json",options)
                except Exception:
                    if next_http:
                        next_http.server_close()
                    raise
                self.options=options
                self.revision+=1
                self.recovery=""
                if next_http:
                    self.listener.activate(next_http)
                self.changed.set()
            elif path!="/settings":
                raise ValueError("Unknown request")
            return dict(options=self.options,locations=self.catalog["items"],zones=ZONES,health=self.health(),
                        mode=self.mode,revision=self.revision,recovery=self.recovery)


def private(text):
    try:
        address=ip_address(text)
        return address.is_loopback or address.is_private
    except ValueError:
        return False


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(6)
        super().setup()

    def log_message(self,*args):
        pass

    def allowed(self):
        host=self.headers.get("Host","").lower()
        name=host.split(":")[0]
        return (private(self.client_address[0]) and (name in NETWORKS or private(name))
                and self.headers.get("Origin","http://"+host)=="http://"+host)

    def send(self,status,data,mime="application/json"):
        body=data if isinstance(data,bytes) else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed():
            return self.send(404,{})
        owner=self.server.owner
        if self.path in ("/settings/","/settings"):
            return self.send(200,(ROOT/"settings.html").read_bytes(),"text/html")
        if self.path=="/" and not owner.options["dashboard"]:
            self.send_response(302)
            self.send_header("Location","/settings/")
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            return
        if owner.options["dashboard"]:
            if self.path=="/":
                return self.send(200,(ROOT/"dashboard.html").read_bytes(),"text/html")
            if self.path=="/sky.png":
                return self.send(200,(ROOT/"sky.png").read_bytes(),"image/png")
            if self.path=="/night-sky.png":
                from draw import night_png
                return self.send(200,night_png(),"image/png")
            if self.path=="/display/data" and owner.board:
                paired=self.headers.get("X-Session","") in owner.sessions
                return self.send(200,webpanel.snapshot(owner.board,paired))
        self.send(404,b'<!doctype html><title>Display unavailable</title>Dashboard unavailable. <a href="/settings/">Settings</a>',"text/html")

    def do_POST(self):
        if not self.allowed() or self.headers.get("X-Launch-Setup")!="1":
            return self.send(403,{})
        try:
            length=int(self.headers["Content-Length"])
            if not 0<length<=32768:
                raise ValueError("Invalid request size")
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):
                raise ValueError("Invalid payload")
            if self.path=="/save" and type(data.get("revision"))!=int:
                raise SettingsConflict("Reload this page to use the updated settings form.")
            result=self.server.owner.post(self.path,data,self.headers.get("X-Session",""))
            self.send(200,result)
        except PermissionError:
            self.send(401,{"error":"Pair this browser to continue."})
        except LoginError as exc:
            self.send(400,{"error":str(exc)})
        except SettingsConflict as exc:
            self.send(409,{"error":str(exc),"conflict":True})
        except webpanel.PortError as exc:
            self.send(409,{"error":str(exc)})
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            self.send(400,{"error":"Check the code or settings and try again."})
        except OSError:
            self.send(500,{"error":"Could not save. Check storage."})


def start(owner):
    owner.listener=webpanel.Listener(owner,Handler)
    return owner.listener.start()
