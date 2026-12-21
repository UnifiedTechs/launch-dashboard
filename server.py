"""Shared schedule and weather polling for the native display."""

from email.utils import parsedate_to_datetime

import json
import math
import os
from pathlib import Path
import subprocess

import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import launches
import signals_launch
import weather

ROOT = Path(__file__).resolve().parent
CACHE = Path(os.getenv("DISPLAY_CACHE", ROOT / ".cache"))
LAUNCH_TTL = int(os.getenv("LAUNCH_TTL",1800))
FAR_TTL = int(os.getenv("FAR_TTL",2700))
OUTLOOK_KM = 300
LAUNCH_REQUEST_LIMIT = 12
ACTIVE_LIMIT = 14
# Last check is due just before T+5 to allow for the worker's 10-second tick.
CHECKPOINTS = (-600,-300,-180,-60,60,290)


def tracking(data,sites,now):
    if not data or not data["value"] or data.get("sites","12,27")!=sites:
        return False
    first=data["value"][0]
    target=first.get("target")
    return bool(target and not first.get("result") and -600<=now-target<=300)


def next_check(data,sites,now,used):
    if not data or not data["value"] or data.get("sites","12,27")!=sites:
        return None
    row=data["value"][0]
    t=row.get("target")
    if not t or row.get("result") or now>t+300:
        return None
    last=data["at"]
    # A reported hold must not suppress the T-3 or T-1 status checks.
    return next((t+dt for dt in CHECKPOINTS if t+dt>last),None)



def outlook_range(opts):
    km=opts.get("range_km",OUTLOOK_KM)
    return f"{round(km/weather.KM_PER_MILE)} miles" if opts["units"]=="F" else f"{round(km)} km"


WEATHER_TTL = int(os.getenv("WEATHER_TTL",7200))
CLEAR = int(os.getenv("CLEAR",35))
OBSCURED = int(os.getenv("OBSCURED",75))


def synchronized():
    try:
        return subprocess.check_output(
            ["timedatectl","show","-p","NTPSynchronized","--value"],
            timeout=4, stderr=subprocess.DEVNULL).strip()==b"yes"
    except (OSError, subprocess.SubprocessError):
        return False


def near(rows,now):
    if not rows:
        return False
    first=rows[0]
    return first["held"] or bool(first["target"] and first["target"]-now<=86400)


def lifetime(rows,now):
    return LAUNCH_TTL if near(rows,now) else FAR_TTL


def weather_interval(data,sites,now):
    """Seconds between weather checks for the next usable launch target."""
    if not data or data.get("sites","12,27")!=sites or not data["value"]:
        return 1800
    rows=data["value"]
    event=rows[0]
    if event.get("result") or event["held"] or not event["target"] or old(data,now,lifetime(rows,now)):
        return 1800
    remaining=event["target"]-now
    if 0<remaining<=3600:
        return 300
    if 3600<remaining<=21600:
        return 900
    return 1800


def valid_value(value, forecast):
    def number(n):
        return type(n) in (float,int) and math.isfinite(n)

    def coords(p):
        return (isinstance(p,list) and len(p)==2 and all(map(number,p))
                and -90<=p[0]<=90 and -180<=p[1]<=180)

    if not isinstance(value,list):
        return False
    if forecast=="local":
        return (len(value) in (3,4) and (len(value)==3 or (type(value[3])==int and 0<=value[3]<4102444800))
                and coords(value[0]) and number(value[1])
                and -120<=value[1]<=80 and type(value[2])==int and 0<=value[2]<=99)
    if forecast=="weather":
        if len(value)!=3 or not coords(value[2]) or not coords(value[0]) or not isinstance(value[1],dict):
            return False
        hours = sorted(map(int,value[1]))
        if (not 96<=len(hours)<=384 or len(hours)%24 or hours[0]%3600
                or hours!=list(range(hours[0],hours[0]+len(hours)*3600,3600))):
            return False
        for h in hours:
            row = value[1][str(h)]
            if not isinstance(row,list) or len(row)!=3:
                return False
            for point in row:
                if point is None:
                    continue
                if (not isinstance(point,list) or len(point)!=6 or
                        any(v is not None and (not number(v) or v<0 or (i<3 and v>100))
                            for i,v in enumerate(point))):
                    return False
        return True
    for e in value:
        if not isinstance(e,dict) or type(e["held"])!=bool:
            return False
        if type(e.get("id")) not in (str,int) or not str(e["id"]).strip():
            return False
        if not all(isinstance(e[k],str) and 0<len(e[k])<=1024 for k in
                   ("name","rocket","facility","pad","status")):
            return False
        if e.get("webcast") is not None and not launches.valid_webcast(e["webcast"]):
            return False
        if e.get("probability") is not None and launches.probability(e["probability"]) is None:
            return False
        if not isinstance(e.get("payload",""),str) or len(e.get("payload",""))>1200:
            return False
        stages=e.get("boosters",[])
        if not isinstance(stages,list) or len(stages)>8:
            return False
        for stage in stages:
            if (not isinstance(stage,dict) or set(stage)!={"name","previous","landing","site"}
                    or not all(isinstance(v,str) and len(v)<=120 for v in stage.values())):
                return False
        for key in ("padLaunches","agencyYear"):
            if e.get(key) is not None and (type(e[key])!=int or not 0<=e[key]<10000000):
                return False
        if "result" in e and e["result"] not in launches.RESULTS.values():
            return False
        if any(not isinstance(e.get(k,""),str) or len(e.get(k,""))>120 for k in ("provider","missionType","orbit")):
            return False
        if e["coords"] is not None and not coords(e["coords"]):
            return False
        if any(e[k] is not None and (type(e[k])!=int or not 0<e[k]<4102444800)
               for k in ("target","start","end")):
            return False
    return len(value)<=5


def atomic(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp = path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(data,separators=(",",":"),allow_nan=False),encoding="utf8")
    temp.replace(path)


class Feed:
    def __init__(self, path, period, sites="12,27"):
        self.path, self.period = path, period
        self.sites = sites
        self.retry = self.due = self.block = 0
        self.failed = False
        self.guard = path.with_suffix(".retry")
        self.resume = 0
        self.regular = False
        self.calls=[]
        self.requests=[]
        self.reservations=None
        self.error=""
        self.data = None
        try:
            guard = json.loads(self.guard.read_text("utf8"))
            if all(type(guard[k])==int and 0<=guard[k]<4102444800 for k in ("until","retry")):
                self.resume, self.retry = guard["until"], guard["retry"]
                self.failed = self.retry>0
                self.regular = guard.get("regular") is True and not self.failed
                calls=guard.get("calls")
                if calls is None and period==900 and self.resume>time.time():
                    # Conservatively account for the previous version's last poll.
                    self.resume=max(self.resume,(guard["until"]-self.retry)+900)
                if isinstance(calls,list) and all(type(x)==int for x in calls):
                    self.calls=sorted(calls)[-ACTIVE_LIMIT:]
                    self.requests=[r for r in guard.get("requests",[]) if isinstance(r,list)
                                   and len(r)==2 and r[0] in self.calls and isinstance(r[1],str)][-ACTIVE_LIMIT:]
                self.error=str(guard.get("error","Previous refresh failed" if self.failed else ""))[:80]
        except (OSError,ValueError,KeyError,TypeError,RecursionError):
            pass
        try:
            data = json.loads(path.read_text("utf8"))
            if type(data["at"])!=int or not 0<data["at"]<4102444800:
                return
            if not valid_value(data["value"],path.stem):
                return
            if path.stem=="launch":
                if data.get("sites","12,27")!=sites or any(e.get("site") not in sites.split(",") for e in data["value"]):
                    return
                data["changes"]=signals_launch.clean_changes(data)
            self.data = data
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            pass

    def limits(self, headers):
        now = time.time()
        delays = [0]
        retry = headers.get("Retry-After")
        if retry:
            try:
                delays.append(int(retry))
            except ValueError:
                delays.append(parsedate_to_datetime(retry).timestamp()-now)
        for prefix in ("X-RateLimit-","RateLimit-"):
            if headers.get(prefix+"Remaining")=="0":
                reset = float(headers.get(prefix+"Reset") or 3600)
                delays.append(reset-now if reset>1000000000 else reset)
        if max(delays)>0:
            self.block = max(self.block,time.monotonic()+max(delays)+1)
            self.remember()

    def budget(self,now,mono):
        # Restore wall-clock records only once the worker has a synced clock.
        # Future timestamps reserve at most one full hour after a clock correction.
        if self.reservations is None:
            labels=list(self.requests)
            entries=[]
            for stamp in reversed(self.calls):
                label=None
                if labels and labels[-1][0]==stamp:
                    label=labels.pop()[1]
                entries.append((mono-max(0,now-stamp),label))
            return [entry for entry in reversed(entries) if entry[0]>mono-3600]
        return [entry for entry in self.reservations if entry[0]>mono-3600]

    def remember(self):
        if self.reservations is not None:
            now,mono=time.time(),time.monotonic()
            records=[(math.ceil(now-(mono-at)),kind) for at,kind in self.budget(now,mono)]
            self.calls=[at for at,_ in records]
            self.requests=[[at,kind] for at,kind in records if kind]
        wait = max(self.due,self.block)-time.monotonic()
        atomic(self.guard,dict(until=math.ceil(time.time()+max(0,wait)),retry=self.retry,
                               calls=self.calls,error=self.error,requests=self.requests,
                               regular=self.regular and self.block<=time.monotonic()))

    def set_weather_interval(self,seconds,now):
        # A new target or a threshold crossing changes the deadline relative
        # to the last successful reading. Never shorten a provider or retry delay.
        if self.regular and self.data and (seconds!=self.period or self.resume):
            self.resume=0
            age=max(0,now-self.data["at"])
            self.due=time.monotonic()+max(0,seconds-age)
        self.period=seconds

    def limit(self,now):
        return ACTIVE_LIMIT if self.path.stem=="launch" and tracking(self.data,self.sites,now) else LAUNCH_REQUEST_LIMIT

    def plan(self,now,mono):
        if self.path.stem!="launch" or not self.regular or not self.data:
            return
        at=self.data["at"]
        ordinary=at+(900 if near(self.data["value"],now) else 1800)
        planned=next_check(self.data,self.sites,now,len(self.budget(now,mono)))
        when=min(ordinary,planned) if planned is not None else ordinary
        self.due=min(self.due,mono+max(0,when-now))

    def status(self):
        now,mono=time.time(),time.monotonic()
        records=self.budget(now,mono)
        wait=max(self.due,self.block)-mono
        return dict(calls=len(records),limit=self.limit(now),
                    requests=[[math.ceil(now-(mono-at)),kind] for at,kind in records if kind],
                    last=self.data["at"] if self.data else None,now=int(now),
                    next=max(0,math.ceil(wait),math.ceil(self.resume-now)),
                    age=max(0,int(now-self.data["at"])) if self.data else None,
                    error=self.error)

    def reserve(self,url):
        # Share one rolling budget across launches, additional pages and the site catalog.
        if self.path.stem!="launch":
            return
        now,mono=time.time(),time.monotonic()
        records=self.budget(now,mono)
        limit=self.limit(now)
        if len(records)>=limit:
            self.reservations=records
            self.block=max(self.block,records[-limit][0]+3601)
            self.remember()
            raise RuntimeError("Local hourly budget reached")
        kind=("Site catalog" if "/locations/" in url else
              "Schedule page 2" if "offset=" in url or "page=2" in url else
              "Launch status" if "/launches/" in url and "/upcoming/" not in url else "Schedule")
        self.reservations=records+[(mono,kind)]
        self.remember()

    def get(self, url):
        if time.monotonic()<self.block:
            raise ValueError("Rate limited")
        self.reserve(url)
        req = Request(url,headers={"User-Agent":"SpaceCoastDisplay/1.2 (personal Pi kiosk)"})
        try:
            with urlopen(req,timeout=10) as response:
                self.limits(response.headers)
                return json.loads(response.read(4000000))
        except HTTPError as e:
            self.limits(e.headers)
            if e.code==429 and self.block<=time.monotonic():
                self.block = time.monotonic()+3600
                self.remember()
            raise

    def refresh(self, loader):
        # Convert wall time only after the system clock has synchronized.
        if self.resume:
            deadline=time.monotonic()+self.resume-time.time()
            if self.regular and self.path.stem=="launch":
                self.due=deadline
            else:
                self.block = max(self.block,deadline)
            self.resume = 0
        self.plan(time.time(),time.monotonic())
        if time.monotonic()<max(self.due,self.block):
            return
        try:
            # Reserve a polling interval before network I/O in case the worker hangs.
            self.regular=False
            self.due = time.monotonic()+self.period
            self.remember()
            value = loader(self.get)
            if not valid_value(value,self.path.stem):
                raise ValueError("Invalid snapshot")
            snapshot = dict(at=int(time.time()),value=value,sites=self.sites)
            if self.path.stem=="launch":
                snapshot["changes"]=signals_launch.changes(self.data,value,snapshot["at"])
            atomic(self.path,snapshot)
            self.data = snapshot
            self.failed = False
            self.error = ""
            self.retry = 0
            interval=self.period
            if self.path.stem=="launch":
                interval=900 if near(value,time.time()) else 1800
            self.due = time.monotonic()+interval
            self.regular=True
            self.plan(time.time(),time.monotonic())
        except Exception as exc:
            self.error=("HTTP "+str(exc.code) if isinstance(exc,HTTPError) else
                        "Invalid schedule data" if isinstance(exc,launches.ScheduleFormatError) else
                        "Hourly budget reached" if str(exc)=="Local hourly budget reached" else
                        "Rate limited" if str(exc)=="Rate limited" else type(exc).__name__)
            print(self.path.stem, "refresh failed", self.error,flush=True)
            self.failed = True
            self.retry = min(3600, max(900 if self.path.stem=="launch" else 300,self.retry*2))
            self.due = time.monotonic()+self.retry
        try:
            self.remember()
        except OSError:
            self.failed=True


def old(snapshot, now, ttl):
    return not 0<=now-snapshot["at"]<ttl


def forecast_end(opts,now):
    # Interpolation needs the following hourly sample for non-hour targets.
    return int(now//86400+opts.get("days",7))*86400-3600


def pad_weather(data,opts,now):
    """Return pad plus forecast target, or zero for current conditions at T−15."""
    if (not opts["weather"] or not data or data.get("sites","12,27")!=opts["sites"]
            or not data["value"] or old(data,now,lifetime(data["value"],now))):
        return None
    event=data["value"][0]
    pad,t=event["coords"],event["target"]
    if (event.get("result") or not pad or not t or event["held"] or t<=now or
            t>forecast_end(opts,now)):
        return None
    return pad,0 if t-now<=900 else t


class Board:
    def __init__(self, folder, sites="12,27", show_weather=True,owner=None):
        self.owner=owner
        self.sites = launches.locations(sites)
        self.show_weather = show_weather
        self.launch = Feed(folder/"launch.json",900,self.sites)
        if owner:
            owner.health=self.schedule_health
        self.wx = Feed(folder/"weather.json",1800)
        self.local = Feed(folder/"local.json",1800)
        self.synced = False
        self.progress = time.monotonic()

    def schedule_health(self):
        status=self.launch.status()
        data=self.launch.data
        if data and data.get("sites","12,27")!=self.options()["sites"]:
            status.update(last=None,age=None)
            data=None
        now=time.time()
        status["stale"]=bool(data and old(data,now,lifetime(data["value"],now)))
        return status

    def check_worker(self,worker):
        if not worker.is_alive() or time.monotonic()-self.progress>90:
            raise RuntimeError("Feed worker stalled or stopped")

    def options(self):
        if self.owner:
            return self.owner.options
        return dict(sites=self.sites,visibility=self.show_weather,weather=False,
                    lat=weather.HOME[0],lon=weather.HOME[1],units="F")

    def refresh(self):
        opts=self.options()
        sites=opts["sites"]
        home=[opts["lat"],opts["lon"]]
        self.launch.sites=sites
        def load_schedule(get):
            data=self.launch.data
            if tracking(data,sites,time.time()):
                return launches.detail(get,data["value"],sites)
            return launches.schedule(get,sites)
        self.launch.refresh(load_schedule)
        self.progress=time.monotonic()
        if self.owner and not tracking(self.launch.data,sites,time.time()) and self.launch.status()["calls"]<10:
            self.owner.update_catalog(self.launch)
        now=time.time()
        interval=weather_interval(self.launch.data,sites,now)
        self.local.set_weather_interval(interval,now)
        self.wx.set_weather_interval(interval,now)
        request=pad_weather(self.launch.data,opts,now)
        if request:
            pad,target=request
            previous=self.local.data and self.local.data["value"]
            if not self.local.failed and (not previous or previous[::3]!=[pad,target]):
                self.local.due=0
            if target:
                self.local.refresh(lambda get: weather.forecast(get,pad,target,opts.get("days",7)))
            else:
                self.local.refresh(lambda get: weather.current(get,pad)+[0])
        self.progress=time.monotonic()
        data=self.launch.data
        now=time.time()
        if (opts["visibility"] and data and data.get("sites","12,27")==sites
                and data["value"] and not old(data,now,lifetime(data["value"],now))):
            event=data["value"][0]
            pad,t=event["coords"],event["target"]
            days=opts.get("days",7)
            if (pad and t and not event.get("result") and not event["held"] and now<t<=forecast_end(opts,now)
                    and weather.distance(home,pad)<=opts.get("range_km",OUTLOOK_KM)):
                if self.wx.data and not self.wx.failed and (
                        self.wx.data["value"][::2]!=[pad,home] or len(self.wx.data["value"][1])!=24*days):
                    self.wx.due=0
                self.wx.refresh(lambda get:[pad,weather.parse(get(weather.url(pad,home,days)),pad,home,days),home])

    def poll(self):
        while True:
            self.progress = time.monotonic()
            self.synced = synchronized()
            if self.synced:
                self.refresh()
            if self.owner:
                self.owner.changed.wait(10)
                self.owner.changed.clear()
            else:
                time.sleep(10)

    def view(self, now):
        data, wx = self.launch.data,self.wx.data
        opts=self.options()
        home=[opts["lat"],opts["lon"]]
        if data and data.get("sites","12,27")!=opts["sites"]:
            data=None
        if wx and wx["value"][2]!=home:
            wx=None
        local=self.local.data
        conditions=""
        request=pad_weather(data,opts,now) if self.synced else None
        if request:
            pad,target=request
            title="Pad now" if not target else ("Preliminary pad forecast" if target>=(now//86400+4)*86400 else "Pad forecast")
            conditions="Pending"
            if local and local["value"][::3]==[pad,target]:
                conditions=("Stale" if old(local,now,WEATHER_TTL if target else 600) else
                            weather.summary(local["value"],opts["units"]))
                if self.local.failed:
                    conditions+=" · "+str(max(0,int(now-local["at"])//60))+"m old"
            elif self.local.failed:
                conditions="Unavailable"
            conditions=title+" · "+conditions
        rows = data["value"] if data else []
        event = rows[0] if rows else {}
        t = event.get("target")
        state = ""
        outlook = ("Pending","Waiting for a launch time")
        if not self.synced:
            state = "Syncing clock"
        elif not data:
            state = "Schedule unavailable" if self.launch.failed else "Loading schedule"
        elif old(data,now,lifetime(rows,now)):
            state = "Stale schedule"
            outlook = ("Stale","Waiting for a schedule update")
        elif not rows:
            state = "No launches listed"
        elif event.get("result"):
            state=event["result"]
        elif event["held"] and (not t or now<t or (now<t+300 and data["at"]>=t)):
            state = "On hold"
        elif not t:
            state = "Time TBD"
        elif t<=now:
            state = "Awaiting launch confirmation" if now-t<300 else "Launch unconfirmed"
        elif (opts["weather"] or opts["visibility"]) and t>forecast_end(opts,now):
            outlook = ("Pending","Outside forecast range")
        elif not opts["visibility"]:
            outlook = ("","")
        elif not event["coords"]:
            outlook = ("Unavailable","Pad location unknown")
        elif weather.distance(home,event["coords"])>opts.get("range_km",OUTLOOK_KM):
            outlook = ("Distant","Outside outlook range ("+outlook_range(opts)+")")
        elif not wx or wx["value"][0]!=event["coords"]:
            outlook = ("Unavailable","Forecast offline") if self.wx.failed else ("Pending","Fetching forecast")
        elif old(wx,now,WEATHER_TTL):
            outlook = ("Stale","Waiting for a forecast update")
        else:
            grid = wx["value"][1]
            span = weather.hours(event)
            first,last=min(map(int,grid)),max(map(int,grid))
            partial=span.start<first<=now
            if partial:
                span=range(first,span.stop,3600)
            if span.start<first or span.stop>last:
                outlook = ("Pending","Outside forecast range")
            else:
                outlook = weather.score(weather.aligned(grid,span),CLEAR,OBSCURED)
                if partial and outlook[0] in ("Likely","Maybe","Unlikely"):
                    outlook=(outlook[0],"Partial window · "+outlook[1])
                if t>=(now//86400+4)*86400 and outlook[0] in ("Likely","Maybe","Unlikely"):
                    outlook=(outlook[0],"Preliminary · "+outlook[1])
        if outlook==("Pending","Outside forecast range"):
            conditions=""
        compact=(not opts["visibility"] or outlook[0]=="Distant" or
                 outlook==("Pending","Outside forecast range"))
        rows=rows[:5 if compact else 3]
        badges=signals_launch.badges(rows,(data or {}).get("changes",{}),now) if self.synced else []
        if badges and state in ("Launch unconfirmed","Awaiting launch confirmation") and badges[0]=="On hold":
            badges[0]=""
        return dict(rows=rows,badges=badges,compact=compact,state=state,outlook=outlook,now=now,synced=self.synced,
                    approachMinutes=opts.get("minutes",30) if opts.get("approach",True) else 0,
                    show_weather=opts["visibility"] or opts["weather"],sites=opts["sites"],
                    options=opts,conditions=conditions,padForecast=bool(request and request[1]),
                    code=self.owner.code() if self.owner else "",
                    at=data and data["at"],offline=self.launch.failed,
                    wxAt=wx and wx["at"] if event.get("coords") and wx and wx["value"][0]==event["coords"] else None,
                    wxOffline=self.wx.failed, expires=data and data["at"]+lifetime(rows,now),
                    wxExpires=wx and wx["at"]+WEATHER_TTL)


