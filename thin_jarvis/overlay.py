"""A small, animated holographic sphere for JARVIS voice activity."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import queue
import time
import tkinter as tk
from typing import Callable
from .status_io import read_json,write_json

from PIL import Image, ImageDraw, ImageFilter, ImageTk


TRANSPARENT = "#010203"
SIZE = 112
SCALE = 2  # Supersampled edges, capped at 30 fps.
FRAME_MS = 33
ACTIVE_STATES = {"listening", "thinking", "speaking"}


def render_orb(phase: float, activity: float) -> Image.Image:
    """Render concentric optics, a rotating triangular sphere, and energy waves."""
    n = SIZE * SCALE
    center = n / 2
    image = Image.new("RGBA", (n, n))
    pen = ImageDraw.Draw(image)
    cyan = (158, 239, 252)
    pale = (229, 252, 255)
    dim = (119, 218, 236)
    energy = max(0.0,min(1.0,(activity-0.4)/0.6))
    wave_size = 0.65 + 2.6 * activity + 3.0 * energy
    breathing = (0.35 + 1.25 * activity) * math.sin(phase * 0.65)
    breathing += 1.7 * energy * math.sin(phase*1.6)
    instrument_pulse = 1 + .045*energy*math.sin(phase*1.6)

    def ring(radius: float, color: tuple[int, int, int, int], width: int = 1) -> None:
        r = radius * instrument_pulse * SCALE
        pen.ellipse((center-r, center-r, center+r, center+r), outline=color, width=width)

    def wave(radius: float, offset: float, strength: float) -> list[tuple[float, float]]:
        points = []
        for i in range(145):
            a = math.tau * i / 144
            undulation = (0.52 * math.sin(4*a + phase*0.56 + offset)
                          + 0.28 * math.sin(7*a - phase*0.37 + offset*1.7)
                          + 0.20 * math.sin(11*a + phase*0.29 - offset))
            r = (radius - 2*energy + breathing + strength * wave_size * undulation) * SCALE
            points.append((center + r*math.cos(a), center + r*math.sin(a)))
        return points

    # A restrained bloom behind the outermost energy contour, never a solid halo.
    haze = Image.new("RGBA", (n, n))
    haze_pen = ImageDraw.Draw(haze)
    haze_pen.line(wave(45, 0.2, 1.1), fill=(*cyan, 30), width=2*SCALE)
    image.alpha_composite(haze.filter(ImageFilter.GaussianBlur(2*SCALE)))
    pen = ImageDraw.Draw(image)

    for radius, offset, opacity in ((48, 0.2, 105), (46, 1.8, 132), (43.5, 3.7, 85)):
        pen.line(wave(radius, offset, 1.0), fill=(*cyan, min(245,int(opacity*(1+0.65*energy)))), width=SCALE+round(energy*SCALE*.7), joint="curve")
    for i in range(58):
        a = i * 2.399963 + phase * (0.05 if i % 2 else -0.035)
        radius = 45 + 3.5 * math.sin(i*1.31 + phase*0.32)
        x = center + radius*SCALE*math.cos(a)
        y = center + radius*SCALE*math.sin(a)
        dot = 0.42*SCALE
        pen.ellipse((x-dot, y-dot, x+dot, y+dot), fill=(*cyan, 72 + i % 5 * 10))

    # Clearly visible voice-driven bars; listening keeps the original quiet optics.
    if energy > .03:
        for i in range(18):
            a=math.tau*i/18+phase*.30
            reach=energy*(2.0+4.0*(.5+.5*math.sin(phase*1.4+i*.9)))
            r0=40.7; r1=r0+reach
            points=((center+r0*SCALE*math.cos(a),center+r0*SCALE*math.sin(a)),
                    (center+r1*SCALE*math.cos(a),center+r1*SCALE*math.sin(a)))
            pen.line(points,fill=(*pale,int(70+165*energy)),width=2*SCALE)

    # The reference has several discrete circular instrument layers around the mesh.
    for radius, opacity in ((40, 92), (37.5, 104), (34.5, 138), (29.5, 112), (25.2, 148)):
        ring(radius, (*dim, opacity), SCALE)
    for i in range(48):
        a = math.tau*i/48 + phase*0.07
        long_tick = i % 4 == 0
        r0, r1 = (35.5, 39.2) if long_tick else (36.5, 38.0)
        p0 = (center+r0*SCALE*math.cos(a), center+r0*SCALE*math.sin(a))
        p1 = (center+r1*SCALE*math.cos(a), center+r1*SCALE*math.sin(a))
        pen.line((p0, p1), fill=(*cyan, 155 if long_tick else 72), width=SCALE)

    # Three inclined orbits provide depth; rear halves are fainter than front.
    for orbit, tilt in ((31.4, 0.42), (30.0, -0.73), (26.8, 1.17)):
        rotation = phase * (0.12 if tilt > 0 else -0.09) + tilt
        ca, sa = math.cos(rotation), math.sin(rotation)
        for half in (0, 1):
            points: list[tuple[float, float]] = []
            for j in range(73):
                a = math.pi * (j/72 + half)
                x = orbit*math.cos(a)
                y = orbit*0.37*math.sin(a)
                if math.hypot(x, y) < 22:
                    if len(points) > 1:
                        pen.line(points, fill=(*cyan, 82 if half == 0 else 155), width=SCALE, joint="curve")
                    points = []
                    continue
                points.append((center+SCALE*(x*ca-y*sa), center+SCALE*(x*sa+y*ca)))
            if len(points) > 1:
                pen.line(points, fill=(*cyan, 82 if half == 0 else 155), width=SCALE, joint="curve")

    # Orthographic projection of a rotating latitude/longitude triangle mesh.
    # Back-facing edges remain visible but dim, preserving the see-through sphere.
    rows, columns = 6, 10
    yaw = phase * 0.29
    pitch = 0.30 + 0.13*math.sin(phase*0.21)
    vertices = []
    for row in range(rows):
        latitude = -math.pi/2 + math.pi*(row+0.5)/rows
        ring_vertices = []
        for col in range(columns):
            longitude = math.tau*(col + 0.5*(row % 2))/columns
            x = math.cos(latitude)*math.cos(longitude)
            y = math.sin(latitude)
            z = math.cos(latitude)*math.sin(longitude)
            xr = x*math.cos(yaw) + z*math.sin(yaw)
            zr = -x*math.sin(yaw) + z*math.cos(yaw)
            yr = y*math.cos(pitch) - zr*math.sin(pitch)
            depth = y*math.sin(pitch) + zr*math.cos(pitch)
            ring_vertices.append((center+19*SCALE*xr, center+19*SCALE*yr, depth))
        vertices.append(ring_vertices)

    edges = []
    for row in range(rows):
        for col in range(columns):
            nxt = (col+1) % columns
            edges.append((vertices[row][col], vertices[row][nxt]))
            if row+1 < rows:
                edges.append((vertices[row][col], vertices[row+1][col]))
                edges.append((vertices[row][col], vertices[row+1][nxt if row % 2 else (col-1) % columns]))
    edges.sort(key=lambda edge: (edge[0][2]+edge[1][2])*0.5)
    for start, end in edges:
        depth = (start[2]+end[2])*0.5
        opacity = int(68 + 96*(depth+1)/2)
        pen.line((start[:2], end[:2]), fill=(*pale, opacity), width=SCALE)
    ring(19.2, (*pale, 212), SCALE)
    ring(21.0, (*cyan, 112), SCALE)

    return image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)


class JarvisOverlay:
    def __init__(self, events: "queue.SimpleQueue[tuple[str, str]]", on_fatal: Callable[[str], None]) -> None:
        self.events = events
        self.on_fatal = on_fatal
        self.state = "standby"
        self.phase = 0.0
        self.activity = 0.0
        self.last_frame = time.perf_counter()
        self.speaking_frames = 0
        self.peak_activity = 0.0
        self.root = tk.Tk()
        self.root.withdraw() # Never flash the orb before the first wake.
        self.root.title("Thin JARVIS status")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=TRANSPARENT)
        self.root.geometry(f"{SIZE}x{SIZE}+16+16")
        self.canvas = tk.Canvas(self.root, width=SIZE, height=SIZE,
                                bg=TRANSPARENT, highlightthickness=0, bd=0)
        self.canvas.pack()
        self.image_item = self.canvas.create_image(0, 0, anchor="nw")
        self.photo = ImageTk.PhotoImage(render_orb(self.phase, self.activity))
        self.canvas.itemconfigure(self.image_item, image=self.photo)
        self.root.update_idletasks()
        self.root.wm_attributes("-transparentcolor", TRANSPARENT)
        self._make_click_through()
        self.root.withdraw()
        self.root.after(FRAME_MS, self._tick)

    def _make_click_through(self) -> None:
        hwnd = int(self.root.tk.call("wm", "frame", self.root._w), 0)
        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
        user32.SetWindowLongW.restype = ctypes.c_long
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, style | 0x20 | 0x80 | 0x08000000)

    def _tick(self) -> None:
        try:
            while True:
                state, detail = self.events.get_nowait()
                if state == "fatal":
                    self.on_fatal(detail)
                    self.root.destroy()
                    return
                was_visible = self.state in ACTIVE_STATES
                self.state = state
                is_visible = state in ACTIVE_STATES
                if is_visible and not was_visible:
                    self.root.deiconify()
                    self.root.lift()
                elif was_visible and not is_visible:
                    self.root.withdraw()
        except queue.Empty:
            pass

        now = time.perf_counter()
        dt = min(now - self.last_frame, 0.1)
        self.last_frame = now
        target = {"speaking": 1.0, "thinking": 0.40, "listening": 0.16}.get(self.state, 0.025)
        attack = 18.0 if self.state == 'speaking' else 6.0
        self.activity += (target - self.activity) * (1 - math.exp(-dt * attack))
        self.phase += dt * (0.75 + 5.5 * self.activity)
        self.peak_activity=max(self.peak_activity,self.activity)
        if self.state=='speaking':self.speaking_frames+=1
        if self.state in ACTIVE_STATES:
            self.photo = ImageTk.PhotoImage(render_orb(self.phase, self.activity))
            self.canvas.itemconfigure(self.image_item, image=self.photo)
        self.root.after(FRAME_MS, self._tick)

    def run(self) -> None:
        self.root.mainloop()


def run_status_overlay(state_path,owner_pid,show_standby=False):
    import json,os
    from pathlib import Path
    from datetime import datetime,timezone
    path=Path(state_path);report=path.with_name('overlay-status.json')
    if show_standby:ACTIVE_STATES.add('standby')
    events=queue.SimpleQueue();overlay=JarvisOverlay(events,lambda detail:None)
    overlay.state='hidden'
    last_report=0
    def poll():
        nonlocal last_report
        try:
            value=read_json(path)
            age=(datetime.now(timezone.utc)-datetime.fromisoformat(value['timestamp'])).total_seconds()
            if value['pid']!=owner_pid or value['status'] in {'stopped','failed'} or age>5:
                overlay.root.destroy();return
            mode=value.get('visual_state','standby')
            if mode!=overlay.state:events.put((mode,''))
            if time.monotonic()-last_report>.5:
                data={'status':'running','pid':os.getpid(),'owner_pid':owner_pid,'visual_state':mode,'rendered_state':overlay.state,'activity':round(overlay.activity,3),'speaking_frames':overlay.speaking_frames,'peak_activity':round(overlay.peak_activity,3),'visible':bool(overlay.root.winfo_viewable()),'position':[overlay.root.winfo_x(),overlay.root.winfo_y()],'size':[SIZE,SIZE],'timestamp':datetime.now(timezone.utc).isoformat()}
                write_json(report,data);last_report=time.monotonic()
            overlay.root.after(25,poll)
        except (OSError,ValueError,KeyError):overlay.root.after(100,poll)
    overlay.root.after(0,poll)
    try:overlay.run()
    finally:
        try:write_json(report,{'status':'stopped','pid':os.getpid(),'owner_pid':owner_pid})
        except OSError:pass

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--state',required=True);parser.add_argument('--owner-pid',required=True,type=int);parser.add_argument('--hide-standby',action='store_true')
    args=parser.parse_args();run_status_overlay(args.state,args.owner_pid,not args.hide_standby)


