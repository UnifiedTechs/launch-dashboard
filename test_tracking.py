import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

import draw,launches,server,settings,webpanel
from test_display import event,record,t


class LaunchTrackingTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.owner=settings.Settings(self.root)
        self.owner.options.update(weather=False,visibility=False)
        self.owner.update_catalog=Mock()
        self.board=server.Board(self.root,owner=self.owner)
        self.board.synced=True
        self.f=self.board.launch
        self.f.data=dict(at=t-900,value=[event],sites='12,27')
        self.f.regular=True
        self.f.due=server.time.monotonic()+900

    def test_all_checkpoints_and_catalog(self):
        times=[]
        def get(url):
            self.f.reserve(url)
            times.append(now-t)
            self.assertIn("/launches/flight/",url)
            return record()
        self.f.get=get
        for now in range(t-600,t+321,10):
            with patch("server.time.time",return_value=now),patch("server.time.monotonic",return_value=now):
                self.board.refresh()
                if now<=t+300:
                    self.owner.update_catalog.assert_not_called()
        self.assertEqual(times,[-600,-300,-180,-60,60,290])
        self.assertTrue(self.owner.update_catalog.called)
        self.assertEqual(self.f.requests[-1][1],"Launch status")

    def test_result_stops_acceleration(self):
        self.f.get=Mock(return_value=record(status=dict(id=6,abbrev="In Flight")))
        with patch("server.time.time",return_value=t+60):
            self.board.refresh()
            self.assertEqual(self.board.view(t+60)["state"],"Liftoff confirmed")
            self.assertEqual(self.f.status()["limit"],12)
            self.assertGreater(self.f.status()["next"],890)
            restored=server.Board(self.root)
            restored.synced=True
            self.assertEqual(restored.view(t+62)["state"],"Liftoff confirmed")

    def test_no_inferred_success(self):
        for offset,state in [(0,"Awaiting launch confirmation"),(299,"Awaiting launch confirmation"),(300,"Launch unconfirmed")]:
            data=self.board.view(t+offset)
            self.assertEqual(data["state"],state)
            self.assertEqual(draw.focused(data),offset<300)

    def test_explicit_outcomes(self):
        for sid,state in [(3,"Launch successful"),(4,"Launch failure"),(7,"Partial failure"),(9,"Payload deployed")]:
            raw=record(status=dict(id=sid))
            self.assertIsNone(launches.normalize(raw))
            self.assertEqual(launches.detail(lambda _:raw,[event],"12,27")[0]["result"],state)

    def test_wrong_flight(self):
        with self.assertRaises(launches.ScheduleFormatError):
            launches.detail(lambda _:record(id="another"),[event],"12,27")

    def test_site_change_cancels_tracking(self):
        self.assertFalse(server.tracking(self.f.data,"11",t))
        self.assertIsNone(server.next_check(self.f.data,"11",t,2))

    def test_hold_and_delay(self):
        raw=record(status=dict(id=5,abbrev="Hold"))
        held=launches.detail(lambda _:raw,[event],"12,27")
        data=dict(at=t-600,value=held)
        self.assertEqual(server.next_check(data,"12,27",t-600,5),t-300)
        self.assertEqual(server.next_check(data,"12,27",t-600,12),t-300)
        self.assertFalse(server.tracking(data,"12,27",t+301))
        moved=launches.detail(lambda _:record(net="2027-03-14T08:30:00Z"),held,"12,27")
        self.assertFalse(server.tracking(dict(data,value=moved),"12,27",t))

    def test_hold_keeps_tracking_through_liftoff(self):
        checks=[]
        def get(url):
            self.f.reserve(url)
            checks.append(now-t)
            return record(status=dict(id=5 if now<t else 6))
        self.f.get=get
        for now in range(t-600,t+301,10):
            with patch("server.time.time",return_value=now),patch("server.time.monotonic",return_value=now):
                self.board.refresh()
                expected="On hold" if now<t else "Awaiting launch confirmation" if now<t+60 else "Liftoff confirmed"
                self.assertEqual(self.board.view(now)["state"],expected)
        self.assertEqual(checks,[-600,-300,-180,-60,60])

    def test_hold_cutoff_and_target_display(self):
        self.f.data.update(value=[dict(event,held=True,status="Hold")],at=t-120)
        panel=draw.Panel()
        for now in [t-90,t-89,t-1,t]:
            data=self.board.view(now)
            self.assertEqual(panel.update(data,(1280,720))[0].tobytes(),draw.render(data,(1280,720)).tobytes())
        self.f.data["at"]=t+60
        self.assertEqual(self.board.view(t+61)["state"],"On hold")
        self.assertEqual(self.board.view(t+300)["state"],"Launch unconfirmed")

    def test_no_two_minute_poll_with_any_budget(self):
        self.f.data.update(value=[dict(event,held=True)],at=t-180)
        self.assertEqual(server.next_check(self.f.data,"12,27",t-180,10),t-60)
        self.assertEqual(server.next_check(self.f.data,"12,27",t-180,11),t-60)

    def test_limit_switch_and_reboot(self):
        with patch("server.time.time",return_value=t-601):
            self.assertEqual(self.f.status()["limit"],12)
            for i in range(12):
                self.f.reserve(launches.URL)
        with patch("server.time.time",return_value=t):
            self.assertEqual(self.f.status()["limit"],14)
            self.f.reserve(launches.URL)
            self.f.reserve(launches.URL)
            with self.assertRaises(RuntimeError):
                self.f.reserve(launches.URL)
            self.assertEqual(server.Board(self.root).launch.status()["calls"],14)
        with patch("server.time.time",return_value=t+301):
            self.assertEqual(self.f.status()["limit"],12)
            self.assertEqual(self.f.status()["calls"],14)
            with self.assertRaises(RuntimeError):
                self.f.reserve(launches.URL)

    def test_metadata_and_privacy(self):
        row=launches.normalize(record(agency_launch_attempt_count_year=42,mission=dict(type="Communications",orbit=dict(name="Low Earth orbit")),launch_service_provider=dict(name="SpaceX")))
        self.f.data.update(value=[row])
        with patch("webpanel.time.time",return_value=t-20):
            public=webpanel.snapshot(self.board,False)
        self.assertEqual(public["rows"][0]["provider"],"SpaceX")
        self.assertEqual(public["rows"][0]["orbit"],"Low Earth orbit")
        self.assertEqual(public["rows"][0]["missionType"],"Communications")
        self.assertEqual(public["rows"][0]["agencyYear"],42)
        self.assertNotIn("direction",public)
        self.assertNotIn("coords",public["rows"][0])

    def test_final_digits_and_fallback(self):
        panel=draw.Panel()
        for delta in [61,60,59,11,10,9,1,0,-300]:
            d=self.board.view(t-delta)
            image,_=panel.update(d,(1280,720))
            self.assertEqual(image.tobytes(),draw.render(d,(1280,720)).tobytes())
        self.owner.options["focus"]=False
        self.assertFalse(draw.focused(self.board.view(t-10)))

    def test_clock_backoff(self):
        self.f.block=10**11
        self.f.get=Mock()
        with patch("server.time.time",return_value=t-60):
            self.board.refresh()
        self.f.get.assert_not_called()

