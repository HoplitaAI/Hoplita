import base64
import json

from PyQt6.QtCore import QBuffer, QEventLoop, QIODevice, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from hoplita_i18n import t

INK, EDGE = QColor("#ff7a1a"), QColor(7, 12, 13, 210)
MOST = 9
VIEWS = 3
WIDE = 1440

_UNDER = r"""(function(x,y,w,h){
 var one=function(s,n){s=(s||'').replace(/\s+/g,' ').trim();return s.length>n?s.slice(0,n)+'…':s};
 var seen=[],P=6,i,j;
 for(i=0;i<=P;i++)for(j=0;j<=P;j++){
  var l=document.elementsFromPoint(x+w*i/P,y+h*j/P);
  for(var k=0;k<l.length;k++)if(seen.indexOf(l[k])<0)seen.push(l[k]);}
 var root=function(e){return e===document.body||e===document.documentElement};
 var inside=seen.filter(function(e){if(root(e))return false;var r=e.getBoundingClientRect();
  return r.width>0&&r.left>=x-12&&r.top>=y-12&&r.right<=x+w+12&&r.bottom<=y+h+12});
 inside=inside.filter(function(e){return !inside.some(function(o){return o!==e&&o.contains(e)})});
 if(!inside.length){var c=document.elementFromPoint(x+w/2,y+h/2);if(c&&!root(c))inside=[c];}
 var say=function(e){
  var n=e.tagName.toLowerCase(),s=n;
  if(e.id)s+='#'+e.id;
  if(typeof e.className==='string'&&e.className.trim())s+='.'+e.className.trim().split(/\s+/).slice(0,2).join('.');
  var w=one(e.getAttribute('aria-label')||e.getAttribute('alt')||e.placeholder||e.innerText||e.textContent,70);
  if(n==='img'){var a=[].slice.call(document.images);s+=' '+(a.indexOf(e)+1)+'/'+a.length;}
  return w&&n!=='script'&&n!=='style'?s+' "'+w+'"':s;};
 return JSON.stringify(inside.slice(0,4).map(function(e){
  var up=[],p=e.parentElement;
  while(p&&!root(p)&&up.length<2){
   var all=[].slice.call(p.querySelectorAll('h1,h2,h3,h4,h5,h6,figcaption,legend,caption')).filter(function(q){return !e.contains(q)});
   var before=all.filter(function(q){return q.compareDocumentPosition(e)&4});
   var h=before.pop()||(up.length?null:all[0]);
   if(h){var g=one(h.innerText,50);if(g&&up.indexOf(g)<0)up.push(g);}
   p=p.parentElement;}
  return {what:say(e),in:up};}));})"""

_SCROLL = r"""(function(x,y,dx,dy){var e=document.elementFromPoint(x,y);
 while(e&&e!==document.body&&e!==document.documentElement){var s=getComputedStyle(e);
  if(dy&&/(auto|scroll)/.test(s.overflowY)&&e.scrollHeight>e.clientHeight+1&&
     (dy>0?e.scrollTop+e.clientHeight<e.scrollHeight-1:e.scrollTop>0)){e.scrollBy(0,dy);return true;}
  e=e.parentElement;}
 var a=scrollX+','+scrollY;scrollBy({left:dx,top:dy,behavior:'instant'});return a!==scrollX+','+scrollY;})"""

_BIGGEST = r"""(function(){var b=null;[].forEach.call(document.getElementsByTagName('canvas'),function(c){
 if(!b||c.width*c.height>b.width*b.height)b=c});if(!b)return '';var r=b.getBoundingClientRect();
 return JSON.stringify([r.left,r.top,r.width,r.height]);})()"""


class Marks(QWidget):
    changed = pyqtSignal(int)

    def __init__(self, board):
        super().__init__(board)
        self.board = board
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip("")
        self.key = None
        self._views = []
        self._line = None
        self.hide()

    def begin(self):
        self.key = self.board.shown()
        self._views, self._line = [], None
        self.follow()
        self.show()
        self.raise_()
        self.changed.emit(0)

    def end(self):
        had = self.isVisible() or bool(self._views)
        self.key, self._views, self._line = None, [], None
        self.hide()
        if had:
            self.changed.emit(0)

    def follow(self):
        self.setGeometry(self.board.view.geometry())

    def count(self):
        return sum(len(v["marks"]) for v in self._views)

    def undo(self):
        if not self.count():
            return
        self._views[-1]["marks"].pop()
        if not self._views[-1]["marks"]:
            self._views.pop()
            if self._views:
                self._views[-1]["left"] = True
        self.update()
        self.changed.emit(self.count())

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.RightButton:
            self.undo()
        elif ev.button() == Qt.MouseButton.LeftButton and self.count() < MOST:
            self._line = [ev.position()]

    def mouseMoveEvent(self, ev):
        if self._line is not None:
            self._line.append(ev.position())
            self.update()

    def mouseReleaseEvent(self, ev):
        line, self._line = self._line, None
        if line is None or ev.button() != Qt.MouseButton.LeftButton:
            return
        box = self._box(line)
        if max(box.width(), box.height()) < 8:
            c = line[0]
            ring = QPainterPath()
            ring.addEllipse(c, 16, 16)
            line = [p for poly in ring.toSubpathPolygons() for p in poly]
            box = QRectF(c.x() - 1, c.y() - 1, 2, 2)
        view = self._views[-1] if self._views and not self._views[-1].get("left") else None
        if view is None:
            if len(self._views) >= VIEWS:
                self.update()
                return
            view = {"marks": []}
            self._views.append(view)
        view["image"] = self._picture()
        view["marks"].append({"n": self.count() + 1, "line": line, "under": self._under(box)})
        self.update()
        self.changed.emit(self.count())

    def wheelEvent(self, ev):
        p, z = ev.position(), self.board.view.zoomFactor() or 1
        d = ev.pixelDelta() if not ev.pixelDelta().isNull() else ev.angleDelta()

        def moved(yes):
            if yes and self._views:
                self._views[-1]["left"] = True
                self.update()
        if self._line is None:
            self.board.view.page().runJavaScript(
                f"{_SCROLL}({p.x() / z},{p.y() / z},{-d.x()},{-d.y()})", moved)
        ev.accept()

    @staticmethod
    def _box(line):
        xs, ys = [p.x() for p in line], [p.y() for p in line]
        return QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))

    @staticmethod
    def _draw(p, marks, k=1.0):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for m in marks:
            path = QPainterPath(m["line"][0] * k)
            for q in m["line"][1:]:
                path.lineTo(q * k)
            for colour, width in ((EDGE, 6), (INK, 3)):
                p.setPen(QPen(colour, width * max(1, k), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            if not m.get("n"):
                continue
            r, top = 11 * max(1, k), min(m["line"], key=lambda q: q.y()) * k
            c = QPointF(max(r + 1, top.x()), max(r + 1, top.y()))
            p.setPen(QPen(EDGE, 2 * max(1, k)))
            p.setBrush(INK)
            p.drawEllipse(c, r, r)
            f = QFont()
            f.setPixelSize(int(14 * max(1, k)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#0b1012"))
            p.drawText(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, str(m["n"]))

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        if self._views and not self._views[-1].get("left"):
            self._draw(p, self._views[-1]["marks"])
        if self._line:
            self._draw(p, [{"line": self._line}])
        p.end()

    def _ask(self, js, wait=1200):
        r = self.board.eval_js(js, wait_ms=wait, key=self.key)
        return r.get("value") if isinstance(r, dict) else None

    def _under(self, box):
        z = self.board.view.zoomFactor() or 1
        try:
            return json.loads(self._ask(f"{_UNDER}({box.x() / z},{box.y() / z},{box.width() / z},{box.height() / z})") or "[]")
        except (TypeError, ValueError):
            return []

    def _picture(self):
        loop = QEventLoop()
        QTimer.singleShot(30, loop.quit)
        loop.exec()
        pix = self.board.view.grab()
        try:
            where = json.loads(self._ask(_BIGGEST) or "null")
            raw = self.board.canvas_png(self.key) if where else b""
            if raw:
                z = self.board.view.zoomFactor() or 1
                p = QPainter(pix)
                p.drawImage(QRectF(*[v * z for v in where]), QImage.fromData(raw, "PNG"))
                p.end()
        except (TypeError, ValueError):
            pass
        return pix

    def message(self):
        pics, lines = [], []
        for i, v in enumerate(self._views, 1):
            pix = v["image"]
            k = pix.devicePixelRatio()
            img = pix.toImage()
            img.setDevicePixelRatio(1)
            p = QPainter(img)
            self._draw(p, v["marks"], k)
            p.end()
            if img.width() > WIDE:
                img = img.scaledToWidth(WIDE, Qt.TransformationMode.SmoothTransformation)
            buf = QBuffer()
            buf.open(QIODevice.OpenModeFlag.WriteOnly)
            img.save(buf, "PNG")
            raw = bytes(buf.data())
            pics.append((f"canvas_{i}.png", base64.b64encode(raw).decode(), "image/png", len(raw)))
            for m in v["marks"]:
                what = "; ".join(u["what"] + (" ← " + " ← ".join(f'"{x}"' for x in u["in"]) if u["in"] else "")
                                 for u in m["under"]) or t("canvas.mark_nothing")
                lines.append(f"{m['n']}. {what}")
        return pics, (t("canvas.mark_said") + "\n" + "\n".join(lines)) if lines else ""
