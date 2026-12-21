import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
import draw,launches,settings,server,webpanel
from test_display import record,event,t


def flight():
    return dict(launcher_flight_number=7,launcher=dict(serial_number="B1103"),
                previous_flight=dict(name="Falcon 9 | Sample mission"),
                landing=dict(attempt=True,type=dict(abbrev="ASDS"),
                             landing_location=dict(name="Of Course I Still Love You")))


class DetailTests(unittest.TestCase):
    def test_probability(self):
        for v in [0,75,100,12.5]:
            self.assertEqual(launches.normalize(record(probability=v))["probability"],v)
        for v in [None,True,101,-1,"90",float("nan")]:
            self.assertIsNone(launches.normalize(record(probability=v))["probability"])

    def test_single_request(self):
        source=record(probability=0,mission=dict(description="Weather   satellite"),
                      rocket=dict(launcher_stage=[flight()]))
        get=Mock(return_value=source)
        row=launches.detail(get,[event],"12,27")[0]
        get.assert_called_once()
        self.assertIn("mode=detailed",get.call_args.args[0])
        self.assertEqual(row["boosters"],[dict(name="B1103 · Flight 7",previous="Sample mission",
                         landing="Drone ship",site="Of Course I Still Love You")])
        self.assertEqual(row["payload"],"Weather satellite")
        self.assertTrue(server.valid_value([row],"launch"))

    def test_recovery(self):
        self.assertEqual(launches.recovery(None),("",""))
        self.assertEqual(launches.recovery(dict(attempt=None)),("",""))
        self.assertEqual(launches.recovery(dict(attempt=False))[0],"Expendable")
        self.assertEqual(launches.recovery(dict(attempt=True,type=dict(abbrev="RTLS"),
                         landing_location=dict(name="Landing Zone 1"))),("Land · Return to site","Landing Zone 1"))

    def test_optional_fields(self):
        row=launches.normalize(record(rocket=dict(launcher_stage=[None,{},dict(launcher=dict(is_placeholder=True,serial_number="TBD"))])))
        self.assertEqual(row["boosters"],[])
        self.assertEqual(row["payload"],"")
        self.assertFalse(server.valid_value([dict(row,boosters=[{}])],"launch"))

    def test_details_render(self):
        with tempfile.TemporaryDirectory() as folder:
            owner=settings.Settings(Path(folder))
            board=server.Board(Path(folder),owner=owner)
            board.synced=True
            row=launches.normalize(record(probability=90,rocket=dict(launcher_stage=[flight()]),
                                          mission=dict(description="Test payload "*60)))
            board.launch.data=dict(value=[row,dict(event,id="next",probability=0)],at=t-200)
            data=board.view(t-60)
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.render(data,(1280,720))
                strings=[c.args[3] for c in text.call_args_list]
                for label in ["Launch probability 90%","PAYLOAD","B1103 · Flight 7","Drone ship","VIEWING OUTLOOK"]:
                    self.assertIn(label,strings)
            with patch("webpanel.time.time",return_value=t-60):
                fields=webpanel.snapshot(board,False)["rows"]
                self.assertEqual([x["probability"] for x in fields],[90,0])
                self.assertEqual(fields[0]["boosters"][0]["previous"],"Sample mission")
            data["options"]=dict(owner.options,focus=False)
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.render(data)
                self.assertIn("0%",[c.args[3] for c in text.call_args_list])

    def test_default_and_saved_window(self):
        with tempfile.TemporaryDirectory() as folder:
            owner=settings.Settings(Path(folder))
            self.assertEqual(owner.options["minutes"],30)
            self.assertEqual(settings.clean(dict(owner.options,minutes=10),owner.catalog["items"])["minutes"],10)
            self.assertFalse(server.tracking(dict(value=[event]),"12,27",t-1800))
