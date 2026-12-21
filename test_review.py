"""Offline regressions from the eleven-issue dashboard review."""
import time,tempfile,unittest
from unittest.mock import patch,Mock
from pathlib import Path
import server,settings,launches,weather,webpanel
from test_display import event,good,record

class Review(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.now=1800000000
        self.owner=settings.Settings(self.root)
        self.board=server.Board(self.root,owner=self.owner)
        self.board.synced=True
        self.feed=self.board.launch

    def test_corrupt_change_entry(self):
        server.atomic(self.root/'launch.json',dict(at=self.now,value=[event],changes={event['id']:['Delayed']}))
        board=server.Board(self.root)
        board.synced=True
        self.assertTrue(board.view(self.now)["rows"])
        self.assertEqual(board.launch.data["changes"],{})
        board.launch.refresh(lambda _:[event])
        self.assertFalse(board.launch.failed)

    def test_missing_catalog_after_reboot(self):
        opts=dict(settings.DEFAULT,sites="99999",dashboard=False,weather=False,visibility=False,port=9000)
        self.owner.catalog['items']['99999']='New site'
        self.owner.sessions.add("owner")
        self.owner.post('/save',opts,'owner')
        # Simulate loss of the downloaded catalog. The bundled one lacks this new site.
        owner=settings.Settings(self.root)
        self.assertEqual((owner.options['dashboard'],owner.options['weather'],owner.options['port']),(False,False,9000))

    def test_budget_clock_rollback(self):
        with patch('server.time.time',return_value=self.now):
            for i in range(10):self.feed.reserve(launches.URL)
        with patch('server.time.time',return_value=self.now-5):
            self.assertEqual(self.feed.status()['calls'],10)
            with self.assertRaises(RuntimeError):self.feed.reserve(launches.URL)

    def test_default_sites_checked(self):
        server.atomic(self.root/'launch.json',dict(at=self.now,sites='12,27',value=[dict(event,site='11')]))
        self.assertFalse(server.Board(self.root).view(self.now)['rows'])

    def test_malformed_page_does_not_replace_good_cache(self):
        self.feed.refresh(lambda _:[event])
        self.feed.due=0
        page={'results':[{'id':'broken'}],'count':1}
        with patch("server.print"):
            self.feed.refresh(lambda _:launches.schedule(lambda url:page))
        self.assertEqual(self.feed.error,"Invalid schedule data")
        self.assertTrue(self.feed.data['value'])

    def test_forecast_after_midnight(self):
        midnight=self.now//86400*86400
        now=midnight+300
        flight=dict(event,target=midnight+900,start=None,end=None)
        self.feed.data=dict(at=now,value=[flight])
        self.owner.options.update(days=7)
        grid={str(midnight+3600*i):good for i in range(7*24)}
        self.board.wx.data=dict(at=now,value=[event['coords'],grid,list(weather.HOME)])
        self.assertEqual(self.board.view(now)['outlook'][0],'Likely')
        self.assertIn('Partial window',self.board.view(now)['outlook'][1])

    def test_rain_alignment_only_needs_next_rain(self):
        # Only precipitation is required from the following hour.
        points=weather.points(event['coords'])
        data=[]
        for lat,lon in points:
            h={k:[v]*96 for k,v in zip(weather.FIELDS.split(','),good[0])}
            h['time']=[time.strftime('%Y-%m-%dT%H:%M',time.gmtime(i*3600)) for i in range(96)]
            h['visibility'][1]=None
            data.append(dict(latitude=lat,longitude=lon,utc_offset_seconds=0,hourly=h))
        grid=weather.parse(data,event['coords'],days=4)
        self.assertEqual(weather.score(weather.aligned(grid,[0]))[0],'Likely')
        self.assertTrue(server.valid_value([event["coords"],grid,list(weather.HOME)],"weather"))
        self.assertEqual(weather.score(weather.aligned(grid,[3600]))[0],'Unavailable')
        grid["3600"][0][4]=None
        self.assertEqual(weather.score(weather.aligned(grid,[0]))[0],'Unavailable')

    def test_24_hour_transition(self):
        with patch('server.time.time',return_value=self.now),patch('server.time.monotonic',return_value=100):
            self.feed.refresh(lambda _:[dict(event,target=self.now+86400+60)])
        with patch('server.time.time',return_value=self.now+901),patch('server.time.monotonic',return_value=1001):
            self.assertTrue(server.near(self.feed.data['value'],self.now+901))
            self.feed.refresh(lambda _:[event])
            self.assertGreater(self.feed.data['at'],self.now)

    def test_stale_editor_does_not_undo_other_device(self):
        self.owner.sessions.update(['phone','pc'])
        phone=dict(self.owner.options,revision=self.owner.revision)
        pc=dict(self.owner.options,revision=self.owner.revision)
        self.owner.post('/save',dict(phone,weather=False,dashboard=False),'phone')
        with self.assertRaises(settings.SettingsConflict):
            self.owner.post('/save',dict(pc,brightness=40),'pc')
        self.assertFalse(self.owner.options['dashboard'])

    def test_persistent_provider_limit(self):
        self.feed.limits({'Retry-After':'3600'})
        self.assertGreater(server.Board(self.root).launch.status()['next'],3500)

    def test_local_weather_only_state(self):
        self.owner.options.update(weather=True,visibility=False)
        self.feed.data=dict(at=self.now,value=[event])
        self.assertTrue(self.board.view(self.now)['compact'])

    def test_retry_catalog_after_restart(self):
        self.owner.catalog["at"]=0
        def page(url):
            self.feed.reserve(url)
            return dict(results=[dict(id=12,name="Cape")],count=2,next=settings.CATALOG+"?offset=1")
        self.feed.get=page
        with patch("server.time.time",return_value=self.now):
            self.owner.update_catalog(self.feed)
            second=settings.Settings(self.root)
            second.catalog["at"]=0
            second.update_catalog(self.feed)
            self.assertEqual(self.feed.status()['calls'],1)


    def test_bad_preferences_keep_independent_fields(self):
        server.atomic(self.root/"options.json",dict(settings.DEFAULT,title="Mine",port=8100,
                      nightStart="07:00",nightEnd="14:00",days=999))
        with patch("settings.print"):
            owner=settings.Settings(self.root)
        self.assertTrue(owner.recovery)
        self.assertEqual([owner.options[k] for k in ("title","port","nightStart","nightEnd")],
                         ["Mine",8100,"07:00","14:00"])
        self.assertFalse(any(owner.options[k] for k in ("dashboard","weather","visibility")))

    def test_launch_cadence_does_not_override_delay(self):
        for restart in (False,True):
            with patch("server.time.time",return_value=self.now),patch("server.time.monotonic",return_value=100):
                feed=self.feed
                feed.data={"at":self.now,"value":[dict(event,target=self.now+86460)]}
                server.atomic(feed.path,feed.data)
                feed.regular=True
                feed.limits({"Retry-After":"2700"})
            with patch("server.time.time",return_value=self.now+901),patch("server.time.monotonic",return_value=1001):
                if restart:feed=server.Board(self.root).launch
                load=Mock()
                feed.refresh(load)
                load.assert_not_called()
                self.assertGreater(feed.status()["next"],1700)

    def test_budget_expires_by_elapsed_time(self):
        with patch("server.time.time",return_value=self.now),patch("server.time.monotonic",return_value=10):
            for _ in range(10):self.feed.reserve(launches.URL)
        with patch("server.time.time",return_value=self.now+7200),patch("server.time.monotonic",return_value=11):
            self.assertEqual(self.feed.status()["calls"],10)
        with patch("server.time.time",return_value=self.now-100),patch("server.time.monotonic",return_value=3612):
            self.assertEqual(self.feed.status()["calls"],0)
            self.feed.reserve(launches.URL)
            self.assertEqual(self.feed.status()["calls"],1)

    def test_empty_and_cancelled_schedules(self):
        with self.assertRaises(launches.ScheduleFormatError):
            launches.schedule(lambda _:dict(results=[{"id":"partial","pad":{"location":{"id":27}}}]))
        self.assertIsNone(launches.normalize(record(net=None,status={"id":2}))["target"])
        self.assertEqual(launches.schedule(lambda _:dict(results=[],count=0)),[])
        self.assertEqual(launches.schedule(lambda _:dict(results=[dict(status={"name":"Cancelled"})])),[])
        with self.assertRaises(launches.ScheduleFormatError):
            launches.schedule(lambda _:dict(results=[],count=5))

    def test_change_history_rejects_bad_labels(self):
        import signals_launch
        for value in [None,[],{event["id"]:["Unknown",self.now+10]},
                      {event["id"]:["Delayed","bad"]},{"other":["Delayed",self.now+10]}]:
            snap=dict(at=self.now,value=[event],changes=value)
            self.assertEqual(signals_launch.clean_changes(snap),{})

    def test_invalid_override_uses_saved_port(self):
        import os
        listener=webpanel.Listener(self.owner,settings.Handler)
        with patch.dict(os.environ,SETUP_PORT="not-a-port"),patch.object(listener,"open",side_effect=OSError) as op,patch("webpanel.print"):
            self.assertIsNone(listener.start())
            self.assertEqual(op.call_args_list[0].args[0],self.owner.options["port"])
            self.assertFalse(listener.override)

    def test_midnight_horizons(self):
        start=self.now//86400*86400
        now=start+300
        for days in range(4,17):
            self.owner.options.update(days=days)
            grid={str(start+3600*i):good for i in range(days*24)}
            self.board.wx.data=dict(at=now,value=[event['coords'],grid,list(weather.HOME)])
            for delta,expected in [(900,"Likely"),(days*86400-7200,"Likely"),(days*86400-300,"Pending"),(days*86400,"Pending")]:
                target=start+delta
                flight=dict(event,target=target,start=target-1800,end=target+1800)
                self.feed.data=dict(at=now,value=[flight])
                self.assertEqual(self.board.view(now)['outlook'][0],expected)
