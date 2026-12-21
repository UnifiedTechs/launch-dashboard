import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen,Request
from urllib.error import HTTPError

import server,settings,webpanel,weather
from test_display import event,good


class WebTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name)
        self.owner=settings.Settings(self.root)
        self.owner.board=server.Board(self.root,owner=self.owner)
        self.owner.sessions.add("test")
        self.owner.board.synced=True
        self.owner.board.launch.data={"at":int(time.time()),"value":[event]}

    def listen(self):
        env=patch.dict(os.environ,SETUP_BIND="127.0.0.1",SETUP_PORT="0")
        env.start()
        self.addCleanup(env.stop)
        http=settings.start(self.owner)
        del os.environ["SETUP_PORT"]
        self.addCleanup(lambda:webpanel.Listener.close(self.owner.listener.current))
        return "http://127.0.0.1:"+str(http.server_port)

    def test_read_only(self):
        base=self.listen()
        self.owner.post("/pair",{},"")
        with urlopen(base+"/") as response:
            self.assertIn(b'href="/settings/"',response.read())
        with urlopen(base+"/settings/") as response:
            self.assertIn(b'Pi health',response.read())
        data=json.load(urlopen(base+"/display/data"))
        self.assertNotIn("code",data)
        self.assertNotIn("options",data)
        self.assertNotIn("place",data)
        self.assertNotIn("direction",data)
        self.assertNotIn("coords",data["rows"][0])
        auth=Request(base+"/display/data",headers={"X-Session":"test"})
        self.assertIn("direction",json.load(urlopen(auth)))
        self.assertEqual(self.owner.board.launch.calls,[])
        self.owner.post("/save",dict(self.owner.options,dashboard=False),"test")
        self.assertFalse(settings.Settings(self.root).options["dashboard"])
        self.assertEqual(urlopen(base+"/").geturl(),base+"/settings/")
        with self.assertRaises(HTTPError) as err:
            urlopen(base+"/display/data")
        self.assertEqual(err.exception.code,404)

    def test_port_switch_and_collision(self):
        base=self.listen()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1",0))
            probe.listen()
            port=probe.getsockname()[1]
            with self.assertRaises(webpanel.PortError):
                self.owner.post("/save",dict(self.owner.options,port=port),"test")
            self.assertEqual(urlopen(base+"/settings/").status,200)
        self.owner.post("/save",dict(self.owner.options,port=port),"test")
        self.assertEqual(settings.Settings(self.root).options["port"],port)
        self.assertEqual(urlopen(f"http://127.0.0.1:{port}/").status,200)

    def test_metrics(self):
        with patch("webpanel.cpu_sample",side_effect=[(100,40),(200,115)]),patch(
                "webpanel.time.sleep"),patch("webpanel.Path.read_text",return_value=
                "MemTotal: 1024000 kB\nMemFree: 2048 kB\nMemAvailable: 819200 kB"):
            self.assertEqual(webpanel.usage(),dict(cpuPercent=25,ramTotal=1000,ramUsed=200))
        with patch("webpanel.cpu_sample",side_effect=OSError),patch("webpanel.Path.read_text",side_effect=OSError):
            self.assertTrue(all(v is None for v in webpanel.usage().values()))

    def test_adaptive_schedule(self):
        import launches,draw
        from test_display import record
        now=int(time.time())
        board=self.owner.board
        page={"results":[record(id=str(i)) for i in range(6)]}
        rows=launches.schedule(lambda _:page)
        self.assertEqual(len(rows),5)
        self.assertTrue(server.valid_value(rows,"launch"))
        board.launch.data=dict(at=now,value=rows)
        for i,row in enumerate(rows):
            row.update(name="Flight "+str(i),target=now+3600+i*86400)
        for weather_on,visibility,km,days,count in [
                (False,False,300,0,5),(True,False,300,0,5),
                (True,True,10,0,5),(False,True,300,8,5),
                (True,True,300,0,3)]:
            rows[0]["target"]=now+3600+days*86400
            self.owner.options.update(weather=weather_on,visibility=visibility,range_km=km)
            data=board.view(now)
            web=webpanel.snapshot(board,False)
            self.assertEqual(len(web["rows"]),count)
            self.assertEqual(web["compact"],count==5)
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.background(data,(1280,720))
                names=[c.args[3].split(" · ")[-1] for c in text.call_args_list if "Flight " in c.args[3]]
                self.assertEqual(names,[r["name"] for r in web["rows"]])
        self.assertEqual(len(board.launch.data["value"]),5)

    def test_defaults_and_validation(self):
        opts=dict(self.owner.options)
        for item in ("port","days","dashboard"):
            del opts[item]
        self.assertEqual(settings.clean(opts,self.owner.catalog["items"]),settings.DEFAULT)
        for change in (dict(port=22),dict(port=65536),dict(port=6000),dict(days=3),dict(days=17),
                       dict(days=7.5),dict(dashboard=1)):
            with self.assertRaises(ValueError):
                settings.clean(dict(opts,**change),self.owner.catalog["items"])

    def test_forecast_length_and_scope(self):
        now=int(time.time())
        start=now//86400*86400
        pad=event["coords"]
        home=list(weather.HOME)
        board=self.owner.board
        for days in (4,7,16):
            self.owner.options=dict(settings.DEFAULT,days=days)
            self.assertIn("forecast_days="+str(days),weather.url(pad,home,days))
            payload=[]
            for lat,lon in weather.points(pad,home):
                hourly={k:[v]*(24*days) for k,v in zip(weather.FIELDS.split(','),good[0])}
                hourly["time"]=[time.strftime("%Y-%m-%dT%H:%M",time.gmtime(start+i*3600))
                                for i in range(24*days)]
                payload.append(dict(latitude=lat,longitude=lon,utc_offset_seconds=0,hourly=hourly))
            grid=weather.parse(payload,pad,home,days)
            self.assertTrue(server.valid_value([pad,grid,home],"weather"))
            board.wx.data=dict(at=now,value=[pad,grid,home])
            target=start+(days-1)*86400+3600
            board.launch.data=dict(at=now,value=[dict(event,target=target,start=target,end=target)])
            result=board.view(now)["outlook"]
            self.assertEqual(result[0],"Likely")
            self.assertFalse(board.view(now)["compact"])
            self.assertEqual("Preliminary" in result[1],days>4)
            board.launch.data["value"][0]["target"]=start+days*86400
            self.assertEqual(board.view(now)["outlook"][0],"Pending")
            payload[0]["hourly"]["time"].pop()
            with self.assertRaises(ValueError):
                weather.parse(payload,pad,home,days)
