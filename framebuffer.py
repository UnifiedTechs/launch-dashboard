"""Linux fbdev output. Support standard truecolor Pi HDMI framebuffers."""
import mmap
import os
import socket
import struct
from PIL import Image, ImageChops


def layout(info,stride):
    w,h,vw,vh,x,y,bits,gray = info[:8]
    channels = tuple(info[8:17])
    rgb565 = bits==16 and channels==(11,5,0,5,6,0,0,5,0)
    rgb888 = bits in (24,32) and channels==(16,8,0,8,8,0,0,8,0)
    if gray or not (rgb565 or rgb888):
        raise RuntimeError(f"Unsupported framebuffer {bits} bpp {channels}")
    size = bits//8
    if not w or not h or stride<(x+w)*size or h+y>vh or w+x>vw:
        raise RuntimeError("Unexpected framebuffer geometry")
    return w,h,y*stride+x*size,size


def paint(memory,geometry,stride,image):
    w,h,offset,size = geometry
    if image.size!=(w,h):
        ratio = min(w/image.width,h/image.height)
        scaled = image.resize((round(image.width*ratio),round(image.height*ratio)),Image.Resampling.BILINEAR)
        image = Image.new("RGB",(w,h),"#050d1c")
        image.paste(scaled,((w-scaled.width)//2,(h-scaled.height)//2))
    if size==2:
        # Pack little-endian RGB565 with Pillow lookup tables instead of a Python pixel loop.
        r,g,b = image.split()
        low = ImageChops.add(g.point([(n & 28)<<3 for n in range(256)]),
                             b.point([n>>3 for n in range(256)]))
        high = ImageChops.add(r.point([n & 248 for n in range(256)]),
                              g.point([n>>5 for n in range(256)]))
        raw = Image.merge("LA",(low,high)).tobytes()
    else:
        raw = image.tobytes("raw","BGRX" if size==4 else "BGR")
    line = w*size
    if stride==line:
        memory[offset:offset+len(raw)] = raw
    else:
        for index in range(h):
            start = offset+index*stride
            memory[start:start+line] = raw[index*line:(index+1)*line]


def heartbeat():
    """Only signal systemd after successfully writing a frame."""
    address = os.getenv("NOTIFY_SOCKET")
    if not address or not os.getenv("WATCHDOG_USEC"):
        return
    if address.startswith("@"):
        address = "\0"+address[1:]
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as channel:
        channel.settimeout(1)
        channel.sendto(b"WATCHDOG=1",address)


def present(memory,geometry,stride,image,regions):
    if regions is None:
        paint(memory,geometry,stride,image)
        return
    _,_,offset,size=geometry
    for left,top,right,bottom in regions:
        window=(right-left,bottom-top,offset+top*stride+left*size,size)
        paint(memory,window,stride,image.crop((left,top,right,bottom)))


def run(next_frame):
    import fcntl
    import time
    with open("/dev/fb0","r+b",buffering=0) as device:
        info = struct.unpack_from("=17I",fcntl.ioctl(device,0x4600,bytes(160)))
        with open("/sys/class/graphics/fb0/stride") as f:
            stride = int(f.read())
        geometry = layout(info,stride)
        with mmap.mmap(device.fileno(),stride*info[3]) as mem:
            fcntl.ioctl(0,0x4B3A,1)  # KDSETMODE, KD_GRAPHICS
            try:
                while True:
                    image,regions=next_frame(geometry[:2])
                    present(mem,geometry,stride,image,regions)
                    heartbeat()
                    time.sleep(1-time.time()%1)
            finally:
                fcntl.ioctl(0,0x4B3A,0)
