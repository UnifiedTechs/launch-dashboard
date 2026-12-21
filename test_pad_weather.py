"""Check forecast/current transitions using isolated pad and viewer readings."""
import tempfile,unittest
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from unittest.mock import Mock,patch
import server,settings,weather,webpanel,draw
from test_display import event,t


class PadWeatherTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.owner=settings.Settings(Path(temp.name))
        self.owner.options.update(visibility=False,units="C")
        self.owner.update_catalog=Mock()
        self.board=server.Board(self.owner.folder,owner=self.owner)
        self.board.synced=True
        self.board.launch.refresh=Mock()
        self.board.launch.data=dict(at=t-950,value=[dict(event)])
        self.pad=event["coords"]
        self.board.local.get=Mock(side_effect=self.response)

    def response(self,url):
        query=parse_qs(urlsplit(url).query)
        self.assertEqual([float(query[k][0]) for k in ("latitude","longitude")],self.pad)
        payload=dict(latitude=self.pad[0],longitude=self.pad[1],utc_offset_seconds=0)
        if "current" in query:
            payload.update(current=dict(temperature_2m=23,weather_code=0))
        else:
            self.assertEqual(query["forecast_days"],["7"])
            payload.update(hourly=dict(time=["2027-03-14T07:00","2027-03-14T08:00"],
                                       temperature_2m=[16,20],weather_code=[1,3]))
        return payload

    def read(self,now):
        with patch("server.time.time",return_value=now):
            self.board.refresh()
            data=self.board.view(now)
            web=webpanel.snapshot(self.board,False)
            self.assertEqual(data["conditions"],web["conditions"])
            return data

    def test_exact_switch(self):
        forecast=self.read(t-901)
        self.assertEqual(forecast["conditions"],"Pad forecast · 18°C · Overcast")
        current=self.read(t-900)
        self.assertEqual(current["conditions"],"Pad now · 23°C · Clear")
        self.assertEqual(self.read(t-899)["conditions"],current["conditions"])
        self.assertEqual(self.board.local.get.call_count,2)
        self.assertEqual(self.read(t)["conditions"],"")

    def test_slip_discards_current(self):
        self.read(t-900)
        self.board.launch.data["value"][0]["target"]=t+1800
        self.assertNotIn("23°C",self.board.view(t-899)["conditions"])
        self.assertIn("Pad forecast · 20°C",self.read(t-899)["conditions"])

    def test_far_horizon_never_shows_cached_temp(self):
        self.board.local.data=dict(at=t-950,value=[self.pad,23,0,0])
        self.board.launch.data["value"][0]["target"]=t+20*86400
        for visible in [True,False]:
            self.owner.options["visibility"]=visible
            data=self.read(t-920)
            self.assertEqual(data["conditions"],"")
            self.assertEqual(data["outlook"][1],"Outside forecast range")
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.background(data,(1280,720))
                self.assertIn("Outside forecast range",[c.args[3] for c in text.call_args_list])
        self.board.local.get.assert_not_called()

    def test_no_legacy_viewer_reading(self):
        self.board.local.data=dict(at=t-950,value=[self.pad,91,1])
        self.assertNotIn("91",self.board.view(t-902)["conditions"])
        self.assertIn("18°C",self.read(t-901)["conditions"])

    def test_disabled_and_missing_inputs(self):
        for changes in [dict(held=True),dict(target=None),dict(coords=None)]:
            self.board.launch.data["value"]=[dict(event,**changes)]
            self.assertFalse(self.read(t-901)["conditions"])
        self.owner.options["weather"]=False
        self.board.launch.data["value"]=[event]
        self.assertFalse(self.read(t-901)["conditions"])
        self.board.local.get.assert_not_called()

    def test_switch_keeps_provider_pause(self):
        self.read(t-901)
        self.board.local.limits({"Retry-After":"300"})
        data=self.read(t-900)
        self.assertNotIn("18°C",data["conditions"])
        self.assertEqual(self.board.local.get.call_count,1)
