"""The four-hole calibration board: one geometry, print-ready A4 pages at true scale, as-built positions from JSON."""
import json,re
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from tools import calibration_board as cb

MM=72/25.4


def test_nominal_geometry_is_the_agreed_board():
    g=cb.BoardGeometry()
    assert (g.width,g.height,g.hole_radius,g.marker_size)==(1.0,.8,.1,.15)
    np.testing.assert_allclose(g.holes,[[-.2,-.15],[.2,-.15],[.2,.15],[-.2,.15]])  # TL TR BR BL; x right, y down
    np.testing.assert_allclose(g.markers,[[-.415,-.315],[.415,-.315],[.415,.315],[-.415,.315]])
    corners=g.marker_corners(1)
    np.testing.assert_allclose(corners,[[.34,-.39,0],[.49,-.39,0],[.49,-.24,0],[.34,-.24,0]])
    np.testing.assert_allclose(g.hole_points()[2],[.2,.15,0])


def test_as_built_json_overrides_only_what_was_measured_and_refuses_slips(tmp_path):
    path=tmp_path/'board.json'
    path.write_text(json.dumps({'hole_radius_mm':101.5,'holes_mm':[[-201,-150],[199,-151],[200,152],[-200,150]]}))
    g=cb.load_geometry(path)
    assert g.hole_radius==pytest.approx(.1015) and g.holes[1]==pytest.approx((.199,-.151)) and g.markers==cb.BoardGeometry().markers
    assert cb.load_geometry(None)==cb.BoardGeometry()
    for bad in ({'hole_radius':.1},                                        # unknown key
                {'hole_radius_mm':10.},                                    # centimetres typed as millimetres
                {'holes_mm':[[-200,-150],[200,-150],[200,150]]},           # three holes
                {'holes_mm':[[200,-150],[-200,-150],[200,150],[-200,150]]},  # wrong order
                {'marker_size_mm':float('nan')}):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):cb.load_geometry(path)


def pages(pdf):
    """(media box in mm, content stream) per page of the uncompressed PDF."""
    boxes=[tuple(float(v)/MM for v in m.split()) for m in re.findall(rb'/MediaBox \[([^\]]+)\]',pdf)]
    streams=[s.decode('latin-1') for s in re.findall(rb'stream\n(.*?)\nendstream',pdf,re.S)]
    return list(zip(boxes[-len(streams):],streams))


def test_pdf_is_a4_at_true_scale_with_a_check_bar_and_detectable_markers(tmp_path):
    out=tmp_path/'board.pdf';cb.write_pdf(out,cb.BoardGeometry());pdf=out.read_bytes()
    assert pdf.startswith(b'%PDF-1.') and pdf.rstrip().endswith(b'%%EOF')
    # Every xref offset points at its object.
    start=int(pdf.rsplit(b'startxref',1)[1].split()[0]);assert pdf[start:start+4]==b'xref'
    offsets=[int(m) for m in re.findall(rb'(\d{10}) 00000 n',pdf[start:])]
    for number,offset in enumerate(offsets,1):assert pdf[offset:].startswith(f'{number} 0 obj'.encode())
    sheets=pages(pdf);assert len(sheets)==6  # four markers, one hole template, one layout drawing
    found=[]
    for box,stream in sheets:
        np.testing.assert_allclose(box,[0,0,210,297],atol=.01)
        assert stream.startswith(f'{MM:.6f} 0 0 {MM:.6f} 0 0 cm')  # everything below is in millimetres
        bar=re.search(r'%checkbar\n([\d.]+) ([\d.]+) m ([\d.]+) ([\d.]+) l S',stream)
        x0,y0,x1,y1=map(float,bar.groups());assert x1-x0==pytest.approx(100) and y0==y1
        cells=[tuple(map(float,m)) for m in re.findall(r'^([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re f$',stream,re.M)]
        if not cells:continue
        scale=4;image=np.full((297*scale,210*scale),255,np.uint8)
        for x,y,w,h in cells:image[int(round((297-y-h)*scale)):int(round((297-y)*scale)),int(round(x*scale)):int(round((x+w)*scale))]=0
        corners,ids,_=cv2.aruco.ArucoDetector(cb.aruco_dictionary()).detectMarkers(image)
        assert len(corners)==1;c=corners[0][0]/scale;found.append(int(np.ravel(ids)[0]))
        np.testing.assert_allclose(np.linalg.norm(c-np.roll(c,1,axis=0),axis=1),150,atol=1)
        assert c[0][0]<c[1][0] and c[0][1]<c[3][1]  # printed upright
    assert found==[0,1,2,3]
    template=sheets[4][1];circle=re.search(r'%hole ([\d.]+) ([\d.]+) ([\d.]+)\n',template)
    cx,cy,r=map(float,circle.groups());assert r==pytest.approx(100) and cx-r>=4.9 and cx+r<=205.1 and cy+r<297


def test_command_writes_the_pages(tmp_path):
    assert cb.main(['--output',str(tmp_path/'b.pdf')])==0 and (tmp_path/'b.pdf').stat().st_size>2000


def test_the_carton_preset_is_a_smaller_board_and_as_built_values_are_read_against_it(tmp_path):
    carton=cb.load_geometry(None,'carton')
    assert carton==cb.PRESETS['carton'] and cb.load_geometry(None,'standard')==cb.BoardGeometry()
    assert carton.width<1. and carton.height<.8 and carton.marker_size<.15
    path=tmp_path/'board.json';x,y=carton.holes[0]
    path.write_text(json.dumps({'holes_mm':[[1000*a+2,1000*b] for a,b in carton.holes],'width_mm':1000*carton.width+10}))
    built=cb.load_geometry(path,'carton')
    assert built.holes[0]==pytest.approx((x+.002,y)) and built.markers==carton.markers and built.marker_size==carton.marker_size
    with pytest.raises(ValueError):cb.load_geometry(path)  # the preset forgotten: these are not the big board's holes
    with pytest.raises(ValueError,match='unknown board preset'):cb.load_geometry(None,'shoebox')


@pytest.mark.parametrize('name',sorted(cb.PRESETS))
def test_every_preset_fits_on_its_board_and_on_a4(name):
    g=cb.PRESETS[name];half=g.marker_size/2+cb.MARKER_QUIET  # the paper square that is glued on
    assert 2*half<=.2 and g.hole_radius<=.1  # both print on one A4 sheet
    for mx,my in g.markers:
        assert abs(mx)+half<=g.width/2 and abs(my)+half<=g.height/2
        for hx,hy in g.holes:
            assert np.hypot(max(abs(mx-hx)-half,0),max(abs(my-hy)-half,0))>=g.hole_radius+.015
    for hx,hy in g.holes:assert g.width/2-abs(hx)-g.hole_radius>=.05 and g.height/2-abs(hy)-g.hole_radius>=.05
    assert abs(g.holes[0][0]-g.holes[1][0])-2*g.hole_radius>=.04 and abs(g.holes[0][1]-g.holes[3][1])-2*g.hole_radius>=.04


def test_the_carton_pages_print_its_own_sizes(tmp_path):
    carton=cb.PRESETS['carton'];out=tmp_path/'carton.pdf'
    assert cb.main(['--preset','carton','--output',str(out)])==0
    sheets=pages(out.read_bytes());assert len(sheets)==6
    for index,(_,stream) in enumerate(sheets[:4]):
        cells=[tuple(map(float,m)) for m in re.findall(r'^([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re f$',stream,re.M)]
        width=max(x+w for x,y,w,h in cells)-min(x for x,y,w,h in cells)
        assert width==pytest.approx(1000*carton.marker_size,abs=.01)
        cut=1000*(carton.marker_size+2*cb.MARKER_QUIET);square=re.search(r'([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) re S',stream)
        assert float(square.group(3))==pytest.approx(cut) and float(square.group(1))>=5 and f'dashed square' in stream
        x,y=(1000*v for v in carton.markers[index]);assert f'x {x:+.0f} mm, y {y:+.0f} mm' in stream
    radius=float(re.search(r'%hole [\d.]+ [\d.]+ ([\d.]+)\n',sheets[4][1]).group(1));assert radius==pytest.approx(1000*carton.hole_radius)
    distance,across,down=cb.marker_to_hole_mm(carton)
    assert f'{distance:.0f} mm \\({across:.0f} across, {down:.0f} down\\)' in sheets[5][1]  # parentheses are escaped in a PDF
    assert f'Board {1000*carton.width:.0f} x {1000*carton.height:.0f} mm' in sheets[5][1]


def test_the_big_boards_marker_to_hole_spacing_is_the_documented_one():
    np.testing.assert_allclose(cb.marker_to_hole_mm(cb.BoardGeometry()),[271.0,215,165],atol=.02)


def test_plane_axes_are_the_old_ones_to_the_last_bit_without_the_huge_matrix():
    import numpy as np
    from tools.extract_calibration_targets import row_axes
    rng=np.random.default_rng(3)
    for n in (1,2,3,4,50,900):
        x=rng.normal(size=(n,3))*[.5,.4,.01];x-=x.mean(0);np.testing.assert_array_equal(row_axes(x),np.linalg.svd(x)[2])
