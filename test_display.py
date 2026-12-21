import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.error import URLError

import launches
import server
import weather


def record(**changes):
    raw = dict(id="flight",name="Rocket | Sample",
               status={"id":"1","abbrev":"Go"},net_precision={"name":"Minute"},
               net="2027-03-14T07:30:00Z",window_start="2027-03-14T07:30:00Z",
               window_end="2027-03-14T07:30:00Z",
               pad={"location":{"id":"27"},"latitude":"28.61","longitude":"-80.6"})
    return dict(raw,**changes)


event = launches.normalize(record())
t = event["target"]
fine = [10,15,20,20000,0,0]
cloud = [75,25,20,20000,0,3]
fog = [10,10,10,300,0,45]
good = [fine]*3
bad = [fine,cloud,cloud]


class ScheduleTests(unittest.TestCase):
    def test_five_including_tbd_skip_next_page(self):
        for timed in (0,1,5):
            records=[record(id=str(i),status={"id":"1" if i<timed else "2"}) for i in range(5)]
            get=Mock(return_value={"results":records,"next":launches.URL+"&offset=100"})
            rows=launches.schedule(get,"27,12,27")
            self.assertEqual(len(rows),5)
            self.assertEqual(sum(bool(r["target"]) for r in rows),timed)
            get.assert_called_once()
            self.assertIn("location__ids=12,27",get.call_args.args[0])

    def test_only_distinct_selected_launches_count(self):
        from urllib.parse import urlsplit,parse_qs
        first=[record(id=str(i)) for i in range(4)]
        first.extend([first[0],record(id="other",pad={"location":{"id":12}}),
                      record(id="scrub",status={"name":"Scrubbed"})])
        get=Mock(side_effect=[{"results":first,"next":launches.URL+"&location__ids=12&offset=100"},
                              {"results":[record(id="last",status={"id":"2"})]}])
        rows=launches.schedule(get,"27,10")
        self.assertEqual([r["id"] for r in rows],["0","1","2","3","last"])
        self.assertEqual(get.call_count,2)
        for call in get.call_args_list:
            query=parse_qs(urlsplit(call.args[0]).query)
            self.assertEqual(query["location__ids"],["10,27"])
        self.assertEqual(query["offset"],["100"])

    def test_sort_and_paginate(self):
        first = record(id="month",net_precision={"abbrev":"M"})
        get = Mock(side_effect=[{"results":[first],"next":launches.URL},
                                {"results":[record()],"next":None}])
        rows = launches.schedule(get)
        self.assertEqual(rows,[event,launches.normalize(first)])
        self.assertIsNone(rows[1]["target"])
        self.assertEqual(event["coords"],[28.61,-80.6])
        self.assertEqual(event["name"],"Sample")

    def test_status(self):
        for status in ["Scrubbed","Postponed","Success","In Flight","Failure"]:
            self.assertIsNone(launches.normalize(record(status={"name":status})))
        for precision in (None,{"name":"Day"},{"abbrev":"Q1"}):
            self.assertIsNone(launches.normalize(record(net_precision=precision))["target"])
        self.assertIsNone(launches.normalize(record(status={"id":"2"}))["target"])
        self.assertEqual(launches.schedule(lambda _:{"results":[record(pad={"location":{"id":99}})]}),[])

    def test_rate_limit(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        feed = server.Feed(Path(tmp.name)/"launch.json",600)
        feed.limits({"X-RateLimit-Remaining":"0","X-RateLimit-Reset":"900","Retry-After":"120"})
        self.assertGreater(feed.block-server.time.monotonic(),899)
        get = Mock()
        feed.refresh(get)
        get.assert_not_called()


class WeatherTests(unittest.TestCase):
    def test_rules(self):
        for rows,expected in [([good,good],"Likely"),([bad,bad],"Unlikely"),
            ([bad],"Maybe"),([bad,good],"Maybe"),([[fine,fine,cloud]]*2,"Maybe"),
            ([[fog,fine,fine]]*2,"Unlikely"),([[fine,None,fine]],"Unavailable"),
            ([[[35,0,0,10000,0,0]]*3],"Maybe"),([],"Pending")]:
            self.assertEqual(weather.score(rows)[0],expected)
        self.assertIn("vary",weather.score([good,bad])[1])

    def test_points(self):
        grid = []
        for lat,lon in weather.points(event["coords"]):
            hourly = {key:[value]*96 for key,value in zip(weather.FIELDS.split(","),fine)}
            hourly["time"]=[f"2027-03-{14+i//24:02}T{i%24:02}:00" for i in range(96)]
            grid.append(dict(latitude=lat,longitude=lon,utc_offset_seconds=0,hourly=hourly))
        self.assertEqual(len(weather.parse(grid,event["coords"],days=4)),96)
        with self.assertRaises(ValueError):
            weather.parse(grid[::-1],event["coords"],days=4)

    def test_window(self):
        self.assertEqual(len(weather.hours(event)),1)
        self.assertEqual(len(weather.hours(dict(event,end=t+7200))),3)


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.board = server.Board(self.root)
        self.board.synced = True
        self.feed = self.board.launch

    def load(self, rows):
        self.feed.data = dict(value=rows,at=t-100)

    def test_sync_hold_slip_and_zero(self):
        self.load([event])
        self.assertEqual(self.board.view(t)["state"],"Awaiting launch confirmation")
        self.load([dict(event,target=t+60)])
        self.assertEqual(self.board.view(t)["state"],"")
        self.board.synced = False
        self.assertEqual(self.board.view(t)["state"],"Syncing clock")
        self.board.synced = True
        self.load([launches.normalize(record(status={"id":5}))])
        self.assertEqual(self.board.view(t-1)["state"],"On hold")
        self.assertEqual(self.board.view(t)["state"],"Awaiting launch confirmation")
        self.load([dict(event,target=None)])
        self.assertEqual(self.board.view(t)["state"],"Time TBD")

    @patch("server.print")
    def test_failure_and_reboot(self,log):
        failure = Mock(side_effect=URLError("offline"))
        self.feed.refresh(failure)
        self.assertEqual(self.board.view(t)["state"],"Schedule unavailable")
        self.feed.due = 0
        self.feed.refresh(lambda get:[])
        now = self.feed.data["at"]
        self.assertEqual(self.board.view(now)["state"],"No launches listed")
        self.feed.due = 0
        self.feed.refresh(lambda get:[event])
        self.feed.due = 0
        self.feed.refresh(failure)
        self.assertTrue(self.board.view(now)["offline"])
        self.assertEqual(log.call_count,2)
        reboot = server.Board(self.root)
        reboot.synced = True
        self.assertEqual(reboot.view(now)["rows"],[event])
        self.assertEqual(reboot.view(now+2800)["state"],"Stale schedule")
        self.assertEqual({p.name for p in self.root.iterdir()},{"launch.json","launch.retry"})

    def test_weather_age(self):
        self.load([event])
        self.board.wx.data = dict(at=t-120,value=[event["coords"],{str(h):good for h in (t-1800,t+1800)},list(weather.HOME)])
        self.assertEqual(self.board.view(t-1)["outlook"][0],"Likely")
        self.board.wx.data["at"]-=7200
        self.assertEqual(self.board.view(t-1)["outlook"][0],"Stale")
        self.load([dict(event,target=t+800000)])
        self.assertEqual(self.board.view(t-1)["outlook"][0],"Pending")


if __name__=="__main__":
    unittest.main()
