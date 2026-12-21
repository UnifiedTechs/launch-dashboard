"""Native framebuffer and private-network setup page."""
import argparse
import json
import signal
import threading
import time
from urllib.request import urlopen

from draw import Panel
from server import Board, CACHE


def demo(now,variant,base):
    t = base+117156
    first = dict(name="Starlink Group 12-24",rocket="Falcon 9",facility="Kennedy Space Center",
                 pad="LC-39A",coords=[28.608,-80.604],status="Go",target=t,start=t,end=t+7200)
    rows = [first,dict(name="Project Kuiper KA-06",facility="Cape Canaveral SFS",pad="SLC-41",target=t+145800),
            dict(name="Crew-12",facility="Kennedy Space Center",pad="LC-39A",target=t+282600)]
    outlook = {"likely":("Likely","Mostly clear toward the Cape"),
               "maybe":("Maybe","Conditions vary during window"),
               "unlikely":("Unlikely","Extensive clouds toward the Cape")}[variant]
    return dict(rows=rows,now=now,synced=True,demo=True,state="",outlook=outlook)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live",action="store_true")
    mode.add_argument("--pc",action="store_true",help="reuse already-running local preview data")
    parser.add_argument("--save",help="save a single PNG instead of drawing to /dev/fb0")
    parser.add_argument("--sample",choices=["likely","maybe","unlikely"],default="likely")
    args = parser.parse_args()
    if args.live and args.save:
        parser.error("Use --pc --save to capture a running live preview")
    base = int(time.time())
    panel = Panel()
    if args.live:
        import settings
        owner = settings.Settings(CACHE)
        board = Board(CACHE,owner.options["sites"],owner=owner)
        owner.board=board
        web = settings.start(owner)
        poller = threading.Thread(target=board.poll,daemon=True)
        poller.start()

    def frame(size):
        now = time.time()
        if args.live:
            board.check_worker(poller)
            data = board.view(now)
        elif args.pc:
            with urlopen("http://127.0.0.1:8765/state",timeout=4) as r:
                data = json.load(r)
            if data.get("demo"):
                raise RuntimeError("PC feed must be in live mode")
        else:
            data = demo(now,args.sample,base+int((now-base)//117156)*117156)
        return panel.update(data,size)

    if args.save:
        frame((1280,720))[0].save(args.save)
    else:
        import framebuffer
        def stop(*_):
            raise SystemExit
        signal.signal(signal.SIGTERM,stop)
        framebuffer.run(frame)


if __name__=="__main__":
    main()
