import unittest
from unittest.mock import patch
import launches,server,draw
from test_display import event,record,t
from display import demo


class WebcastTests(unittest.TestCase):
    url="https://www.youtube.com/watch?v=rq7SLpK5vlY"

    def test_absent_and_invalid(self):
        for url in (None,"","javascript:void(0)","https://youtube.com.fake.invalid/watch",
                    "https://x.com@invalid.test/abc","http://youtu.be/abc","https://x.com/",
                    "https://www.youtube.com/redirect?x=abc","https://x.com/"+"q"*240):
            self.assertIsNone(launches.webcast({"vid_urls":[{"url":url}]}))
        self.assertFalse(server.valid_value([dict(event,webcast="file:///etc/passwd")],"launch"))

    def test_prefers_live_then_official(self):
        a=dict(type=dict(name="Official Webcast"),url=self.url)
        b=dict(type=dict(name="Unofficial Webcast"),url="https://x.com/i/broadcasts/demo")
        self.assertEqual(launches.webcast(dict(vid_urls=[b,a])),self.url)
        b.update(live=True)
        self.assertEqual(launches.webcast(dict(vid_urls=[a,b])),b["url"])
        self.assertIsNone(launches.webcast(dict(vid_urls=[dict(a,type=dict(name="Interview"))])))

    def test_one_request(self):
        calls=[]
        def fetch(url):
            calls.append(url)
            return record(vid_urls=[dict(url=self.url)])
        row=launches.detail(fetch,[event],"12,27")[0]
        self.assertEqual(len(calls),1)
        self.assertEqual(row["webcast"],self.url)
        self.assertTrue(server.valid_value([row],"launch"))

    def test_cache_and_hold_warning(self):
        data=demo(t,"likely",t)
        data.update(state="On hold",at=t-20)
        data["rows"][0].update(held=True,status="Hold",target=t+100)
        for url in [None,self.url]:
            data["rows"][0].update(webcast=url)
            with patch.object(draw.Surface,"text",autospec=True) as text:
                draw.render(data,(1280,720))
                labels=[c.args[3] for c in text.call_args_list]
                self.assertTrue(any("HOLD may have cleared" in s for s in labels))
                self.assertEqual("Watch webcast" in labels,bool(url))
        self.assertIs(draw.webcast_matrix(self.url),draw.webcast_matrix(self.url))
