"""Weather along the line of sight. All timestamps are UTC seconds."""
from datetime import datetime,timezone
from math import isfinite,radians,cos,sin,asin,sqrt,atan2,degrees,hypot
from urllib.parse import urlencode

FIELDS = "cloud_cover_low,cloud_cover_mid,cloud_cover_high,visibility,precipitation,weather_code"
HOME = (27.61, -80.43)
KM_PER_MILE = 1.609344
COMPASS = "N NNE NE ENE E ESE SE SSE S SSW SW WSW W WNW NW NNW".split()


def distance(home,pad):
    a,b=map(radians,home)
    c,d=map(radians,pad)
    return 12742*asin(sqrt(min(1,sin((c-a)/2)**2+cos(a)*cos(c)*sin((d-b)/2)**2)))


def bearing(home,pad):
    """Initial great-circle direction clockwise from true north."""
    a,b=map(radians,home)
    c,d=map(radians,pad)
    east=sin(d-b)*cos(c)
    north=cos(a)*sin(c)-sin(a)*cos(c)*cos(d-b)
    if hypot(east,north)<1e-12 or abs(home[0])==90:
        return None
    return degrees(atan2(east,north))%360


def pad_info(home,pad,units):
    if not pad:
        return "Pad location unavailable",None
    km=distance(home,pad)
    value,suffix=(km/KM_PER_MILE,"mi") if units=="F" else (km,"km")
    length=f"{value:,.0f} {suffix}" if value>=1 else "<1 "+suffix
    angle=bearing(home,pad)
    if angle is None:
        return length+" to pad",None
    direction=COMPASS[int((angle+11.25)//22.5)%16]
    return f"{length} to pad  ·  {direction} {round(angle)%360:03d}° true",angle


def points(pad,home=HOME):
    a,b=map(radians,home)
    c,d=map(radians,pad)
    x=cos(a)+cos(c)*cos(d-b)
    y=cos(c)*sin(d-b)
    lat=degrees(atan2(sin(a)+sin(c),hypot(x,y)))
    lon=degrees(b+atan2(y,x))
    mid=(round(lat,3),(round(lon,3)+180)%360-180)
    mid=(mid[0],round(mid[1],3))
    return [home,mid,pad]


def url(pad,home=HOME,days=7):
    lat, lon = zip(*points(pad,[round(v,2) for v in home]))
    return "https://api.open-meteo.com/v1/forecast?" + urlencode(dict(
        latitude=",".join(map(str,lat)), longitude=",".join(map(str,lon)),
        hourly=FIELDS, timezone="GMT", forecast_days=days), safe=",")


def parse(payload, pad,home=HOME,days=7):
    if not isinstance(payload,list) or len(payload)!=3:
        raise ValueError("Expected three locations")
    grid = {}
    for index, (record, (lat,lon)) in enumerate(zip(payload, points(pad,home))):
        if not (abs(float(record["latitude"])-lat)<.15 and
                abs((float(record["longitude"])-lon+180)%360-180)<.15 and record["utc_offset_seconds"]==0):
            raise ValueError("Unexpected grid or timezone")
        hourly = record["hourly"]
        times = hourly["time"]
        if len(times)!=24*days or len(set(times))!=24*days:
            raise ValueError("Incomplete forecast")
        for i, stamp in enumerate(times):
            t = str(int(datetime.fromisoformat(stamp+"+00:00").timestamp()))
            row = grid.setdefault(t, [])
            if len(row)!=index:
                raise ValueError("Misaligned hours")
            values = [hourly[f][i] for f in FIELDS.split(",")]
            values = [None if v is None else float(v) for v in values]
            if any(v is not None and (not isfinite(v) or v<0 or (k<3 and v>100))
                   for k,v in enumerate(values)):
                raise ValueError("Invalid forecast")
            row.append(values)
    return grid


def hours(event):
    t, a, b = (event[k] for k in ("target","start","end"))
    if not (a and b and a<=t<=b and b>a):
        a,b = t-1800,t+1800
    return range(a//3600*3600, b, 3600)


def aligned(grid, span):
    """Clouds/visibility are instantaneous. Rain stamped h+1 covers [h,h+1)."""
    rows = []
    for h in span:
        current, following = grid.get(str(h)),grid.get(str(h+3600))
        if not current or not following or None in current or None in following:
            return [None]
        aligned_row=[p[:4]+[q[4],p[5]] for p,q in zip(current,following)]
        if any(None in point for point in aligned_row):
            return [None]
        rows.append(aligned_row)
    return rows


def score(rows, clear=35, obscured=75):
    flags = []
    for row in rows:
        if not row or None in row:
            return "Unavailable", "Incomplete forecast"
        clouds = [max(p[:2]) for p in row]
        _,_,_,vis,rain,code = row[0]
        dense = vis<1000 or rain>=2 or code in (65,67,82,95,96,99)
        blocked = sum(c>=obscured for c in clouds)>=2
        mixed = any(v<8000 or r>=.1 or w>=45 or h>=90 for _,_,h,v,r,w in row)
        flags.append("local" if dense else "cloud" if blocked else
                     "mixed" if mixed or max(clouds)>=clear else "clear")
    if not flags:
        return "Pending", "Outside forecast range"
    if len(set(flags))>1:
        return "Maybe", "Conditions vary during window"
    if flags[0]=="clear":
        return "Likely", "Mostly clear toward the pad"
    if flags[0]=="mixed" or len(flags)==1:
        return "Maybe", "Clouds or reduced visibility possible"
    return "Unlikely", ("Low visibility or rain nearby" if flags[0]=="local"
                        else "Extensive clouds toward the pad")


def forecast(get,pad,target,days):
    url="https://api.open-meteo.com/v1/forecast?"+urlencode(dict(
        latitude=pad[0],longitude=pad[1],hourly="temperature_2m,weather_code",
        timezone="GMT",forecast_days=days))
    payload=get(url)
    if (payload.get("utc_offset_seconds")!=0 or
            distance(pad,[float(payload["latitude"]),float(payload["longitude"])])>25):
        raise ValueError("Wrong forecast location or time zone")
    hourly=payload["hourly"]
    start=target//3600*3600
    def reading(t):
        stamp=datetime.fromtimestamp(t,timezone.utc).strftime("%Y-%m-%dT%H:00")
        i=hourly["time"].index(stamp)
        return float(hourly["temperature_2m"][i]),int(hourly["weather_code"][i])
    temp,code=reading(start)
    if target>start:
        next_temp,next_code=reading(start+3600)
        fraction=(target-start)/3600
        temp+=(next_temp-temp)*fraction
        if fraction>=.5:
            code=next_code
    return [pad,temp,code,target]


def current(get,pad):
    url="https://api.open-meteo.com/v1/forecast?"+urlencode(dict(
        latitude=pad[0],longitude=pad[1],current="temperature_2m,weather_code",timezone="GMT"))
    payload=get(url)
    if distance(pad,[float(payload["latitude"]),float(payload["longitude"])])>25:
        raise ValueError("Wrong weather location")
    reading=payload["current"]
    return [pad,float(reading["temperature_2m"]),int(reading["weather_code"])]


def summary(reading,units):
    _,temp,code=reading[:3]
    condition=("Clear" if code==0 else "Mostly clear" if code==1 else "Partly cloudy" if code==2
               else "Overcast" if code==3 else "Fog" if code in (45,48) else "Thunderstorms" if code>=95
               else "Snow" if 71<=code<=77 or code in (85,86) else "Rain")
    return f"{round(temp*1.8+32 if units=='F' else temp)}°{units} · {condition}"
