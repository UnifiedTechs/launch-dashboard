import unittest
from PIL import Image
import framebuffer
from display import demo
from draw import render,clock,timing
from launches import stamp


class RenderTests(unittest.TestCase):
    def test_colors(self):
        for sample,rgb in [("likely",(104,245,172)),("maybe",(255,218,100)),("unlikely",(255,134,141))]:
            data = demo(1800000000,sample,1800000000)
            im = render(data)
            self.assertEqual(im.size,(800,480))
            self.assertEqual(im.getpixel((1,300)),rgb)

    def test_states(self):
        data = demo(1800000000,"likely",1800000000)
        data["rows"][0]["name"] = "Extended name "*12
        data["rows"][1]["name"] = "Extended name "*12
        data["outlook"] = ("Pending","Outside forecast range")
        for state in ["Stale schedule","On hold","Time TBD","Awaiting update","Syncing clock"]:
            data["state"] = state
            self.assertEqual(render(data).getpixel((1,300)),(193,208,223))
        data["rows"] = []
        render(data)

    def test_dst(self):
        a = stamp("2027-11-07T05:30:00Z")
        self.assertEqual(clock(a),clock(a+3600))
        line = timing(dict(target=a+60,start=a,end=a+3600))
        for word in ("EDT","EST","Timer to target"):
            self.assertIn(word,line)

    def test_pi_rgb565(self):
        geom = framebuffer.layout((4,1,4,1,0,0,16,0,11,5,0,5,6,0,0,5,0),8)
        im = Image.new("RGB",(4,1))
        im.putdata([(255,0,0),(0,255,0),(0,0,255),(255,255,255)])
        buf = bytearray(8)
        framebuffer.paint(buf,geom,8,im)
        self.assertEqual(buf,bytes.fromhex("00f8 e007 1f00 ffff"))

    def test_framebuffer(self):
        for bits in (24,32):
            size = bits//8
            info = (4,2,5,3,1,1,bits,0,16,8,0,8,8,0,0,8,0)
            geom = framebuffer.layout(info,24)
            buf = bytearray(72)
            framebuffer.paint(buf,geom,24,Image.new("RGB",(8,4),(1,2,3)))
            for row in (24,48):
                self.assertEqual(buf[row+size:row+size+3],bytes([3,2,1]))
                self.assertEqual(buf[row],0)
        with self.assertRaises(RuntimeError):
            framebuffer.layout(info,1)
