"""Capture only our isolated Tk client area with PrintWindow."""
import tkinter as tk
import tempfile, ctypes, struct, zlib
from ctypes import wintypes as w
from pathlib import Path
from anakin.gui import open_app
from anakin.journal import Journal

def capture(root):
    u,g=ctypes.windll.user32,ctypes.windll.gdi32
    h=root.winfo_id()
    width,height=root.winfo_width(),root.winfo_height()
    dc=u.GetDC(h)
    mem=g.CreateCompatibleDC(dc)
    bmp=g.CreateCompatibleBitmap(dc,width,height)
    prev=g.SelectObject(mem,bmp)
    assert u.PrintWindow(h,mem,3)
    g.SelectObject(mem,prev)
    raw=ctypes.create_string_buffer(width*height*4)
    info=struct.pack('<IiiHHIIiiII',40,width,-height,1,32,0,0,0,0,0,0)
    assert g.GetDIBits(mem,bmp,0,height,raw,info,0)
    g.DeleteObject(bmp);g.DeleteDC(mem);u.ReleaseDC(h,dc)
    pixels=raw.raw
    rgb=bytearray(width*height*3)
    for i in range(3):
        rgb[i::3]=pixels[2-i::4]
    def chunk(k,v):
        return struct.pack('>I',len(v))+k+v+struct.pack('>I',zlib.crc32(k+v))
    rows=b''.join(b'\0'+rgb[i:i+width*3] for i in range(0,len(rgb),width*3))
    Path('deliverables/legacy.png').write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b''))
orig=tk.Tk.mainloop
def loop(root):
    root.after(3200,lambda:capture(root))
    root.after(4000,lambda:root.tk.call(root.protocol('WM_DELETE_WINDOW')))
    orig(root)
tk.Tk.mainloop=loop
with tempfile.TemporaryDirectory() as d:
    open_app(Journal(d),Path(d))
