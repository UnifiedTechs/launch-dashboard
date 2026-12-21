import tempfile,unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import settings,webpanel,server,draw
from display import demo

class NightTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.owner=settings.Settings(Path(tmp.name))
        self.owner.sessions.add('test')
        self.opts=self.owner.options
        self.start=datetime(2026,12,20,22,tzinfo=ZoneInfo(self.opts["zone"])).timestamp()

    def test_boundaries_and_timezone(self):
        level=lambda t:webpanel.night_level(self.opts,self.start+t)
        self.assertEqual([level(t) for t in (-1,0,7200,32399,32400)],[0,80,80,80,0])
        self.opts.update(zone="America/Los_Angeles")
        self.assertEqual(level(0),0)
        self.opts.update(nightStart="18:00",nightEnd="20:00",brightness=35)
        self.assertEqual([level(t) for t in (-3600,0,3600)],[35,35,0])
        self.opts["night"]=False
        self.assertEqual(level(0),0)

    def test_validation_and_persistence(self):
        legacy={k:v for k,v in self.opts.items() if k not in settings.NIGHT_KEYS}
        self.assertFalse(settings.clean(legacy,self.owner.catalog['items'])['dayOnApproach'])
        for opts in [dict(nightStart="24:00"),dict(nightEnd="01:60"),dict(nightStart="07:00"),
                     dict(night=False,brightness=0),dict(brightness=101),dict(brightness=10.5),
                     dict(dayOnApproach=1),dict(night="yes")]:
            with self.assertRaises(ValueError):
                settings.clean(dict(self.opts,**opts),self.owner.catalog["items"])
        new=dict(self.opts,nightStart="21:15",nightEnd="05:35",brightness=43,dayOnApproach=True)
        self.owner.post("/save",new,"test")
        self.assertEqual(settings.Settings(self.owner.folder).options,new)

    def test_default_dark_countdown_and_override(self):
        data=demo(self.start,"likely",self.start)
        data.update(options=self.opts)
        data["rows"][0]["target"]=self.start+601
        panel=draw.Panel()
        for delta,override,night in [(0,False,True),(1,False,True),(2,False,True),
                                     (3,True,False),(4,False,True)]:
            data["now"]=self.start+delta
            data["options"]=dict(self.opts,dayOnApproach=override)
            img,dirty=panel.update(data,(1280,720))
            self.assertEqual(bool(panel.layer.palette),night)
            self.assertTrue(img.tobytes()==draw.render(data,(1280,720)).tobytes())
            if delta==2:self.assertEqual(len(dirty),2)
        data.update(state="On hold",options=dict(self.opts,dayOnApproach=True))
        self.assertTrue(draw.background(data,(800,480)).palette)
        data.update(state="",options=dict(self.opts,brightness=10))
        self.assertLessEqual(max(m for _,m in draw.render(data).getextrema()),26)

    def test_web_transition(self):
        board=server.Board(self.owner.folder,owner=self.owner)
        board.synced=True
        with patch("webpanel.time.time",return_value=self.start-1):
            snapshot=webpanel.snapshot(board,False)
            self.assertEqual(snapshot["levels"],[0,80,80])
            self.assertFalse(snapshot["dayOnApproach"])
            self.assertNotIn("nightStart",snapshot)
            board.synced=False
            self.assertEqual(webpanel.snapshot(board,False)["levels"],[80]*3)
        self.assertTrue(draw.night_png().startswith(b"\x89PNG"))

