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


def normalize(raw):
    if not isinstance(raw,dict):
        raise ScheduleFormatError("Invalid launch record")
    status = raw.get("status") or {}
    sid = str(status.get("id"))
    label = (status.get("abbrev") or status.get("name") or "").upper()
    description = label+" "+(status.get("name") or "").upper()
    if sid in ("3","4","6","7") or re.search(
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
    return dict(id=str(raw["id"]), site=site, name=name or "Mission TBD", rocket=rocket.get("name") or rocket.get("full_name") or "Rocket TBD",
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
