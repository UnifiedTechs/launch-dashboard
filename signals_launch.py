"""Local schedule annotations. No additional network calls."""
from calendar import isleap
from functools import lru_cache
from math import pi, sin, cos, radians, degrees, asin
from time import gmtime


@lru_cache(maxsize=32)
def twilight(target, lat, lon):
    # NOAA General Solar Position Calculations, with UTC and east-positive longitude.
    utc=gmtime(target)
    hour=(target%86400)/3600
    g=2*pi/(365+isleap(utc.tm_year))*(utc.tm_yday-1+(hour-12)/24)
    eq=229.18*(.000075+.001868*cos(g)-.032077*sin(g)-.014615*cos(2*g)-.040849*sin(2*g))
    dec=(.006918-.399912*cos(g)+.070257*sin(g)-.006758*cos(2*g)
         +.000907*sin(2*g)-.002697*cos(3*g)+.00148*sin(3*g))
    ha=radians(hour*15+eq/4+lon-180)
    lat=radians(lat)
    altitude=degrees(asin(max(-1,min(1,sin(lat)*sin(dec)+cos(lat)*cos(dec)*cos(ha)))))
    return -18<=altitude<0


CHANGE_LABELS={"On hold","Hold lifted","Time TBD","Time set","Delayed","Earlier",
               "Window changed","Rescheduled"}


def valid_change(entry,now):
    return (isinstance(entry,list) and len(entry)==2 and isinstance(entry[0],str)
            and entry[0] in CHANGE_LABELS and type(entry[1])==int and now<entry[1]<=now+86400)


def clean_changes(snapshot):
    history=snapshot.get("changes")
    if not isinstance(history,dict):
        return {}
    ids={row.get("id") for row in snapshot["value"]}
    return {key:entry for key,entry in history.items()
            if key in ids and valid_change(entry,snapshot["at"])}


def changes(previous,rows,now):
    old={e["id"]:e for e in (previous or {}).get("value",[]) if e.get("id")}
    history=clean_changes(previous) if previous else {}
    result={}
    for row in rows:
        key=row.get("id")
        prior=old.get(key)
        if not prior:
            continue
        a,b=prior["target"],row["target"]
        label=""
        if row["held"]!=prior["held"]:
            label="On hold" if row["held"] else "Hold lifted"
        elif a!=b:
            label=("Time TBD" if not b else "Time set" if not a else
                   "Delayed" if b>a else "Earlier")
        elif (prior.get("start"),prior.get("end"))!=(row.get("start"),row.get("end")) and b:
            label="Window changed"
        elif prior.get("net")!=row.get("net") and not b:
            label="Rescheduled"
        saved=history.get(key)
        if label:
            result[key]=[label,now+86400]
        elif valid_change(saved,now):
            result[key]=saved
    return result


def badges(rows,history,now):
    labels=[]
    for row in rows:
        items=[]
        change=history.get(row.get("id")) if isinstance(history,dict) else None
        if valid_change(change,now):
            items.append(change[0])
        t,pad=row.get("target"),row.get("coords")
        if t and t>now and not row.get("held") and pad and twilight(t,*pad):
            items.append("Twilight")
        labels.append(" · ".join(items))
    return labels
