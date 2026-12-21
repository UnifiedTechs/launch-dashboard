"""Render a native-resolution instrument panel in memory, with no window manager."""
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo
import math
import weather
import qrcode
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageColor
from io import BytesIO
from webpanel import night_level

ET = ZoneInfo("America/New_York")
ZONE = ET
HOUR24 = False
NAVY, WHITE, PALE, MINT = "#091629", "#f6faff", "#b6cbe0", "#75f5d0"
SKY = Image.open(Path(__file__).with_name("sky.png")).convert("RGB")
AMBER={NAVY:"#080604",WHITE:"#cf965b",PALE:"#a37549",MINT:"#ed9b42",
       "#ffcc86":"#b98145","#39536c":"#51331c","#10423e":"#311e0c","#508197":"#805128",
       "#d1e0ef":"#b6834f","#68f5ac":"#da903d","#0b322f":"#1b1108","#dae5ee":"#b6834f",
       "#263950":"#352313","#173757":"#2c1b0b","#b9deff":"#d69b60","#192c43":"#191009",
       "#ffda64":"#e6af61","#342f21":"#231806","#ff868d":"#e67749","#391e2d":"#270d07",
       "#c1d0df":"#b6834f"}


@lru_cache(maxsize=2)
def night_sky(level):
    if level==100:
        return ImageOps.colorize(SKY.convert("L"),black="#070503",white="#b27436",
                                 mid="#4f2e15",blackpoint=16,midpoint=118)
    return night_sky(100).point(lambda x:x*level/100)


@lru_cache(maxsize=1)
def night_png():
    buffer=BytesIO()
    night_sky(100).save(buffer,format="PNG")
    return buffer.getvalue()
FONTS = [Path(os.getenv("FONT_DIR",".")),Path("/usr/share/fonts/truetype/liberation2"),
         Path("/usr/share/fonts/truetype/liberation"),Path("C:/Windows/Fonts")]


@lru_cache(maxsize=64)
def font(size,bold):
    names = ("LiberationSans-Bold.ttf","arialbd.ttf") if bold else ("LiberationSans-Regular.ttf","arial.ttf")
    for base in FONTS:
        for name in names:
            if (base/name).is_file():
                return ImageFont.truetype(str(base/name),size)
    raise RuntimeError("Install fonts-liberation or set FONT_DIR")


def local(t):
    return datetime.fromtimestamp(t,ZONE)


def day(t):
    dt = local(t)
    return f"{dt:%b} {dt.day}"


def clock(t):
    if HOUR24:
        return local(t).strftime("%H:%M")
    return local(t).strftime("%I:%M %p").lstrip("0")


def timing(e):
    t,a,b = (e.get(k) for k in ("target","start","end"))
    if not t or e.get("held"):
        return ""
    if not a or not b or b<=a:
        return f"{day(t)}  ·  Target: {clock(t)}"
    zones = local(a).utcoffset()!=local(b).utcoffset()
    def label(x):
        return (day(x)+" " if day(x)!=day(a) else "")+clock(x)+(local(x).strftime(" %Z") if zones else "")
    return (f"{day(a)}  ·  Window: {label(a)} – {label(b)}"+
            (f"  ·  Timer to target: {label(t)}" if t!=a else ""))


def age(now,at):
    return str(max(0,int((now-at)//60)))+"m ago"


class Surface:
    """Scale coordinates independently, keeping fonts and artwork proportional."""
    def __init__(self,size,level=0,artwork=True):
        self.w,self.h=size
        self.sx,self.sy=self.w/800,self.h/480
        self.scale=min(self.sx,self.sy)
        self.palette={k:tuple(round(v*level/100) for v in ImageColor.getrgb(color))
                      for k,color in AMBER.items()} if level else {}
        self.image=Image.new("RGB",size,self.palette.get(NAVY,NAVY))
        self.pen=ImageDraw.Draw(self.image)
        if not artwork:
            return
        top=self.y(52)
        height=self.y(289)-top
        # Extend the plain navy left edge, keeping the entire rocket in view.
        width=min(self.w,round(800*height/237))
        h=round(width*237/800)
        art=(night_sky(level) if level else SKY).resize((width,h),Image.Resampling.LANCZOS)
        if h<height:
            self.image.paste(art.crop((0,0,width,1)).resize((width,height-h)),(0,top))
        if width<self.w:
            self.image.paste(art.crop((0,0,1,h)).resize((self.w-width,h)),(0,top))
        self.image.paste(art,(self.w-width,top+height-h))

    def y(self,y):
        return round(y*self.sy)

    def xy(self,x,y):
        return round(x*self.sx),self.y(y)

    def shape(self,kind,box,**kw):
        a,b,c,d=box
        for k in ("fill","outline"):
            if k in kw:
                kw[k]=self.palette.get(kw[k],kw[k])
        for key in ("width","radius"):
            if key in kw:
                kw[key]=max(1,round(kw[key]*self.scale))
        getattr(self.pen,kind)((*self.xy(a,b),*self.xy(c,d)),**kw)

    def text(self,x,y,s,size,color=WHITE,bold=False,anchor="l",limit=0,minimum=14):
        limit=round(limit*self.sx)
        size=round(size*self.scale)
        minimum=round(minimum*self.scale)
        f=font(size,bold)
        if limit:
            while size>minimum and f.getlength(s)>limit:
                size-=1
                f=font(size,bold)
            if f.getlength(s)>limit:
                s=s[:120].rstrip()
                while s and f.getlength(s+"…")>limit:
                    s=s[:-1]
                s+="…"
        self.pen.text(self.xy(x,y),s,font=f,fill=self.palette.get(color,color),anchor=anchor+"m")


def approaching(data):
    return (not data["state"] and bool(data["rows"]) and
            0<data["rows"][0]["target"]-data["now"]<=60*data.get("approachMinutes",30))


def focused(data):
    if not data.get("options",{}).get("focus",True) or not data.get("approachMinutes",30):
        return False
    if approaching(data):
        return True
    event=data["rows"][0] if data["rows"] else {}
    t=event.get("target")
    return bool(t and -60*data.get("approachMinutes",30)<=data["now"]-t<300 and
                data["state"] in ("On hold","Awaiting launch confirmation",event.get("result")))


def payload_panel(screen,description):
    text=screen.text
    text(24,424,"PAYLOAD",13,MINT,True)
    face=font(round(15*screen.scale),False)
    words=description.split()
    for index in range(2):
        if not words:
            break
        line=words.pop(0)
        while words and face.getlength(line+" "+words[0])<666*screen.sx:
            line+=" "+words.pop(0)
        if index==1 and words:
            line+="…"
        text(105,424+19*index,line,15,WHITE,limit=670,minimum=14)


@lru_cache(maxsize=3)
def webcast_matrix(url):
    code=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,border=4,box_size=1)
    code.add_data(url)
    code.make(fit=True)
    return code.get_matrix()


def webcast_box(screen,url):
    matrix=webcast_matrix(url)
    modules=len(matrix)
    scale=max(1,int(114*screen.scale/modules))
    size=scale*modules
    paper=screen.palette.get(WHITE,WHITE)
    img=Image.new("RGB",(modules,modules),paper)
    pen=ImageDraw.Draw(img)
    for y,row in enumerate(matrix):
        for x,dark in enumerate(row):
            if dark:
                pen.point((x,y),fill="black")
    x,y=screen.xy(716,176)
    screen.image.paste(img.resize((size,size),Image.Resampling.NEAREST),(x-size//2,y-size//2))
    screen.text(716,251,"Watch webcast",14,MINT,True,"m",119,11)


def weather_box(screen,data):
    if data["rows"][0].get("webcast"):
        conditions=data.get("conditions","")
        parts=conditions.split(" · ")
        text=screen.text
        view=data.get("options",{}).get("visibility",True)
        pad=data.get("options",{}).get("weather",True)
        screen.shape("rounded_rectangle",(532,101,648,278),radius=9,fill="#192c43",outline="#39536c")
        if pad:
            text(590,124,parts[0].upper() if len(parts)>1 else "PAD WEATHER",12,MINT,True,"m",105,9)
            text(590,158,parts[1] if len(parts)>1 else conditions or "Pending",28,WHITE,True,"m",104,12)
            text(590,185," · ".join(parts[2:]),14,PALE,anchor="m",limit=106,minimum=10)
        if view:
            text(590,224 if pad else 170,"VIEWING",12,PALE,True,"m",106,10)
            text(590,251 if pad else 205,data["outlook"][0],18,MINT,True,"m",106,11)
        return
    text=screen.text
    opts=data.get("options",{})
    conditions=data.get("conditions","")
    label,reason=data["outlook"]
    show_view=opts.get("visibility",True)
    show_pad=opts.get("weather",True)
    screen.shape("rounded_rectangle",(544,99,776,282),radius=12,fill="#192c43",outline="#39536c")
    if show_pad:
        fields=conditions.split(" · ")
        heading=fields[0] if len(fields)>1 else "Pad weather"
        value=fields[1] if len(fields)>1 else conditions or "Pending"
        text(559,122,heading.upper(),14,MINT,True,limit=202,minimum=11)
        text(559,158 if show_view else 180,value,36,WHITE,True,limit=202)
        text(559,187 if show_view else 224," · ".join(fields[2:]),16,PALE,limit=202,minimum=11)
    if show_view:
        if show_pad:
            screen.shape("line",(559,206,761,206),fill="#39536c")
        color={"Likely":"#68f5ac","Maybe":"#ffda64","Unlikely":"#ff868d"}.get(label,WHITE)
        text(559,227 if show_pad else 137,"VIEWING OUTLOOK",13,PALE,True)
        text(559,256 if show_pad else 182,label,22 if show_pad else 29,color,True,limit=202)
        if not show_pad:
            text(559,228,reason,15,PALE,limit=202,minimum=11)


def mission_panel(screen,data,e):
    text=screen.text
    state=data["state"]
    t=e["target"]
    if state=="On hold":
        text(24,212,"HOLD",76,"#ffcc86",True,limit=300)
        if data.get("at"):
            text(24,267,"Last checked "+clock(data["at"]),15,PALE,limit=330)
        text(315,183,"TIME TO SCHEDULED TARGET" if data["now"]<t else "SCHEDULED TARGET PASSED",15,PALE,True,limit=322)
    elif state:
        message=state
        text(24,213,message,47,"#ffcc86" if not e.get("result") else WHITE,True,limit=540)
    else:
        text(24,222,"T−",70,PALE,True)
        for y in (202,232):
            screen.shape("ellipse",(326,y,337,y+11),fill="#508197")
    window=timing(e)
    timing_line=("Scheduled "+clock(t) if state else "Target "+clock(t))
    if "Window:" in window:
        timing_line+="    /    Window "+window.split("Window: ")[1].split("  ·  Timer")[0]
    if data.get("show_weather",True) and not state:
        weather_box(screen,data)
    pad=e.get("padLaunches")
    attempt=e.get("agencyYear")
    provider=e.get("provider") or "Provider"
    count=f"{pad:,} launch"+("" if pad==1 else "es") if pad is not None else ""
    context=f"{provider} attempt #{attempt} in {local(t).year}" if attempt else ""
    history="   ·   ".join(filter(None,[e["pad"]+" · "+count if count else "",context]))
    if state=="On hold":
        history=""
        timing_line="HOLD may have cleared since the last check. Follow the live webcast for updates."
    text(24,302,timing_line,17,WHITE,True,limit=390 if history else 752,minimum=12)
    if history:
        text(776,302,history,14,PALE,anchor="r",limit=350,minimum=11)
    cards=[]
    stages=e.get("boosters",[])
    if stages:
        names=", ".join(dict.fromkeys(s["name"] for s in stages if s["name"]))
        prior=", ".join(dict.fromkeys(s["previous"] for s in stages if s["previous"]))
        if names or prior:
            cards.append(("BOOSTER" if len(stages)==1 else "BOOSTERS",names or "Previous flight",
                          ("Last · " if names and prior else "")+prior))
        types=", ".join(dict.fromkeys(s["landing"] for s in stages if s["landing"]))
        sites=", ".join(dict.fromkeys(s["site"] for s in stages if s["site"]))
        if types:
            cards.append(("RECOVERY PLAN",types,sites))
    cards.append(("MISSION",e.get("missionType") or e.get("provider") or e["rocket"],e.get("orbit") or ""))
    compact=bool(e.get("payload"))
    step=762/len(cards)
    for i,(title,main,sub) in enumerate(cards):
        x=24+step*i
        screen.shape("rounded_rectangle",(x,321,x+step-10,403 if compact else 439),radius=9,fill="#192c43",outline="#39536c")
        text(x+10,338 if compact else 345,title,12,MINT,True,limit=step-30,minimum=11)
        text(x+10,362 if compact else 378,main,18,WHITE,True,limit=step-30,minimum=12)
        text(x+10,386 if compact else 412,sub,14,PALE,limit=step-30,minimum=11)
    if compact:
        payload_panel(screen,e["payload"])
    text(24,466,"Launch Library 2",12,PALE)
    if data.get("show_weather",True) and not state:
        text(776,466,"Open-Meteo.com",12,PALE,anchor="r")
    return screen


def background(data,size):
    global ZONE,HOUR24
    opts=data.get("options",{})
    ZONE=ZoneInfo(opts.get("zone","America/New_York"))
    HOUR24=opts.get("hour24",False)
    show=data.get("show_weather",True)
    compact=data.get("compact",not show)
    level=night_level(opts,data["now"]) if data["synced"] else (opts.get("brightness",80) if opts.get("night") else 0)
    if approaching(data) and opts.get("dayOnApproach",False):
        level=0
    link=data["rows"][0].get("webcast") if data["rows"] else None
    screen=Surface(size,level,not focused(data) and not link)
    text=screen.text
    now,rows = data["now"],data["rows"]
    e = rows[0] if rows else {}
    sample = data.get("demo")
    screen.shape("ellipse",(24,14,47,37),outline=MINT,width=2)
    screen.shape("line",(17,38,54,12),fill=MINT,width=2)
    screen.shape("ellipse",(46,12,52,18),fill=WHITE)
    text(65,26,opts.get("title","Space Coast Launches").upper(),20,WHITE,True,limit=350)
    info="Sample schedule · Not live" if sample else ""
    if not sample and data["state"]=="Stale schedule" and data.get("at"):
        info="Stale · "+age(now,data["at"])
    if data.get("code"):
        info="Setup code  "+data["code"]
    if info:
        text(642,26,info,17 if data.get("code") else 15,MINT if data.get("code") else
             "#ffcc86",limit=222,anchor="r")
        screen.shape("line",(658,17,658,35),fill="#39536c")
    text(776,26,clock(now)+" "+local(now).strftime("%Z") if data["synced"] else "—",17,WHITE,True,"r",111,11)
    final=approaching(data)
    text(24,78,"LAUNCH STATUS" if focused(data) and not final else f"FINAL {data.get('approachMinutes',30)} MIN" if final else "NEXT LAUNCH",14,"#ffcc86" if final else PALE,True)
    if e:
        go = e["status"]=="Go" and not data["state"]
        screen.shape("rounded_rectangle",(141,67,203,89),radius=5,fill="#10423e" if go else "#173757")
        text(172,78,("PENDING" if data["state"].startswith(("Awaiting","Launch unconfirmed")) else e["status"].upper()),13,MINT if go else "#b9deff",True,"m",56,10)
        home=(opts.get("lat",weather.HOME[0]),opts.get("lon",weather.HOME[1]))
        details,angle=weather.pad_info(home,e.get("coords"),opts.get("units","F"))
        if angle is not None:
            cx,cy=screen.xy(232,78)
            screen.shape("ellipse",(220,66,244,90),outline="#508197",width=1)
            a=math.radians(angle)
            def point(forward,right=0):
                return (cx+round(screen.scale*(forward*math.sin(a)+right*math.cos(a))),
                        cy+round(screen.scale*(-forward*math.cos(a)+right*math.sin(a))))
            screen.pen.polygon([point(10),point(-6,5),point(-3),point(-6,-5)],fill=screen.palette.get(MINT,MINT))
        chance=e.get("probability")
        text(253 if angle is not None else 222,78,details,16,WHITE if e.get("coords") else PALE,True,limit=212 if chance is not None else 350,minimum=11)
        if chance is not None:
            text(476,78,f"Launch probability {chance:g}%",14,MINT,True,limit=166,minimum=11)
    room=499 if focused(data) and show and not data["state"] else 575
    text(24,114,e.get("name","Launch schedule"),35,WHITE,True,limit=room,minimum=22)
    meta = "  ·  ".join(filter(None,[e.get("provider") if focused(data) else None,e["rocket"],e["facility"],e["pad"]])) if e else "Kennedy Space Center  ·  Cape Canaveral SFS"
    if not e:
        meta="Checking selected launch sites" if not data.get("at") else "Selected launch sites"
    badges=data.get("badges",[])
    offset=0
    if badges and badges[0]:
        label=badges[0]+"   /   "
        text(24,145,label,16,"#ffcc86",True)
        offset=round(font(round(16*screen.scale),True).getlength(label)/screen.sx)
    text(24+offset,145,meta,17,"#d1e0ef",limit=min(room,560)-offset)
    if link:
        webcast_box(screen,link)
    if focused(data):
        return mission_panel(screen,data,e)
    state = data["state"]
    if state:
        text(24,201,"HOLD" if state=="On hold" else state,40,"#ffcc86" if state=="On hold" else MINT,True,limit=535)
    elif final:
        text(24,199,"T−",68,PALE,True)
        for x,unit in ((202,"MINUTES"),(394,"SECONDS")):
            text(x,248,unit,13,PALE,True,"m")
        for y in (179,204):
            screen.shape("ellipse",(293,y,303,y+10),fill="#508197")
    else:
        for i,unit in enumerate(("DAYS","HOURS","MINUTES","SECONDS")):
            x = 67+i*132
            text(x,245,unit,13,PALE,True,"m")
            if i<3:
                for y in (188,207):
                    screen.shape("ellipse",(x+63,y,x+69,y+6),fill="#508197")
    text(24,272,("HOLD may have cleared since the last check. Follow the live webcast for updates." if state=="On hold" else timing(e)),17,WHITE,limit=752 if state=="On hold" else 598,minimum=12)
    if compact and show:
        screen.shape("rectangle",(0,289,800,319),fill="#192c43")
        conditions=data.get("conditions","")
        reason=data["outlook"][1] if opts.get("visibility",True) or not conditions else ""
        summary="   ·   ".join(filter(None,[conditions,reason])) or "Pad weather unavailable"
        text(24,304,summary,16,WHITE,True,limit=620)
        if conditions:
            text(776,304,"Open-Meteo.com",12,PALE,anchor="r")
    elif show:
        label,reason = data["outlook"]
        color,bg = {"Likely":("#68f5ac","#0b322f"),"Maybe":("#ffda64","#342f21"),
                    "Unlikely":("#ff868d","#391e2d")}.get(label,("#c1d0df","#192c43"))
        screen.shape("rectangle",(0,289,800,365),fill=bg)
        screen.shape("rectangle",(0,289,4,365),fill=color)
        screen.shape("ellipse",(33,311,51,329),outline=color,width=2)
        for x,y in ((0,-1),(1,-1),(-1,-1),(-1,0),(1,0)):
            screen.shape("line",(42+13*x,320+13*y,42+17*x,320+17*y),fill=color,width=2)
        screen.shape("rounded_rectangle",(30,327,68,343),radius=8,fill=bg,outline=color,width=2)
        screen.shape("ellipse",(39,318,60,339),fill=bg,outline=color,width=2)
        screen.shape("rectangle",(40,329,60,340),fill=bg)
        place=opts.get("place","South Vero Beach").upper()
        conditions=data.get("conditions","")
        text(87,313,conditions or place+"   /   VIEWING OUTLOOK",14,"#dae5ee",True,limit=564)
        text(87,340,label.upper(),20,color,True)
        start = 97+round(font(round(20*screen.scale),True).getlength(label.upper())/screen.sx)
        text(start,340,"·  "+reason,19,WHITE,limit=665-start)
        text(776,319,"Open-Meteo.com",12,PALE,anchor="r",limit=105,minimum=10)
        if opts.get("visibility",True) and data.get("wxAt") and data["synced"]:
            text(776,340,("Cached " if data.get("wxOffline") else "")+age(now,data["wxAt"]),13,PALE,anchor="r")
    header,step=((334,32) if show else (306,38)) if compact else (382,38)
    text(24,header,"ALSO UPCOMING",14,PALE,True)
    text(776,header,ZONE.key.replace("_"," "),14,PALE,anchor="r",limit=390)
    for i,item in enumerate(rows[1:5 if compact else 3]):
        y = header+16+step//2+step*i
        screen.shape("line",(24,y-step//2,776,y-step//2),fill="#263950")
        badge=badges[i+1] if i+1<len(badges) else ""
        chance=item.get("probability")
        if chance is not None:
            text(24,y,f"{chance:g}%",15,MINT,True,limit=46,minimum=11)
        text(78 if chance is not None else 24,y,(badge+" · " if badge else "")+item["name"],17,"#ffcc86" if badge else WHITE,True,limit=281 if chance is not None else 335)
        site = item["facility"].replace("Kennedy Space Center","KSC").replace("Cape Canaveral SFS","CCSFS")
        text(374,y,site+"  ·  "+item["pad"],16,PALE,limit=218)
        t = item["target"]
        text(776,y,"On hold" if item.get("held") else day(t)+" · "+clock(t) if t else "TBD",16,WHITE,True,"r",173)
    return screen


class Panel:
    def __init__(self):
        self.key=None
        self.previous=None

    def update(self,data,size):
        now=data["now"]
        # A row, status, clock minute or displayed age change invalidates the static layer.
        final=approaching(data)
        focus=focused(data)
        left=math.ceil(data["rows"][0]["target"]-now) if final else 0
        phase=2 if focus and left<=10 else 1 if focus and left<=60 else 0
        key=(size,final,focus,phase,bool(focus and data["rows"][0]["target"]>now),{k:v for k,v in data.items() if k!="now"},int(now//60),
             tuple(age(now,data[k]) for k in ("at","wxAt") if data.get(k)))
        full=key!=self.key
        if full:
            self.layer=background(data,size)
            self.base=self.layer.image.copy()
            self.previous=None
            self.key=key
        dirty=[]
        if focus and data["state"]=="On hold":
            layer=self.layer
            delta=math.ceil(data["rows"][0]["target"]-now)
            minutes,seconds=divmod(max(0,delta),60)
            value=f"{minutes:02}:{seconds:02}" if delta>0 else "Confirming status"
            rect=(*layer.xy(308,202),*layer.xy(645,274))
            layer.image.paste(self.base.crop(rect),rect)
            layer.text(315,235,value,56 if delta>0 else 30,WHITE,True,limit=318)
            dirty.append(rect)
        if not data["state"]:
            remain=max(0,math.ceil(data["rows"][0]["target"]-now))
            values=(remain//86400,remain//3600%24,remain//60%60,remain%60)
            if final:
                values=divmod(remain,60)
            layer=self.layer
            for i,value in enumerate(values):
                if self.previous and value==self.previous[i]:
                    continue
                x,radius=(202+i*192,78) if final else (67+i*132,56)
                if focus:
                    x,radius=226+i*211,94
                    rect=(*layer.xy(x-radius,158),*layer.xy(x+radius,287))
                    layer.image.paste(self.base.crop(rect),rect)
                    layer.text(x,222,f"{value:02}",150 if phase==2 else 135,
                               "#ffcc86" if phase else MINT,True,"m",radius*2-5)
                    dirty.append(rect)
                    continue
                rect=(*layer.xy(x-radius,155 if final else 159),*layer.xy(x+radius,239 if final else 234))
                layer.image.paste(self.base.crop(rect),rect)
                layer.text(x,196 if final else 198,f"{value:02}",108 if final else 72,MINT,True,"m",radius*2-7)
                dirty.append(rect)
            self.previous=values
        return self.layer.image,None if full else dirty


def render(data,size=(800,480)):
    return Panel().update(data,size)[0]
