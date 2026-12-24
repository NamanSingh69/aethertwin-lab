"""The four-hole calibration board (after FAST-Calib): its geometry, and print-ready A4 pages at true scale.

    .venv\\Scripts\\python.exe tools/calibration_board.py --output calibration_board_A4.pdf

A flat matte 1000 x 800 mm foam board with four circular holes (radius 100 mm, centres 400 mm apart across and
300 mm down) and four 150 mm ArUco markers (DICT_4X4_50, ids 0-3, centres at +/-415, +/-315 mm). Board frame: origin
at the board centre, x right, y down, z into the board (away from the rig), as seen from the printed face; holes and
markers are listed top-left, top-right, bottom-right, bottom-left. This module is the only place the numbers live.

The PDF has one page per marker (cut on the dashed 170 mm square), one hole-cutting template (use it four times) and
a dimensioned layout drawing. Print at "Actual size" / 100 % and check the 100 mm bar on every page with a ruler.
After building the board, tape-measure it and write what differs to a JSON file for --board-measured (millimetres,
every key optional; centres are from the board centre, x right, y down). With no foam board, `--preset carton` is a
smaller layout for cardboard (PRESETS); give the same flag to tools/calibrate_rig.py, and the JSON is read against it:

    {"holes_mm": [[-200,-150],[200,-150],[200,150],[-200,150]], "hole_radius_mm": 100,
     "markers_mm": [[-415,-315],[415,-315],[415,315],[-415,315]], "marker_size_mm": 150,
     "width_mm": 1000, "height_mm": 800}
"""
from __future__ import annotations
import argparse,json,math,sys
from dataclasses import dataclass,replace
from pathlib import Path
import numpy as np

MARKER_IDS=(0,1,2,3);CORNER_NAMES=('TL','TR','BR','BL');SIGNS=((-1,-1),(1,-1),(1,1),(-1,1))
MAX_AS_BUILT_DEVIATION_M=.02  # further off than this is a units slip or a different board
PAGE=(210.,297.);MARKER_QUIET=.01;POINTS_PER_MM=72/25.4  # white paper left round each marker, metres


def _layout(dx,dy):return tuple((sx*dx,sy*dy) for sx,sy in SIGNS)


@dataclass(frozen=True)
class BoardGeometry:
    """Metres, board frame (see the module docstring)."""
    width:float=1.0
    height:float=.8
    hole_radius:float=.1
    holes:tuple=_layout(.2,.15)
    markers:tuple=_layout(.415,.315)
    marker_size:float=.15

    def hole_points(self):return np.c_[np.array(self.holes,float),np.zeros(4)]

    def marker_corners(self,index):
        """The four corners of marker `index` in the board frame, in OpenCV's order (TL, TR, BR, BL of the upright print)."""
        return np.array([[self.markers[index][0]+sx*self.marker_size/2,self.markers[index][1]+sy*self.marker_size/2,0.] for sx,sy in SIGNS])


# Boards the PDF and the solver both know (--preset). 'standard' is the foam board; 'carton' is for ordinary cardboard when
# there is no foam board (simulated only, reports/calibration_board/README.md).
PRESETS={'standard':BoardGeometry(),
         'carton':BoardGeometry(width=.8,height=.64,hole_radius=.08,holes=_layout(.16,.12),markers=_layout(.325,.245),marker_size=.12)}


# Where to stand each preset (printed after a refused session); the near limit is where the top markers leave the picture.
STAND={'standard':'Board on a chair seat: at least 1.7-2.2 m away','carton':'Carton board on a low box: 1.2-2.2 m away (from 1.4 m when turned)'}


def marker_to_hole_mm(geometry):
    """(distance, across, down) from a marker centre to the centre of the hole nearest it: the spacing a ruler can check."""
    across,down=(1000*abs(m-h) for m,h in zip(geometry.markers[0],geometry.holes[0]))
    return math.hypot(across,down),across,down


def aruco_dictionary():
    import cv2
    return cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)


def load_geometry(path=None,preset='standard'):
    """The preset's nominal board, with the as-built values of a JSON file (millimetres) where it gives them."""
    if preset not in PRESETS:raise ValueError(f'unknown board preset {preset!r}; use {sorted(PRESETS)}')
    nominal=PRESETS[preset]
    if path is None:return nominal
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    scalars={'width_mm':'width','height_mm':'height','hole_radius_mm':'hole_radius','marker_size_mm':'marker_size'}
    centres={'holes_mm':'holes','markers_mm':'markers'}
    unknown=set(data)-set(scalars)-set(centres)
    if unknown:raise ValueError(f'{path}: unknown keys {sorted(unknown)}; use {sorted({**scalars,**centres})}')
    values={}
    for key,value in data.items():
        name=scalars.get(key) or centres[key];array=np.asarray(value,float)/1000;expected=np.asarray(getattr(nominal,name),float)
        if array.shape!=expected.shape or not np.isfinite(array).all():raise ValueError(f'{path}: {key} must be {"one number" if not expected.shape else "four [x,y] pairs"}')
        if np.max(np.abs(array-expected))>MAX_AS_BUILT_DEVIATION_M:
            raise ValueError(f'{path}: {key} differs from the nominal {preset!r} board by more than {MAX_AS_BUILT_DEVIATION_M*1000:.0f} mm '
                             '(millimetres from the board centre, x right, y down, order TL, TR, BR, BL)')
        values[name]=float(array) if not expected.shape else tuple((float(x),float(y)) for x,y in array)
    return replace(nominal,**values)


# --- PDF -----------------------------------------------------------------------------------------------------------

def _text(x,y,string,size=4.):
    escaped=string.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
    return f'BT /F1 {size:g} Tf {x:.3f} {y:.3f} Td ({escaped}) Tj ET'


def _line(x0,y0,x1,y1):return f'{x0:.3f} {y0:.3f} m {x1:.3f} {y1:.3f} l S'


def _circle(cx,cy,r):
    k=r*4/3*(math.sqrt(2)-1);ops=[f'{cx+r:.3f} {cy:.3f} m']
    for c1,c2,end in (((r,k),(k,r),(0,r)),((-k,r),(-r,k),(-r,0)),((-r,-k),(-k,-r),(0,-r)),((k,-r),(r,-k),(r,0))):
        ops.append(' '.join(f'{cx+x:.3f} {cy+y:.3f}' for x,y in (c1,c2,end))+' c')
    return '\n'.join(ops+['S'])


def _check_bar(y=22.):
    return '\n'.join(['%checkbar',_line(55,y,155,y),_line(55,y-3,55,y+3),_line(155,y-3,155,y+3),
                      _text(55,y-8,"100 mm check bar: measure it. If it is not 100 mm, print again at 'Actual size'.",3.2)])


def _marker_page(geometry,index):
    import cv2
    size=geometry.marker_size*1000;bits=cv2.aruco.generateImageMarker(aruco_dictionary(),MARKER_IDS[index],6)
    left=(PAGE[0]-size)/2;top=175+size/2;cell=size/6
    ops=['0 g']+[f'{left+i*cell:.3f} {top-(j+1)*cell:.3f} {cell:.3f} {cell:.3f} re f' for j in range(6) for i in range(6) if bits[j,i]<128]
    cut=size+2000*MARKER_QUIET;half=cut/2;cx,cy=PAGE[0]/2,top-size/2
    ops+=['0.2 w [2 2] 0 d',f'{cx-half:.3f} {cy-half:.3f} {cut:.3f} {cut:.3f} re S','[] 0 d']
    for a,b in ((-1,0),(1,0),(0,-1),(0,1)):ops.append(_line(cx+a*half,cy+b*half,cx+a*(half-4),cy+b*(half-4)))  # centre ticks
    x,y=(v*1000 for v in geometry.markers[index])
    ops+=[_text(left,cy+half+4,f'TOP   marker id {MARKER_IDS[index]}  ({CORNER_NAMES[index]} corner of the board)',5),
          _text(left,cy-half-8,f'Cut on the dashed square. Centre at x {x:+.0f} mm, y {y:+.0f} mm from the board centre (y is down).',3.2),_check_bar()]
    return '\n'.join(ops)


def _template_page(geometry):
    r=geometry.hole_radius*1000;cx,cy=PAGE[0]/2,165.
    return '\n'.join(['0.25 w',f'%hole {cx:.3f} {cy:.3f} {r:.3f}',_circle(cx,cy,r),_line(cx-12,cy,cx+12,cy),_line(cx,cy-12,cx,cy+12),
                      _text(20,cy+r+12,f'Hole template, radius {r:.0f} mm (diameter {2*r:.0f} mm). Use it four times.',5),
                      _text(20,cy-r-12,'Put the cross on the hole centre, trace the circle, cut with a fresh blade, edge clean and upright.',3.2),_check_bar()])


def _layout_page(geometry):
    s=.17;cx,cy=105.,170.;at=lambda x,y:(cx+x*1000*s,cy-y*1000*s)
    w,h=geometry.width*1000*s,geometry.height*1000*s;ops=['0.3 w',f'{cx-w/2:.3f} {cy-h/2:.3f} {w:.3f} {h:.3f} re S']
    for i,(x,y) in enumerate(geometry.holes):
        px,py=at(x,y);ops+=[_circle(px,py,geometry.hole_radius*1000*s),_line(px-3,py,px+3,py),_line(px,py-3,px,py+3),
                            _text(px-11,py-8,f'{x*1000:+.0f}, {y*1000:+.0f}',3)]
    for i,(x,y) in enumerate(geometry.markers):
        px,py=at(x,y);m=geometry.marker_size*1000*s
        ops+=[f'{px-m/2:.3f} {py-m/2:.3f} {m:.3f} {m:.3f} re S',_text(px-7,py+1,f'id {MARKER_IDS[i]}',3),_text(px-11,py-4,f'{x*1000:+.0f}, {y*1000:+.0f}',2.6)]
    distance,across,down=marker_to_hole_mm(geometry)
    ops+=[_text(20,240,f'Ruler check, marker centre to the nearest hole centre: {distance:.0f} mm ({across:.0f} across, {down:.0f} down), within 2 mm.',3.4),
          _text(20,258,'Layout, seen from the printed face. NOT to scale: measure on the board.',5),
          _text(20,250,f'Board {geometry.width*1000:.0f} x {geometry.height*1000:.0f} mm. Numbers are centres in mm from the board centre: x right, y down.',3.4),
          _text(20,245,f'Holes radius {geometry.hole_radius*1000:.0f} mm; markers {geometry.marker_size*1000:.0f} mm, upright.',3.4),_check_bar()]
    return '\n'.join(ops)


def write_pdf(path,geometry):
    """A minimal uncompressed PDF (no library): A4 portrait pages whose content is drawn in millimetres."""
    contents=[_marker_page(geometry,i) for i in range(4)]+[_template_page(geometry),_layout_page(geometry)]
    media=' '.join(f'{v*POINTS_PER_MM:.4f}' for v in (0,0,*PAGE))
    objects=['<< /Type /Catalog /Pages 2 0 R >>',
             f"<< /Type /Pages /Kids [{' '.join(f'{4+2*i} 0 R' for i in range(len(contents)))}] /Count {len(contents)} >>",
             '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    for i,body in enumerate(contents):
        stream=f'{POINTS_PER_MM:.6f} 0 0 {POINTS_PER_MM:.6f} 0 0 cm\n{body}'
        objects+=[f'<< /Type /Page /Parent 2 0 R /MediaBox [{media}] /Resources << /Font << /F1 3 0 R >> >> /Contents {5+2*i} 0 R >>',
                  f'<< /Length {len(stream.encode("latin-1"))} >>\nstream\n{stream}\nendstream']
    out=bytearray(b'%PDF-1.4\n');offsets=[]
    for number,body in enumerate(objects,1):offsets.append(len(out));out+=f'{number} 0 obj\n{body}\nendobj\n'.encode('latin-1')
    xref=len(out);out+=f'xref\n0 {len(objects)+1}\n0000000000 65535 f \n'.encode()+b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
    out+=f'trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(bytes(out))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0],formatter_class=argparse.RawDescriptionHelpFormatter,epilog=__doc__.split('\n',1)[1])
    p.add_argument('--output',type=Path,required=True,help='PDF to write');p.add_argument('--board-measured',type=Path,help='As-built JSON (millimetres)')
    p.add_argument('--preset',choices=sorted(PRESETS),default='standard',help='Which board: the foam board or a smaller one from cardboard')
    args=p.parse_args(argv);write_pdf(args.output,load_geometry(args.board_measured,args.preset))
    print(f'Wrote {args.output}: 6 A4 pages. Print at "Actual size" and check the 100 mm bar on each page.')
    return 0


if __name__=='__main__':sys.exit(main())
