"""Read-only browser display, host telemetry and safe listener changes."""
from pathlib import Path
import os
import shutil
from datetime import datetime
from zoneinfo import ZoneInfo
import threading
import time
from http.server import ThreadingHTTPServer

import weather


def cpu_sample():
    with open("/proc/stat",encoding="ascii") as source:
        fields=source.readline().split()
    if fields[0]!="cpu" or len(fields)<6:
        raise ValueError("Invalid CPU sample")
    ticks=list(map(int,fields[1:9]))  # Guest ticks already count toward user and nice.
    return sum(ticks),ticks[3]+ticks[4]


def usage():
    result={"cpuPercent":None,"ramUsed":None,"ramTotal":None}
    try:
        first,idle=cpu_sample()
        time.sleep(.25)
        last,idle_end=cpu_sample()
        delta=last-first
        if delta>0 and 0<=idle_end-idle<=delta:
            result["cpuPercent"]=round(100*(delta-idle_end+idle)/delta,1)
    except (ValueError,OSError,IndexError):
        pass
    try:
        fields={line.split(":")[0]:int(line.split()[1])
                for line in Path("/proc/meminfo").read_text("ascii").splitlines()
                if line.startswith(("MemTotal:","MemAvailable:"))}
        total,available=fields["MemTotal"],fields["MemAvailable"]
        if 0<=available<=total and total>0:
            result.update(ramUsed=round((total-available)/1024,1),ramTotal=round(total/1024,1))
    except (KeyError,ValueError,OSError,IndexError):
        pass
    return result


def system_info(folder):
    info={"uptime":None,"freeGiB":None,"totalGiB":None}
    try:
        info["uptime"]=int(float(Path("/proc/uptime").read_text().split()[0]))
    except (OSError,ValueError,IndexError):
        pass
    try:
        usage=shutil.disk_usage(folder)
        info.update(freeGiB=round(usage.free/2**30,2),totalGiB=round(usage.total/2**30,2))
    except OSError:
        pass
    return info


def night_level(opts,now):
    if not opts.get("night"):
        return 0
    local=datetime.fromtimestamp(now,ZoneInfo(opts["zone"])).strftime("%H:%M")
    start,end=opts["nightStart"],opts["nightEnd"]
    active=start<=local<end if start<end else local>=start or local<end
    return opts["brightness"] if active else 0


def snapshot(board,paired):
    # Explicit allowlist. Never send the HDMI pairing code or raw location coordinates.
    d=board.view(time.time())
    opts=d["options"]
    minute=int(d["now"]//60)
    result={key:d.get(key) for key in ("now","synced","state","outlook","at","offline",
            "wxAt","wxOffline","expires","wxExpires","show_weather","conditions","compact","badges","approachMinutes","padForecast")}
    result.update({k:opts[k] for k in ("title","zone","hour24","weather","visibility")})
    # Supply only the current and imminent levels, keeping the saved schedule private.
    result["levels"]=([night_level(opts,(minute+i)*60) for i in range(3)] if d["synced"]
                      else [opts.get("brightness",80) if opts.get("night") else 0]*3)
    result["focus"]=opts.get("focus",True)
    result["dayOnApproach"]=opts.get("dayOnApproach",False)
    result["rows"]=[{k:e.get(k) for k in ("name","rocket","facility","pad","status","held",
                    "target","start","end","provider","missionType","orbit","result","padLaunches","agencyYear","probability","payload","boosters","webcast")} for e in d["rows"]]
    if paired:
        result["place"]=opts["place"]
        if d["rows"]:
            result["direction"],result["angle"]=weather.pad_info(
                (opts["lat"],opts["lon"]),d["rows"][0].get("coords"),opts["units"])
    return result


class PortError(ValueError):
    pass


def valid_port(port):
    blocked={1719,1720,1723,2049,3659,4045,5060,5061,6000,6566,6665,6666,6667,6668,6669,6697,10080}
    return type(port)==int and (port==80 or 1024<=port<=65535 and port not in blocked)


class Listener:
    def __init__(self,owner,handler):
        self.owner=owner
        self.handler=handler
        self.bind=os.getenv("SETUP_BIND","0.0.0.0")
        self.current=None

    def open(self,port):
        http=ThreadingHTTPServer((self.bind,port),self.handler)
        http.owner=self.owner
        return http

    def activate(self,http):
        old=self.current
        self.current=http
        threading.Thread(target=http.serve_forever,daemon=True).start()
        if old:
            threading.Thread(target=self.close,args=(old,),daemon=True).start()

    @staticmethod
    def close(http):
        http.shutdown()
        http.server_close()

    def start(self):
        preferred=self.owner.options["port"]
        self.override=False
        if "SETUP_PORT" in os.environ:
            try:
                port=int(os.environ["SETUP_PORT"])
                if not valid_port(port) and not (port==0 and self.bind=="127.0.0.1"):
                    raise ValueError
                preferred=port
                self.override=True
            except ValueError:
                print("Invalid SETUP_PORT. Using saved port.",flush=True)
        for port in dict.fromkeys([preferred,8765,8080]):
            try:
                http=self.open(port)
            except (OSError,OverflowError):
                print("Web port unavailable",port,flush=True)
                continue
            self.owner.options=dict(self.owner.options,port=http.server_port)
            self.activate(http)
            print("Settings and dashboard HTTP port",http.server_port,flush=True)
            return http
        print("Web listeners unavailable. HDMI remains active.",flush=True)

    def prepare(self,port):
        if self.current and self.current.server_port==port:
            return None
        if getattr(self,"override",False) and "SETUP_PORT" in os.environ:
            raise PortError("Port is set by the service environment.")
        try:
            return self.open(port)
        except OSError as exc:
            raise PortError("Port unavailable. Existing address and settings retained.") from exc
