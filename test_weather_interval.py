"""Offline schedule and deadline checks. All times are seconds."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import server
import settings
from test_display import event, t, good


class WeatherIntervalTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.owner=settings.Settings(self.root)
        self.owner.update_catalog=Mock()
        self.board=server.Board(self.root,owner=self.owner)
        self.board.launch.refresh=Mock()
        self.reading=[[27.61,-80.43],25,1]

    def test_boundaries(self):
        for delta,expected in [(21601,1800),(21600,900),(3601,900),(3600,300),
                               (1,300),(0,1800),(-1,1800)]:
            now=t-delta
            data=dict(at=now,value=[event])
            self.assertEqual(server.weather_interval(data,"12,27",now),expected)
        for data in [None,dict(at=t-1,value=[]),dict(at=t-2000,value=[event]),
                     dict(at=t-1,value=[dict(event,held=True)]),
                     dict(at=t-1,value=[dict(event,target=None)]),
                     dict(at=t-1,value=[event],sites="11")]:
            self.assertEqual(server.weather_interval(data,"12,27",t-1),1800)

    def test_both_feeds_and_slip(self):
        self.board.local.refresh=Mock()
        self.board.wx.refresh=Mock()
        with patch("server.time.time",return_value=t):
            for delta,seconds in [(27000,1800),(21600,900),(3600,300),(7200,900),(30000,1800)]:
                self.board.launch.data=dict(at=t,value=[dict(event,target=t+delta)])
                self.board.refresh()
                for feed in (self.board.wx,self.board.local):
                    self.assertEqual(feed.period,seconds)
                    feed.refresh.assert_called_once()
                    feed.refresh.reset_mock()
            self.assertEqual(self.board.launch.period,900)

    def test_refresh_deadlines(self):
        for kind in ("local","wx"):
            feed=getattr(self.board,kind)
            grid={str(t//3600*3600+h*3600):good for h in range(96)}
            result=self.reading if kind=="local" else [event["coords"],grid,self.reading[0]]
            fetch=Mock(return_value=result)
            for elapsed,interval,count in [(0,1800,1),(899,900,1),(900,900,2),
                                           (1199,300,2),(1200,300,3),(1500,1800,3),
                                           (2999,1800,3),(3000,1800,4)]:
                with patch("server.time.time",return_value=t+elapsed),patch(
                        "server.time.monotonic",return_value=100+elapsed):
                    feed.set_weather_interval(interval,t+elapsed)
                    feed.refresh(fetch)
                    self.assertEqual(fetch.call_count,count)

    def test_restart_on_entering_final_hour(self):
        with patch("server.time.time",return_value=t):
            self.board.local.refresh(lambda _: self.reading)
        with patch("server.time.time",return_value=t+600):
            again=server.Board(self.root).local
            again.set_weather_interval(300,t+600)
            fetch=Mock(return_value=self.reading)
            again.refresh(fetch)
            fetch.assert_called_once()

    def test_provider_delay_and_retry_survive(self):
        for kind in ("provider","failure"):
            feed=self.board.local
            with patch("server.time.time",return_value=t),patch("server.time.monotonic",return_value=100):
                if kind=="provider":
                    feed.refresh(lambda _: self.reading)
                    feed.limits({"Retry-After":"2400"})
                else:
                    feed.block=feed.due=0
                    with patch("server.print") as log:
                        feed.refresh(Mock(side_effect=OSError("offline")))
                        log.assert_called_once()
            with patch("server.time.time",return_value=t+60),patch("server.time.monotonic",return_value=160):
                again=server.Board(self.root).local
                for current in (feed,again):
                    current.set_weather_interval(300,t+60)
                    loader=Mock(return_value=self.reading)
                    current.refresh(loader)
                    loader.assert_not_called()


if __name__=="__main__":
    unittest.main()
