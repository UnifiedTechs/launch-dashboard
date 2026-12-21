import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import draw,server,settings,webpanel,signals_launch,launches
from test_display import event


class SignalTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.owner=settings.Settings(self.root)
        self.owner.sessions.add("paired")
        self.board=self.owner.board=server.Board(self.root,owner=self.owner)
        self.board.synced=True
        self.now=int(time.time())
        self.row=dict(event,target=self.now+1800)
        self.board.launch.data=dict(at=self.now,value=[self.row])

    def test_approach_settings(self):
        data=self.board.view(self.now)
        self.assertTrue(draw.approaching(data))
        self.assertFalse(draw.approaching(self.board.view(self.now-.1)))
        for enabled,minutes in [(True,1),(False,30),(True,60)]:
            opts=dict(self.owner.options,approach=enabled,minutes=minutes)
            self.owner.post("/save",dict(opts,revision=self.owner.revision),"paired")
            self.assertEqual(settings.Settings(self.root).options,opts)
            self.row["target"]=self.now+60*minutes
            self.assertEqual(webpanel.snapshot(self.board,False)["approachMinutes"],minutes if enabled else 0)
            self.assertEqual(draw.approaching(self.board.view(self.now)),enabled)
            self.assertFalse(draw.approaching(self.board.view(self.now-1)))
        with patch.object(draw.Surface,"text",autospec=True) as output:
            draw.render(self.board.view(self.now))
            self.assertIn("60",[c.args[3] for c in output.call_args_list])
        for invalid in (0,61,False,2.5,"15"):
            with self.assertRaises(ValueError):
                settings.clean(dict(opts,minutes=invalid),self.owner.catalog["items"])
        self.row["held"]=True
        self.assertFalse(draw.approaching(self.board.view(self.now)))

    def test_transition(self):
        panel=draw.Panel()
        for delay in (1801,1800,1799,61,60,59,1,0):
            self.row["target"]=self.now+1800
            data=self.board.view(self.now+1800-delay)
            image,_=panel.update(data,(1280,720))
            self.assertTrue(image.tobytes()==draw.render(data,(1280,720)).tobytes())

    def test_change_persistence(self):
        feed=self.board.launch
        feed.refresh(lambda _:[dict(self.row,target=self.now+2400)])
        after=server.Board(self.root).launch
        self.assertEqual(after.data["changes"][event["id"]][0],"Delayed")
        changes=signals_launch.changes
        self.assertEqual(changes(after.data,after.data["value"],self.now+60),after.data["changes"])
        self.assertFalse(changes(after.data,after.data["value"],self.now+90000))
        self.assertFalse(changes(after.data,[dict(self.row,id="new")],self.now))
        for update,label in [(dict(held=True),"On hold"),(dict(target=None),"Time TBD"),({},"Earlier")]:
            self.assertEqual(changes(after.data,[dict(self.row,**update)],self.now)[event["id"]][0],label)

    def test_twilight(self):
        from calendar import timegm
        for hour,minute,expected in [(12,0,False),(18,35,True),(5,30,True),(0,0,False)]:
            target=timegm((2026,3,20,hour,minute,0))
            self.assertEqual(signals_launch.twilight(target,0,0),expected)
            self.assertEqual(signals_launch.twilight(target-3600,0,15),expected)
        self.assertEqual(signals_launch.badges([dict(event,target=None)],{},0),[""])

    def test_diagnostics(self):
        feed=self.board.launch
        for url in [launches.URL,launches.URL+"&offset=100",settings.CATALOG]:
            feed.reserve(url)
        h=server.Board(self.root).launch.status()
        self.assertEqual(h["calls"],3)
        self.assertEqual([r[1] for r in h["requests"]],["Schedule","Schedule page 2","Site catalog"])
        self.assertGreater(webpanel.system_info(self.root)["totalGiB"],0)
        with self.assertRaises(PermissionError):
            self.owner.post("/health",{},"")
