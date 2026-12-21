import json
import tempfile
import time
import unittest
from unittest.mock import Mock,patch
from pathlib import Path
from urllib.error import URLError
from datetime import datetime,timezone

import settings,launches,weather,server,draw,framebuffer
from display import demo
from test_display import record,event,t,good


class UpdateTests(unittest.TestCase):
    def test_schedule_header(self):
        now=1800000000
        data=dict(demo(now,"likely",now),demo=False,at=now-1020)
        for changes,expected in [({},[]),({"offline":True},[]),({"synced":False},[]),({"at":None},[]),
                                 ({"state":"Stale schedule","at":now-2700},["Stale · 45m ago"]),
                                 ({"code":"123456","state":"Stale schedule"},["Setup code  123456"])]:
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.background(dict(data,**changes),(1280,720))
                self.assertEqual(expected,[c.args[3] for c in text.call_args_list if c.args[1]==642])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.owner=settings.Settings(self.root)
        self.board=server.Board(self.root,owner=self.owner)
        self.board.synced=True

    def test_owner(self):
        with self.assertRaises(PermissionError):
            self.owner.post("/settings",{},"")
        self.owner.post("/pair",{},"")
        pin=self.owner.code()
        self.assertEqual(len(pin),6)
        token=self.owner.post("/unlock",dict(code=pin),"")["token"]
        self.assertFalse(self.owner.code())
        values=dict(settings.DEFAULT,title="Pacific Launches",sites="143,11",place="Lompoc",
                    lat=34.639,lon=-120.46,zone="America/Los_Angeles",hour24=True,weather=False)
        self.owner.post("/save",values,token)
        loaded=settings.Settings(self.root).options
        self.assertEqual(loaded,dict(values,sites="11,143"))
        for bad in [dict(sites=""),dict(sites="123456789"),dict(lat=-91),dict(lon=181),dict(zone="Moon")]:
            with self.assertRaises(ValueError):
                self.owner.post("/save",dict(values,revision=self.owner.revision,**bad),token)

    def test_worldwide(self):
        get=Mock(return_value={"results":[record(),record(id="NZ",pad={"location":{"id":10},
                 "latitude":"-39.26","longitude":"177.86"})]})
        rows=launches.schedule(get,"10")
        self.assertIn("location__ids=10",get.call_args.args[0])
        self.assertEqual([r["id"] for r in rows],["NZ"])
        self.assertEqual(rows[0]["coords"],[-39.26,177.86])
        self.assertGreaterEqual(len(self.owner.catalog["items"]),69)
        self.assertIn("Vandenberg",self.owner.catalog["items"]["11"])

    def test_partial_refresh(self):
        feed=self.board.launch
        feed.refresh(lambda _:[event])
        old=feed.data
        feed.due=0
        responses=Mock(side_effect=[{"results":[record(id="new")],"next":launches.URL},URLError("test")])
        with patch("server.print") as log:
            feed.refresh(lambda _:launches.schedule(responses))
            log.assert_called_once()
        self.assertTrue(feed.failed)
        self.assertIs(feed.data,old)

    def test_restart_guard(self):
        self.board.launch.limits({"Retry-After":"3600"})
        op=Mock()
        again=server.Board(self.root)
        again.launch.refresh(op)
        op.assert_not_called()
        self.assertGreater(again.launch.block-time.monotonic(),3590)

    def test_request_budget(self):
        feed=self.board.launch
        for _ in range(11):
            feed.reserve(launches.URL)
        feed.reserve(settings.CATALOG)
        restarted=server.Board(self.root).launch
        self.assertEqual(restarted.status()["limit"],12)
        self.assertEqual(restarted.status()["calls"],12)
        with self.assertRaises(RuntimeError):
            restarted.reserve(launches.URL)
        self.assertGreater(restarted.status()["next"],3500)

    def test_poll_spacing(self):
        for delay,interval in [(90000,1800),(86400,900),(600,300),(-10,50)]:
            feed=self.board.launch
            feed.due=0
            def load(get):
                feed.reserve(launches.URL)
                return [dict(event,target=int(time.time())+delay)]
            feed.refresh(load)
            self.assertAlmostEqual(feed.status()["next"],interval,delta=1)

    def test_restart_failure(self):
        with patch("server.print") as log:
            self.board.launch.refresh(Mock(side_effect=URLError("test")))
            log.assert_called_once()
        again=server.Board(self.root)
        self.assertTrue(again.launch.failed)
        self.assertEqual(again.launch.retry,900)
        self.assertGreater(again.launch.resume,time.time()+898)

    def test_reject_cache(self):
        for filename,value in [("launch",[dict(event,status=None)]),
                ("launch",[dict(event,target="tomorrow")]),("weather",[[32,0],{"bad":[]},[0,0]]),
                ("local",[[50,20],None,0])]:
            path=self.root/(filename+".json")
            path.write_text(json.dumps(dict(at=t,value=value)))
            self.assertIsNone(server.Feed(path,600).data)
        draw.render(server.Board(self.root).view(t))

    def test_stalled_poller(self):
        worker=Mock()
        worker.is_alive.return_value=True
        self.board.launch.failed=True
        self.board.check_worker(worker)
        self.board.progress-=91
        with self.assertRaises(RuntimeError):
            self.board.check_worker(worker)

    def test_weather_switches(self):
        self.owner.update_catalog=Mock()
        self.board.launch.data=dict(at=t-1,value=[event])
        self.board.launch.refresh=Mock()
        self.board.wx.refresh=Mock()
        self.board.local.refresh=Mock()
        with patch("server.time.time",return_value=t-1):
            for local,visibility in [(False,False),(True,False),(False,True),(True,True)]:
                self.owner.options=dict(settings.DEFAULT,weather=local,visibility=visibility)
                self.board.wx.refresh.reset_mock()
                self.board.local.refresh.reset_mock()
                self.board.refresh()
                self.assertEqual(self.board.local.refresh.called,local)
                self.assertEqual(self.board.wx.refresh.called,visibility)
                self.assertEqual(self.board.view(t-1)["show_weather"],local or visibility)
        self.owner.options=dict(settings.DEFAULT,lat=34.64,lon=-120.46)
        self.assertEqual(self.board.view(t-1)["outlook"][0],"Distant")
        self.owner.options=dict(settings.DEFAULT,sites="11")
        self.assertFalse(self.board.view(t-1)["rows"])

    def test_outlook_distance_units(self):
        self.board.launch.data=dict(at=t-1,value=[event])
        for units,label in (("F","186 miles"),("C","300 km")):
            self.owner.options=dict(settings.DEFAULT,units=units)
            with patch("weather.distance",return_value=300):
                self.assertEqual(self.board.view(t-1)["outlook"][0],"Pending")
            with patch("weather.distance",return_value=300.01):
                self.assertIn(label,self.board.view(t-1)["outlook"][1])

    def test_range_migration_and_persistence(self):
        old=dict(settings.DEFAULT,title="Old preferences")
        old.pop("range_km")
        server.atomic(self.root/"options.json",old)
        owner=settings.Settings(self.root)
        self.assertEqual(owner.options["range_km"],300)
        self.assertEqual(owner.options["title"],"Old preferences")
        owner.sessions.add("test")
        owner.post("/save",dict(old,range_km=160.9344),"test")
        self.assertEqual(settings.Settings(self.root).options["range_km"],160.9344)
        for x in (-10,0,20017,float("nan"),True,"20"):
            with self.assertRaises(ValueError):
                owner.post("/save",dict(old,range_km=x,revision=owner.revision),"test")

    def test_range_controls_requests_and_view(self):
        self.board.launch.data=dict(at=t-1,value=[event])
        self.owner.update_catalog=Mock()
        self.board.launch.refresh=Mock()
        self.board.wx.refresh=Mock()
        with patch("server.time.time",return_value=t-1):
            for radius,inside in ((50,False),(200,True)):
                self.owner.options=dict(settings.DEFAULT,weather=False,range_km=radius)
                self.board.wx.refresh.reset_mock()
                self.board.refresh()
                self.assertEqual(self.board.wx.refresh.called,inside)
                view=self.board.view(t-1)
                self.assertEqual(view["outlook"][0],"Pending" if inside else "Distant")
                self.assertEqual(view["rows"],[event])

    def test_health(self):
        with self.assertRaises(PermissionError):
            self.owner.post("/health",{},"")
        self.owner.sessions.add("test")
        with patch("settings.Path.read_text",return_value="48600"),patch(
                "settings.subprocess.check_output",return_value="throttled=0x50004"):
            health=self.owner.post("/health",{},"test")["pi"]
            self.assertEqual(health["temp"],48.6)
            self.assertEqual(health["active"],["Throttling"])
            self.assertEqual(health["history"],["Undervoltage","Throttling"])
        with patch("settings.Path.read_text",side_effect=OSError),patch(
                "settings.subprocess.check_output",side_effect=OSError):
            self.assertEqual(settings.hardware(),dict(temp=None,active=None,history=None))

    def test_compass(self):
        for pad,angle in [([1,0],0),([0,1],90),([-1,0],180),([0,-1],270)]:
            self.assertAlmostEqual(weather.bearing([0,0],pad),angle)
        self.assertAlmostEqual(weather.bearing([0,179],[0,-179]),90)
        self.assertIsNone(weather.bearing([0,0],[0,0]))
        self.assertIsNone(weather.bearing([0,0],[0,180]))
        self.assertIsNone(weather.pad_info(weather.HOME,None,"F")[1])
        self.assertIn("70 mi",weather.pad_info(weather.HOME,[28.608,-80.604],"F")[0])
        self.assertIn("112 km",weather.pad_info(weather.HOME,[28.608,-80.604],"C")[0])
        self.assertIn("351° true",weather.pad_info(weather.HOME,[28.608,-80.604],"F")[0])

    def test_precipitation_interval(self):
        for rain,expected in ((0,"Likely"),(1,"Maybe")):
            grid={str(i*3600):[p[:] for p in good] for i in range(2)}
            grid[str(rain*3600)][0][4]=3
            self.assertEqual(weather.score(weather.aligned(grid,[0]))[0],expected)
        self.assertEqual(weather.score(weather.aligned(grid,[3600]))[0],"Unavailable")
        self.assertEqual(weather.points([0,-179],[0,179])[1][1],-180)

    def test_native_dirty_updates(self):
        size=1280,720
        for show in [True,False]:
            data=dict(demo(1800000000,"likely",1800000000),show_weather=show)
            panel=draw.Panel()
            buf=bytearray(1280*720*2)
            for tick in [0,1,2,37,60]:
                data["now"]=1800000000+tick
                image,regions=panel.update(data,size)
                self.assertEqual(image.size,size)
                if tick==1:
                    self.assertEqual(len(regions),1)
                framebuffer.present(buf,(1280,720,0,2),2560,image,regions)
                ref=bytearray(len(buf))
                framebuffer.paint(ref,(1280,720,0,2),2560,draw.render(data,size))
                self.assertTrue(buf==ref)
                self.assertEqual(image.getpixel((0,0)),(9,22,41))
                self.assertEqual(image.getpixel((1279,719)),(9,22,41))

    def test_time_zone_and_format(self):
        d=demo(1800000000,"likely",1800000000)
        try:
            draw.render(dict(d,options=dict(settings.DEFAULT,zone="Asia/Tokyo",hour24=True)))
            self.assertEqual(draw.clock(t),"16:30")
        finally:
            draw.render(d)
