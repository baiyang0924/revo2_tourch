"""Keyframe table with lightweight six-axis hand thumbnails for visible rows."""
from math import ceil, cos, radians, sin
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk


def pose_thumbnail(pose):
    """Palm view, with independent thumb swing and flex and four curling fingers."""
    scale = 3
    width, height = 43, 36
    image = Image.new('RGBA', (width * scale, height * scale))
    draw = ImageDraw.Draw(image)

    def coords(points):
        return [(round(x * scale), round(y * scale)) for x, y in points]

    def finger(points, shell):
        points = coords(points)
        for color, thickness in [('#36475b', 4.2), (shell, 2.8)]:
            radius = thickness * scale / 2
            draw.line(points, fill=color, width=round(2 * radius), joint='curve')
            for x, y in points:
                draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
        for x, y in points[1:-1]:
            radius = .75 * scale
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill='#516376')

    draw.rounded_rectangle(coords([(18, 28), (32, 35)]), radius=2 * scale, fill='#46566b')
    draw.polygon(coords([(15, 18), (34, 18), (36, 22), (34, 29), (30, 32),
                         (21, 32), (15, 28), (13, 23)]), fill='#718397', outline='#405168')
    # Project the curl toward the viewer and down onto the palm. Slight
    # spread keeps the four independently controlled digits identifiable.
    for value, (x, length, spread) in zip(pose[2:], [(17, 15, -.12), (23, 17, -.04),
                                                       (29, 15, .05), (34, 11, .16)]):
        y = 20
        points = [(x, y)]
        for part, angle in zip((.45, .33, .22), (62, 113, 151)):
            bend = radians(angle * value / 100)
            x += length * part * (spread * cos(bend) + .21 * sin(bend))
            y += length * part * (-cos(bend) + .55 * sin(bend))
            points.append((x, y))
        finger(points, '#d3dde5')
    swing = radians(-68 + 105 * pose[0] / 100)
    x, y = 16, 26
    points = [(x, y)]
    for length, angle in zip((5.1, 4.6, 3.5), (18, 68, 115)):
        bend = radians(angle * pose[1] / 100)
        x += length * (sin(swing) * cos(bend) + .25 * sin(bend))
        y += length * (-cos(swing) * cos(bend) + .55 * sin(bend))
        points.append((x, y))
    finger(points, '#81b3c2')
    return image.resize((width, height), Image.Resampling.LANCZOS)


class KeyframeTable(ttk.Treeview):
    def __init__(self, parent, height):
        columns = ('time', 'aux', 'flex', 'index', 'middle', 'ring', 'pinky')
        style = ttk.Style(parent)
        style.configure('Keyframe.Treeview', rowheight=39)
        # Flat rows have no children: reserve the whole first cell for the image.
        style.layout('Keyframe.Treeview.Item', [('Treeitem.image', {'sticky': ''})])
        super().__init__(parent, columns=columns, show='tree headings', selectmode='browse',
                         style='Keyframe.Treeview', height=height)
        self.heading('#0', text='手形')
        self.column('#0', width=49, minwidth=46, stretch=False, anchor='center')
        titles = ('过渡 / 秒', '拇指横向', '拇指弯曲', '食指', '中指', '无名指', '小指')
        for column, title in zip(columns, titles):
            self.heading(column, text=title)
            self.column(column, width=60, minwidth=43, stretch=True, anchor='center')
        self._frames = ()
        self._visible_keys = {}
        self._photos = {}
        self._refresh_id = None
        self._scrollbar = ttk.Scrollbar(parent, orient='vertical', command=self.yview)
        self.configure(yscrollcommand=self._on_scroll)
        self._scrollbar.pack(side='right', fill='y')
        self.pack(side='left', fill='both', expand=True)
        self.bind('<Map>', self._request_images, add='+')
        self.bind('<Configure>', self._request_images, add='+')

    def _on_scroll(self, first, last):
        self._scrollbar.set(first, last)
        self._request_images()

    def _request_images(self, event=None):
        if self._refresh_id is None:
            self._refresh_id = self.after_idle(self._refresh_images)

    def _refresh_images(self):
        self._refresh_id = None
        if not self.winfo_ismapped():
            return
        count = len(self._frames)
        first, last = self.yview()
        start = max(0, int(first * count) - 1)
        stop = min(count, ceil(last * count) + 1, start + self.winfo_height() // 39 + 5)
        keys = {row: tuple(round(x) for x in self._frames[row].pose) for row in range(start, stop)}
        for row in self._visible_keys.keys() - keys.keys():
            if row < count:
                self.item(str(row), image='')
        photos = {}
        for row, key in keys.items():
            if key not in photos:
                photos[key] = self._photos.get(key) or ImageTk.PhotoImage(pose_thumbnail(key), master=self)
            if self._visible_keys.get(row) != key:
                self.item(str(row), image=photos[key])
        # Treeview only stores Tcl image names. Keep the PhotoImages alive
        # until their rows leave the viewport, sharing identical poses.
        self._visible_keys, self._photos = keys, photos

    def set_frames(self, frames, selection=None):
        previous, self._frames = self._frames, tuple(frames)
        if len(previous) > len(frames):
            self.delete(*(str(i) for i in range(len(frames), len(previous))))
            self._visible_keys = {i: key for i, key in self._visible_keys.items() if i < len(frames)}
        for row, frame in enumerate(frames):
            if row < len(previous) and frame == previous[row]:
                continue
            values = [f'{frame.duration:.2f}', *(f'{x:.0f}' for x in frame.pose)]
            if row < len(previous):
                self.item(str(row), values=values)
            else:
                self.insert('', 'end', iid=str(row), values=values)
        if selection is not None and 0 <= selection < len(frames):
            self.selection_set(str(selection))
            self.see(str(selection))
        else:
            self.selection_remove(self.selection())
        self._request_images()

    def destroy(self):
        if self._refresh_id is not None:
            self.after_cancel(self._refresh_id)
        super().destroy()
