import re
from datetime import datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

ENDPOINT = "https://ll.thespacedevs.com/2.3.0/launches/upcoming/"
URL = ENDPOINT+"?format=json&mode=normal&hide_recent_previous=true&ordering=net&limit=100"
MAX_LAUNCHES = 5


def locations(value):
    sites = {part.strip() for part in value.split(",")}
    if not all(re.fullmatch(r"[1-9][0-9]{0,8}",s) for s in sites):
        raise ValueError("Invalid launch location")
    return ",".join(sorted(sites,key=int))


def stamp(value):
    if not value or "T" not in value:
        return None
    dt = datetime.fromisoformat(value.replace("Z","+00:00"))
    return int(dt.timestamp()) if dt.tzinfo else None


class ScheduleFormatError(ValueError):
    pass


def clean_text(value,limit=120):
    if not isinstance(value,str):
        return ""
    return " ".join(value.split())[:limit]


def probability(value):
    if type(value) in (int,float) and 0<=value<=100:
        return value
    return None


def object_or_empty(value):
    return value if isinstance(value,dict) else {}


def recovery(landing):
    landing=object_or_empty(landing)
    if landing.get("attempt") is False:
        return "Expendable","No landing attempt"
    kind=object_or_empty(landing.get("type"))
    site=object_or_empty(landing.get("landing_location"))
    code=clean_text(kind.get("abbrev")).upper()
    name=clean_text(kind.get("name"))
    location=clean_text(site.get("name")) or clean_text(site.get("abbrev"))
    if code=="ASDS" or "drone ship" in name.lower():
        name="Drone ship"
    elif code=="RTLS" or "return to launch site" in name.lower():
        name="Land · Return to site"
    elif code=="EXP" or "expendable" in name.lower():
        name="Expendable"
    elif location.startswith(("Landing Zone","LZ-")):
        name="Land recovery"
    return name or location,location if name else ""


def valid_webcast(url):
    if not isinstance(url,str) or not 1<=len(url)<=230 or not url.isascii():
        return False
    if any(ord(c)<=32 or ord(c)>=127 or c==chr(92) for c in url):
        return False
    try:
        parsed=urlsplit(url)
    except ValueError:
        return False
    # Restrict both QR destinations and browser links to recognized video hosts.
    hosts={"youtube.com","www.youtube.com","m.youtube.com","youtu.be","x.com","www.x.com",
           "twitter.com","www.twitter.com","vimeo.com","www.vimeo.com","www.spacex.com",
           "spacex.com","plus.nasa.gov","www.nasa.gov","www.ulalaunch.com","www.esa.int",
           "www.rocketlabusa.com","www.blueorigin.com","www.twitch.tv","livestream.com",
           "www.facebook.com","www.isro.gov.in","www.arianespace.com","www.youtube-nocookie.com"}
    return parsed.scheme=="https" and parsed.netloc.lower() in hosts and parsed.path not in ("","/") and parsed.path not in ("/redirect","/out")


def webcast(raw):
    options=[]
    videos=raw.get("vid_urls")
    for video in videos if isinstance(videos,list) else []:
        if not isinstance(video,dict) or not valid_webcast(video.get("url")):
            continue
        kind=object_or_empty(video.get("type"))
        title=clean_text(kind.get("name")).lower()
        if title and not any(word in title for word in ("webcast","stream","broadcast")):
            continue
        official=kind.get("id")==1 or title.startswith("official")
        priority=video.get("priority")
        options.append((video.get("live") is True,official,priority if type(priority)==int else 0,video["url"]))
    return max(options)[-1] if options else None


def extra(raw):
    mission=object_or_empty(raw.get("mission"))
    rocket=object_or_empty(raw.get("rocket"))
    stages=rocket.get("launcher_stage")
    boosters=[]
    for stage in stages[:8] if isinstance(stages,list) else []:
        stage=object_or_empty(stage)
        launcher=object_or_empty(stage.get("launcher"))
        serial=clean_text(launcher.get("serial_number"),32) if not launcher.get("is_placeholder") else ""
        flight=stage.get("launcher_flight_number")
        if type(flight)!=int or not 1<=flight<=100000:
            flight=None
        prior=clean_text(object_or_empty(stage.get("previous_flight")).get("name")).split("|")[-1].strip()
        landing,site=recovery(stage.get("landing"))
        if serial or flight or prior or landing:
            name=" · ".join(filter(None,(serial,"Flight "+str(flight) if flight else "")))
            boosters.append(dict(name=name,previous=prior,landing=landing,site=site))
    return dict(webcast=webcast(raw),probability=probability(raw.get("probability")),
                payload=clean_text(mission.get("description"),1200),boosters=boosters)


def normalize(raw):
    if not isinstance(raw,dict):
        raise ScheduleFormatError("Invalid launch record")
    status = raw.get("status") or {}
    sid = str(status.get("id"))
    label = (status.get("abbrev") or status.get("name") or "").upper()
    description = label+" "+(status.get("name") or "").upper()
    if sid in ("3","4","6","7","9") or re.search(
            "SCRUB|POSTPON|CANCEL|SUCCESS|FAIL|IN FLIGHT|COMPLETE", description):
        return
    pad = raw.get("pad") or {}
    loc = pad.get("location") or {}
    site = str(loc.get("id"))
    if not site.isdigit() or type(raw.get("id")) not in (str,int) or not str(raw["id"]).strip():
        raise ScheduleFormatError("Missing launch or site ID")
    if not (status.get("id") or label) or not (raw.get("name") or (raw.get("mission") or {}).get("name")):
        raise ScheduleFormatError("Missing launch name or status")
    held = sid=="5" or "HOLD" in description
    confirmed = sid=="1" or label=="GO"
    tentative = sid=="8" or label in ("TBC","TO BE CONFIRMED")
    precision = raw.get("net_precision") or {}
    unit = (precision.get("abbrev") or precision.get("name") or "").upper()
    exact = unit in ("MIN","MINUTE","SECOND","SEC") or (not unit and str(precision.get("id"))=="1")
    net = stamp(raw.get("net"))
    known = (exact and (confirmed or tentative or held) and sid!="2"
             and "TBD" not in description and "TO BE DETERMINED" not in description)
    rocket = (raw.get("rocket") or {}).get("configuration") or {}
    name = (raw.get("mission") or {}).get("name") or (raw.get("name") or "").split("|")[-1].strip()
    if not isinstance(name,str) or not name.strip():
        raise ScheduleFormatError("Invalid mission name")
    try:
        lat,lon = float(pad["latitude"]),float(pad["longitude"])
        coords = [round(lat,3),round(lon,3)] if -90<=lat<=90 and -180<=lon<=180 and (lat or lon) else None
    except (KeyError,TypeError,ValueError):
        coords = None
    if (loc.get("celestial_body") or {}).get("name","Earth")!="Earth" or site in ("20","144","3"):
        coords = None
    facility = (loc.get("name") or {"27":"Kennedy Space Center","12":"Cape Canaveral SFS"}.get(site,"Site TBD")).split(",")[0]
    short = (pad.get("name") or "Pad TBD").replace("Space Launch Complex ","SLC-").replace("Launch Complex ","LC-")
    mission=raw.get("mission") or {}
    def label_text(value):
        return " ".join(value.split())[:120] if isinstance(value,str) else ""
    def count(value):
        return value if type(value)==int and 0<=value<10000000 else None
    return dict(**extra(raw),padLaunches=count(pad.get("total_launch_count")),
                agencyYear=count(raw.get("agency_launch_attempt_count_year")),
                provider=label_text((raw.get("launch_service_provider") or {}).get("name")),
                missionType=label_text(mission.get("type")),
                orbit=label_text((mission.get("orbit") or {}).get("name")),
                id=str(raw["id"]), site=site, name=name or "Mission TBD", rocket=rocket.get("name") or rocket.get("full_name") or "Rocket TBD",
                facility=facility, pad=short, coords=coords, held=held, net=net, precision=unit,
                status="Hold" if held else "TBD" if not known or not net else "Go" if confirmed else "TBC",
                target=net if known else None, start=stamp(raw.get("window_start")),
                end=stamp(raw.get("window_end")), updated=raw.get("last_updated"))


def schedule(get, sites="12,27"):
    sites = locations(sites)
    selected = set(sites.split(","))
    url, found = URL, {}
    for page_index in range(2):
        if not url.startswith(ENDPOINT+"?"):
            raise ValueError("Unexpected pagination")
        # Keep the configured filter even when a continuation omits or changes it.
        params = [(k,v) for k,v in parse_qsl(urlsplit(url).query) if k!="location__ids"]
        params.append(("location__ids",sites))
        # A failed continuation must not overwrite the last complete snapshot.
        page = get(ENDPOINT+"?"+urlencode(params,safe=","))
        if not isinstance(page,dict) or not isinstance(page.get("results"),list):
            raise ScheduleFormatError("Invalid schedule")
        if not page["results"] and (page.get("next") or (not page_index and page.get("count"))):
            raise ScheduleFormatError("Missing schedule results")
        for record in page["results"]:
            try:
                item = normalize(record)
            except (TypeError,AttributeError,ValueError,OverflowError) as exc:
                raise ScheduleFormatError("Unusable launch record") from exc
            if item and item["site"] in selected:
                found[item["id"]] = item
        url = page.get("next")
        if not url or len(found)>=MAX_LAUNCHES:
            break
    return sorted(found.values(), key=lambda i:i["target"] or float("inf"))[:MAX_LAUNCHES]


RESULTS={"3":"Launch successful","4":"Launch failure","6":"Liftoff confirmed",
         "7":"Partial failure","9":"Payload deployed"}


def detail(get,rows,sites):
    # One request replaces the normal upcoming-list poll during the final minutes.
    first=rows[0]
    key=str(first["id"])
    if not re.fullmatch(r"[A-Za-z0-9-]{1,80}",key):
        raise ScheduleFormatError("Invalid launch ID")
    url=ENDPOINT.removesuffix("upcoming/")+key+"/?format=json&mode=detailed"
    raw=get(url)
    if not isinstance(raw,dict) or str(raw.get("id"))!=key:
        raise ScheduleFormatError("Unexpected launch ID")
    status=raw.get("status") or {}
    sid=str(status.get("id"))
    if sid in RESULTS:
        updated=dict(first,**extra(raw),result=RESULTS[sid],held=False,status=status.get("abbrev") or RESULTS[sid])
    else:
        updated=normalize(raw)
        if not updated or updated["site"] not in sites.split(","):
            raise ScheduleFormatError("Launch changed or no longer at selected site")
        if updated["held"] and not updated["target"]:
            updated["target"]=first["target"]
    merged=[updated,*rows[1:]]
    if not updated.get("result") and not updated["held"] and updated["target"]!=first["target"]:
        merged.sort(key=lambda e:e["target"] or float("inf"))
    return merged
