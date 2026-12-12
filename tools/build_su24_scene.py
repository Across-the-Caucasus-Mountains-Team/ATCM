"""Build the single-use map vignette. Run with Python and NumPy."""

import math
import struct
from pathlib import Path

import numpy as np

from build_grozny_airlift import property_bytes as prop


OUT = Path(__file__).resolve().parents[1] / "gfx/models/units/atcm_su24_scene"
STEM = "atcm_su24_scene"
FPS, SECONDS, FLASH = 24, 9, 3.5
PASS_SPEED = 109.5
PASS_HALF_TIME = .70
AIRFRAME_SCALE = 1.302
BONES = ("root", "plane", "sedan", "wreck")
WHITE, AIR, GREY, GLASS, FRAME, METAL, BLACK, STAR, PAINT, CHROME, LAMP, RED, ASH, SOOT, RUBBER, SKY = range(16)
FUSELAGE, BELLY, EXHAUST, RADOME, WINDSCREEN, BACKLIGHT, SIDEGLASS, TAILLIGHT = range(16, 24)
PALETTE = [
    (215, 213, 203), (154, 166, 173), (116, 131, 141), (40, 64, 77),
    (74, 84, 87), (94, 90, 83), (39, 38, 35), (151, 47, 42),
    (89, 113, 124), (167, 174, 178), (214, 203, 165), (144, 49, 43),
    (71, 65, 57), (39, 38, 36), (43, 43, 42), (73, 100, 114),
    (149, 161, 168), (187, 190, 186), (88, 83, 80), (193, 191, 176),
    (51, 72, 81), (51, 66, 70), (47, 66, 74), (140, 42, 33),
]
ATLAS_COLS, ATLAS_ROWS = 4, 8
BIN_HEADER = b"@@b@" + prop("pdxasset", "i", [1, 0])
IDENTITY = np.eye(4)[:, :3]


def node(depth, name):
    return b"[" * depth + name.encode("ascii") + b"\0"


class Mesh:
    def __init__(self):
        self.positions, self.normals, self.uv, self.bones = [], [], [], []

    def face(self, bone, material, points, outside, texcoords=None):
        points = np.asarray(points, dtype=float)
        for i in range(1, len(points) - 1):
            indices = [0, i, i + 1]
            tri = points[indices]
            normal = np.cross(tri[1] - tri[0], tri[2] - tri[0])
            length = np.linalg.norm(normal)
            if length < 1e-8:
                continue
            normal /= length
            if np.dot(normal, outside) < 0:
                indices[1], indices[2] = indices[2], indices[1]
                tri = tri[[0, 2, 1]]
                normal = -normal
            if texcoords is None:
                axes = ((2, 1), (0, 2), (0, 1))[np.argmax(abs(normal))]
                uv = .5 + .30 * np.arctan(.75 * tri[:, axes])
            else:
                uv = .025 + .95 * np.asarray(texcoords)[indices]
            uv = (uv + (material % ATLAS_COLS, material // ATLAS_COLS)) / (ATLAS_COLS, ATLAS_ROWS)
            self.positions.extend(tri)
            self.normals.extend([normal] * 3)
            self.uv.extend(uv)
            self.bones.extend([BONES.index(bone)] * 3)

    def rings(self, bone, mat, rings, smooth=False):
        rings = np.asarray(rings,dtype=float)
        centers = rings.mean(axis=1)
        if smooth:
            lengthwise=np.gradient(rings,axis=0)
            around=np.roll(rings,-1,axis=1)-rings
            at_corner=np.cross(lengthwise,around)
            # Use unit face normals so a narrow bevel isn't swallowed by its neighbour.
            at_corner/=np.maximum(np.linalg.norm(at_corner,axis=2,keepdims=True),1.e-9)
            radial=rings-centers[:,None,:]
            at_corner*=np.where(np.sum(at_corner*radial,axis=2,keepdims=True)<0,-1.,1.)
            normals=at_corner+np.roll(at_corner,1,axis=1)
            normals/=np.maximum(np.linalg.norm(normals,axis=2,keepdims=True),1.e-9)
        for i,(a,b,ca,cb) in enumerate(zip(rings, rings[1:], centers, centers[1:])):
            for j in range(len(a)):
                k = (j + 1) % len(a)
                face = [a[j], a[k], b[k], b[j]]
                start=len(self.positions)
                self.face(bone, mat, face, np.mean(face, axis=0) - (ca + cb) / 2)
                if smooth:
                    vertex_normals=[normals[i,j],normals[i,k],normals[i+1,k],normals[i+1,j]]
                    lookup=dict(zip(map(tuple,face),vertex_normals))
                    self.normals[start:]=[lookup[tuple(p)] for p in self.positions[start:]]
        for end, neighbor in ((0, 1), (-1, -2)):
            self.face(bone, mat, rings[end], centers[end] - centers[neighbor])

    def loft(self, bone, mat, stations, side=0, segments=14):
        # Stations run along the aircraft's length, with independent widths and heights.
        angles = np.arange(segments) * math.tau / segments
        rings = [[(x, y + h * math.sin(a), side + w * math.cos(a)) for a in angles]
                 for x,y,w,h in stations]
        first = len(self.positions)
        self.rings(bone, mat, rings)
        if segments < 10:
            return
        # Smooth the curved skin while leaving both end caps flat.
        around = np.asarray(rings)
        along = np.gradient(around, axis=0)
        across = np.roll(around,-1,axis=1) - np.roll(around,1,axis=1)
        normals = np.cross(along,across)
        normals /= np.linalg.norm(normals,axis=2,keepdims=True)
        lookup = {tuple(p): n for p,n in zip(around.reshape(-1,3),normals.reshape(-1,3))}
        for i in range(first, len(self.positions)):
            if abs(self.normals[i][0]) < .999:
                self.normals[i] = lookup[tuple(self.positions[i])]

    def panel(self, bone, mat, outline, thickness):
        points = np.asarray(outline)
        delta = np.asarray(thickness) / 2
        self.rings(bone, mat, [points - delta, points + delta])

    def rail(self, bone, material, start, end, radius, sides=6):
        start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
        direction = end - start
        direction /= np.linalg.norm(direction)
        side = np.cross(direction, np.eye(3)[np.argmin(abs(direction))])
        side /= np.linalg.norm(side)
        up = np.cross(direction, side)
        angles = np.arange(sides) * math.tau / sides
        rim = radius * (np.cos(angles)[:, None] * side + np.sin(angles)[:, None] * up)
        self.rings(bone, material, (rim + start, rim + end))

    def save(self):
        vertices = np.column_stack((self.positions, self.normals, self.uv, self.bones)).astype("<f4")
        unique, triangles = np.unique(vertices, axis=0, return_inverse=True)
        p, n, uv, joint = unique[:, :3], unique[:, 3:6], unique[:, 6:8], unique[:, 8]
        # A brushed panel or a window must reflect along its own UV axes.
        corners = triangles.reshape(-1, 3)
        p1, p2 = p[corners[:, 1]] - p[corners[:, 0]], p[corners[:, 2]] - p[corners[:, 0]]
        uv1, uv2 = uv[corners[:, 1]] - uv[corners[:, 0]], uv[corners[:, 2]] - uv[corners[:, 0]]
        det = uv1[:, 0] * uv2[:, 1] - uv1[:, 1] * uv2[:, 0]
        inv = np.divide(1., det, out=np.zeros_like(det), where=abs(det)>1e-12)[:, None]
        tu = (p1 * uv2[:, 1:2] - p2 * uv1[:, 1:2]) * inv
        tv = (p2 * uv1[:, :1] - p1 * uv2[:, :1]) * inv
        tangent, bitangent = np.zeros_like(n), np.zeros_like(n)
        for column in corners.T:
            np.add.at(tangent, column, tu)
            np.add.at(bitangent, column, tv)
        tangent -= n * np.sum(n * tangent, axis=1, keepdims=True)
        flat = np.linalg.norm(tangent, axis=1) < 1e-6
        tangent[flat] = np.cross(n[flat], np.eye(3)[np.argmin(abs(n[flat]), axis=1)])
        tangent /= np.linalg.norm(tangent, axis=1)[:, None]
        sense = np.where(np.sum(np.cross(n, tangent) * bitangent, axis=1)<0, -1., 1.)
        p[joint == BONES.index("plane")] *= AIRFRAME_SCALE
        data = bytearray(BIN_HEADER + node(1, "object") + node(2, "ATCM_Su24SceneShape") + node(3, "mesh"))
        for key, values in (("p", p), ("n", n), ("ta", np.c_[tangent, sense]), ("u0", uv)):
            data += prop(key, "f", values)
        data += prop("tri", "i", triangles) + node(4, "aabb")
        # Include the full clip in the object bounds when the jet leaves its bind pose.
        aircraft = p[joint == BONES.index("plane")]
        radius = np.linalg.norm(aircraft, axis=1).max()
        flight = np.array([pose("plane", t / FPS)[0] for t in range(FPS * SECONDS + 1)])
        data += prop("min", "f", np.minimum(p.min(axis=0), flight.min(axis=0)-radius))
        data += prop("max", "f", np.maximum(p.max(axis=0), flight.max(axis=0)+radius))
        data += node(4, "material") + prop("shader", "s", "PdxMeshAdvanced")
        for key,suffix in (("diff","diffuse"),("n","normal"),("spec","specular")):
            data += prop(key, "s", STEM + "_" + suffix + ".dds")
        data += node(4, "skin") + prop("bones", "i", [1])
        data += prop("ix", "i", np.c_[joint, -np.ones((len(n), 3), dtype=int)])
        data += prop("w", "f", np.tile([1,0,0,0], (len(n), 1)))
        data += node(3, "skeleton")
        for index, name in enumerate(BONES):
            data += node(4, name) + prop("ix", "i", [index])
            if index:
                data += prop("pa", "i", [0])
            data += prop("tx", "f", IDENTITY)
        data += node(1, "locator") + node(2, "car_fx")
        matrix = np.eye(4)
        matrix[3, :3] = [0, .8, 0]
        data += prop("p","f",matrix[3,:3]) + prop("q","f",[0,0,0,1])
        data += prop("tx","f",matrix) + prop("pa","s","root")
        (OUT / (STEM + ".mesh")).write_bytes(data)


def airplane(m):
    b = "plane"
    # Broad, flat-sided engine bay transitions to a much narrower oval nose.
    stations = [(-4.68,.04,.83,.33,.60),(-4.14,.08,.91,.40,.65),
                (-3.22,.11,.99,.47,.63),(-1.65,.13,.98,.53,.65),
                (-.28,.13,.95,.56,.69),(.78,.12,.87,.55,.75),
                (1.36,.10,.70,.54,.88),(2.04,.08,.61,.50,.92),
                (2.70,.052,.53,.44,.97),(3.13,.027,.475,.394,1.)]
    angles = np.arange(32)*math.tau/32
    c, s = np.cos(angles), np.sin(angles)
    rings = np.array([np.column_stack((np.full_like(c,x), y+h*np.sign(s)*abs(s)**e,
                                      w*np.sign(c)*abs(c)**e)) for x,y,w,h,e in stations])
    normals = np.cross(np.gradient(rings,axis=0), np.roll(rings,-1,axis=1)-np.roll(rings,1,axis=1))
    normals /= np.linalg.norm(normals,axis=2,keepdims=True)
    for i in range(len(rings)-1):
        begin, end = [(stations[k][0]+4.68)/7.81 for k in (i,i+1)]
        for j in range(len(c)):
            k = (j+1)%len(c)
            points = [rings[i,j], rings[i,k], rings[i+1,k], rings[i+1,j]]
            face_normals = [normals[i,j], normals[i,k], normals[i+1,k], normals[i+1,j]]
            uv = [(begin,j/32),(begin,(j+1)/32),(end,(j+1)/32),(end,j/32)]
            mat = BELLY if (s[j]+s[k])*.5 < -.25 else FUSELAGE
            start = len(m.positions)
            m.face(b,mat,points,np.mean(face_normals,axis=0),uv)
            lookup = dict(zip(map(tuple,points),face_normals))
            m.normals[start:] = [lookup[tuple(p)] for p in m.positions[start:]]
    for i, out in ((0,(-1,0,0)),(-1,(1,0,0))):
        m.face(b,FUSELAGE,rings[i],out)

    def skin_width(x,y):
        i=np.searchsorted(rings[:,0,0],x)-1
        mix=(x-rings[i,0,0])/(rings[i+1,0,0]-rings[i,0,0])
        # Slice the actual triangles, including the quad diagonal used in face().
        outer=np.arange(-8,9)%32
        a,d=rings[i,outer],rings[i+1,outer]
        ends=(1-mix)*a+mix*d
        diag=(1-mix)*a[:-1]+mix*d[1:]
        section=np.concatenate([ends,diag])
        section=section[np.argsort(section[:,1])]
        return np.interp(y,section[:,1],section[:,2])
    m.loft(b,RADOME,[(3.125,.027,.475,.394),(3.36,.018,.455,.374),
                      (3.75,-.006,.391,.324),(4.20,-.047,.298,.25),
                      (4.68,-.102,.165,.144),(5.11,-.16,.024,.024)], segments=28)
    m.loft(b,METAL,[(5.10,-.16,.025,.025),(5.35,-.18,.014,.014),(5.64,-.201,.005,.005)])
    for sign in (-1,1):
        m.face(b,FRAME,[(2.54,.532,0),(2.58,.489,.29*sign),(3.119,.387,.18*sign),
                        (3.119,.424,0)],(0,1,0))
    # Each windscreen pane has a curved sill and its own painted framing.
    canopy = [(.69,.49,.43,.11),(.96,.50,.57,.32),(1.48,.49,.61,.465),
              (1.81,.47,.585,.453),(2.11,.445,.55,.365),(2.56,.405,.451,.19),
              (2.74,.395,.36,.065)]
    cross = np.linspace(0,math.pi,15)
    domes = np.array([[(x,y+h*math.sin(a)**.74,w*math.cos(a)) for a in cross] for x,y,w,h in canopy])
    canopy_normals=np.cross(np.gradient(domes,axis=0),np.gradient(domes,axis=1))
    canopy_normals/=np.linalg.norm(canopy_normals,axis=2,keepdims=True)
    for i,(left,right) in enumerate(zip(domes,domes[1:])):
        for j in range(len(cross)-1):
            outline = [left[j],left[j+1],right[j+1],right[j]]
            normals=[canopy_normals[i,j],canopy_normals[i,j+1],canopy_normals[i+1,j+1],canopy_normals[i+1,j]]
            first=len(m.positions)
            m.face(b,GLASS if i<3 else SKY,outline,np.mean(normals,axis=0))
            lookup=dict(zip(map(tuple,outline),normals))
            m.normals[first:]=[lookup[tuple(p)] for p in m.positions[first:]]
        for j in (0,-1):
            m.rail(b,AIR,left[j],right[j],.023)
        m.rail(b,AIR,left[7]+[0,.011,0],right[7]+[0,.011,0],.017)
    for ring in domes[[1,3,6]]:
        for p,q in zip(ring,ring[1:]):
            m.rail(b,AIR,p,q,.020)
    m.loft(b, GREY, [(-3.65,.46,.22,.07),(-2.87,.56,.31,.15),
                      (-1.57,.66,.28,.13),(.77,.71,.22,.075),(1.03,.72,.15,.035)])
    for sign in (-1, 1):
        def wing(stations, mat, flaps=False):
            # Each span station has a rounded leading edge and tapers to a thin trailing edge.
            sections = []
            for span,leading,trailing,y,h in stations:
                chord = leading - trailing
                profile = [(leading,y), (leading-.07*chord,y+.72*h),
                           (leading-.31*chord,y+h), (trailing,y+.08*h),
                           (trailing,y-.15*h), (leading-.28*chord,y-.44*h),
                           (leading-.07*chord,y-.48*h)]
                sections.append([(x,dy,sign*span) for x,dy in profile])
            m.rings(b,mat,sections)
            if flaps:
                # Hinge lines lie flush on the tapering upper skin at every span station.
                for fraction in (.12,.78):
                    panels=[]
                    for span,leading,trailing,y,h in stations:
                        chord=leading-trailing
                        ends=[]
                        for k in (fraction-.0045,fraction+.0045):
                            x=trailing+chord*k
                            top=np.interp(k,[0,.69,.93,1],[.08,1,.72,0])
                            ends.append((x,y+top*h+.0025,sign*span))
                        panels.append(ends)
                    for start,end in zip(panels,panels[1:]):
                        m.face(b,GREY,[start[0],start[1],end[1],end[0]],(0,1,0))
        wing([(.59,1.30,-2.62,.21,.23),(1.42,.84,-2.01,.22,.16),
              (1.90,-.20,-1.92,.23,.095)], AIR)
        wing([(1.57,.17,-1.93,.235,.12),(2.59,-.84,-2.52,.23,.095),
              (4.27,-2.54,-3.04,.18,.045)], AIR, flaps=True)
        wing([(.51,-2.99,-4.65,.10,.09),(2.02,-4.15,-4.87,.09,.045),
              (2.22,-4.44,-4.82,.08,.019)], GREY)
        # Bevelled side inlets with a dark opening and splitter lip.
        def intake(x,inner,outer,bot,top):
            return [(x,bot+.04,sign*inner),(x,top-.10,sign*inner),
                    (x,top,sign*(inner+.09)),(x,top-.025,sign*(outer-.05)),
                    (x,top-.095,sign*outer),(x,bot+.065,sign*(outer-.03)),
                    (x,bot,sign*(outer-.12)),(x,bot,sign*(inner+.07))]
        housing=[np.array(intake(x,inner,outer,bot,top)) for x,inner,outer,bot,top in
                 [(-2.62,.62,.97,-.23,.33),(-1.30,.65,1.11,-.30,.50),(.96,.62,1.075,-.26,.465)]]
        lip=housing[-1].copy()
        lip[:,0]+=.058+.24*(lip[:,1]+.26)
        mid=lip.mean(axis=0)
        mouth=mid+.89*(lip-mid)
        throat=mid+.78*(lip-mid)-[.29,0,0]
        surfaces=[*housing,lip,mouth,throat]
        for i,(section,next_section) in enumerate(zip(surfaces,surfaces[1:])):
            for j in range(len(section)):
                k=(j+1)%len(section)
                edge=[section[j],section[k],next_section[k],next_section[j]]
                rad=(section[j]+section[k])*.5-section.mean(axis=0)
                outside=rad if i<3 else ((1,0,0) if i==3 else -rad)
                m.face(b,(GREY,GREY,AIR,FRAME,METAL)[i],edge,outside)
        m.face(b,BLACK,throat,(1,0,0))
        for i in range(4):
            x=-.76-.12*i
            z=(1.11-(x+1.30)*.035/2.26)*sign
            m.face(b,FRAME,[(x,.382,z),(x-.033,.382,z),(x-.071,.22,z),(x-.044,.22,z)],(0,0,sign))
        # A small painted side number conforms to the curved forward fuselage.
        digits = [[(.0,.93),(.18,1),(.81,1),(1,.80),(.90,.64),(.05,.07),(.97,.07)],
                  [(.77,0),(.77,1),(.05,.34),(1,.34)]]
        for index,path in enumerate(digits):
            for (u,v),(uu,vv) in zip(path,path[1:]):
                points=[]
                du,dv=(uu-u)*.16,(vv-v)*.245
                width=.016/math.hypot(du,dv)
                for a,d,edge in ((u,v,-1),(uu,vv,-1),(uu,vv,1),(u,v,1)):
                    x=1.91+(-.17+index*.21+a*.16-edge*dv*width)*sign
                    y=.005+d*.245+edge*du*width
                    points.append((x,y,(skin_width(x,y)+.014)*sign))
                m.face(b,WHITE,points,(0,0,sign))
        z=sign*.47
        # Open exhausts: overlapping petals, an inner lip and a recessed dark throat.
        angles = np.arange(18)*math.tau/18
        exhaust = [np.column_stack((np.full(18,x),.045+h*np.sin(angles),z+w*np.cos(angles)))
                   for x,w,h in ((-4.24,.45,.39),(-4.55,.44,.378),(-4.93,.36,.326),
                                 (-4.92,.309,.28),(-4.61,.266,.24))]
        for k,(a,d) in enumerate(zip(exhaust,exhaust[1:])):
            for j in range(18):
                n=(j+1)%18
                mid=angles[j]+math.pi/18
                out=(-1,0,0) if k==2 else (0, math.sin(mid), math.cos(mid))
                if k==3: out=np.negative(out)
                mat=(METAL if j%3==0 else EXHAUST) if k<2 else (METAL if k==2 else SOOT)
                m.face(b,mat,[a[j],a[n],d[n],d[j]],out)
        m.face(b,BLACK,exhaust[-1],(-1,0,0))
        m.panel(b,GREY,[(-4.30,-.18,sign*.59),(-4.49,-.52,sign*.72),
                        (-4.17,-.53,sign*.72),(-3.52,-.25,sign*.59)],(0,0,.043))
        wing_star = (-2.24,.302,3.37*sign)
        marking(m,b,wing_star,(.19,0,0),(0,0,.19),(0,1,0))
    fin=[(-4.43,.32,0),(-4.67,1.95,0),(-4.54,2.12,0),(-4.00,2.11,0),
         (-3.40,1.53,0),(-2.59,.80,0),(-1.75,.54,0)]
    m.panel(b,GREY,fin,(0,0,.13))
    for sign in (-1,1):
        z=.069*sign
        m.rail(b,GREY,(-4.18,.55,z),(-4.45,1.98,z),.018)
        m.face(b,RADOME,[(-4.62,1.94,z),(-4.53,2.085,z),(-4.015,2.08,z),(-3.90,1.95,z)],(0,0,sign))
        marking(m,b,(-3.94,1.49,z),(.235,0,0),(0,.235,0),(0,0,sign))


def marking(m,bone,center,u,v,normal):
    center,u,v,normal=map(np.asarray,(center,u,v,normal))
    for material,size,offset in ((WHITE,1.15,.002),(STAR,1,.005)):
        origin=center+offset*normal
        points=[]
        for i in range(10):
            angle=i*math.pi/5+math.pi/2
            radius=size*(1 if i%2==0 else .42)
            points.append(origin+radius*(u*math.cos(angle)+v*math.sin(angle)))
        for i in range(10):
            m.face(bone,material,[origin,points[i],points[(i+1)%10]],normal)


def sedan(m, burnt):
    b = "wreck" if burnt else "sedan"
    paint,trim = (ASH,SOOT) if burnt else (PAINT,CHROME)

    def shell(stations, material):
        rings=[]
        for x,bottom,top,width in stations:
            edge=min(.07,(top-bottom)*.24)
            rings.append([(x,bottom,-width*.88),(x,bottom+edge,-width),
                          (x,top-edge,-width),(x,top,-width*.91),
                          (x,top,width*.91),(x,top-edge,width),
                          (x,bottom+edge,width),(x,bottom,width*.88)])
        m.rings(b,material,rings,smooth=True)

    # Stamped fenders follow the actual wheel openings, including the return lip.
    body = np.array([(-2.10,.41,.81,.76),(-1.94,.37,.878,.84),(-1.45,.35,.938,.885),
                     (-.93,.325,.962,.895),(.84,.325,.938,.895),(1.38,.35,.904,.883),
                     (1.89,.38,.837,.846),(2.09,.405,.787,.77)])
    centers = (-1.38,1.36)
    arch_angles=np.linspace(math.pi,0,17)
    xs=sorted(set(body[:,0]) | {cx+.397*math.cos(a) for cx in centers for a in arch_angles})
    shells=[]
    for x in xs:
        floor,belt,w=[np.interp(x,body[:,0],col) for col in body[:,1:].T]
        for cx in centers:
            dx=x-cx
            if abs(dx)<.397:
                floor=max(floor,.350+math.sqrt(max(0,.397**2-dx**2)))
        shells.append((x,floor,belt,w))
    shell(shells,paint)
    for side in (-1,1):
        for cx in centers:
            rims=[]
            for a in arch_angles:
                cs,sn=math.cos(a),math.sin(a)
                w=np.interp(cx+.397*cs,body[:,0],body[:,3])
                rims.append([(cx+r*cs,.350+r*sn,side*(w+dw))
                             for r,dw in ((.423,-.012),(.402,.002),(.387,-.006),(.387,-.090))])
            for p,q in zip(rims,rims[1:]):
                for k,mat in enumerate((paint,paint,SOOT)):
                    m.face(b,mat,[p[k],q[k],q[k+1],p[k+1]],(0,.4,side))
    shell([(-1.78,.32,.49,.59),(-1.56,.265,.53,.62),(1.59,.265,.51,.62),
           (1.84,.34,.47,.59)],SOOT)
    # Asymmetric crushed roof and broken panes distinguish the second model.
    roof=1.42 if not burnt else 1.21
    def top(x,z):
        dent=(.14*(x+.72)+.11*(z+.61)) if burnt else 0
        return roof-dent
    for side in (-1,1):
        a=(-1.19,.93,.776*side); d=(.98,.91,.774*side)
        rb=(-.70,top(-.70,.62*side),.62*side)
        rf=(.40,top(.40,.62*side),.62*side)
        up=(-.12,top(-.12,.62*side),.62*side)
        low=(-.16,.935,.78*side)
        window_uv=[(0,1),(0,0),(1,0),(1,1)]
        if not burnt or side==1:
            m.face(b,GLASS if burnt else SIDEGLASS,[a,rb,up,low],(0,.35,side),window_uv)
        if not burnt:
            m.face(b,SIDEGLASS,[low,up,rf,d],(0,.35,side),window_uv)
        for p,q,material,r in [(a,rb,paint,.051),(rb,rf,trim,.027),
                                (rf,d,paint,.040),(a,d,trim,.026),(low,up,FRAME,.042)]:
            m.rail(b,material,p,q,r)
        # Recessed door shut lines and handles just off the side of the panel.
        z=.896*side
        for edge in [[(-.98,.91),(-.94,.72),(-.86,.46),(-.77,.401)],
                     [(-.16,.915),(-.173,.67),(-.18,.402)],
                     [(.90,.899),(.949,.72),(.91,.42),(.82,.40)]]:
            for (x,y),(xx,yy) in zip(edge,edge[1:]):
                m.rail(b,FRAME,(x,y,z),(xx,yy,z),.010)
        for x in (-.81,.06):
            m.rail(b,FRAME,(x-.016,.827,z),(x+.157,.827,z),.027)
            m.rail(b,trim,(x,.84,z+.02*side),(x+.145,.84,z+.02*side),.016)
        for p,q in zip(shells,shells[1:]):
            m.rail(b,FRAME,(p[0],p[2]-.110,p[3]*side),(q[0],q[2]-.110,q[3]*side),.014)
        m.rail(b,trim,(-.90,.408,z),(.88,.408,z),.018)
        if not burnt:
            m.rail(b,FRAME,(.65,.96,.79*side),(.63,1.00,.895*side),.032)
            m.loft(b,paint,[(.52,1.01,.061,.061),(.62,1.03,.095,.073),(.69,1.03,.071,.058)],.935*side,10)
            m.loft(b,SKY,[(.514,1.01,.052,.049),(.519,1.01,.054,.051)],.935*side,12)
        for x in (-1.38,1.36):
            # Rounded tyre shoulders, concentric hub and individual ventilation slots.
            radius=.344
            cy=.344
            if burnt and x>0: radius=cy=.31
            angles=np.arange(24)*math.tau/24
            def circles(stations, material):
                rings=[[(x+r*math.cos(t),cy+r*math.sin(t),s*side) for t in angles] for s,r in stations]
                m.rings(b,material,rings,smooth=True)
            circles([(.666,radius*.80),(.698,radius*.97),(.748,radius),
                     (.854,radius),(.890,radius*.94),(.902,radius*.73)],RUBBER)
            circles([(.899,.249),(.906,.241),(.906,.222)],RUBBER)
            circles([(.908,.211),(.921,.201),(.914,.175)],trim)
            circles([(.915,.123),(.934,.106),(.946,.070)],trim)
            if not burnt:
                for t in np.arange(8)*math.tau/8:
                    hx,hy=x+.148*math.cos(t),cy+.148*math.sin(t)
                    hole=[(hx+.022*math.cos(u),hy+.022*math.sin(u),.923*side) for u in angles[::4]]
                    m.face(b,BLACK,hole,(0,0,side))
    roof_sections=[]
    for x in (-.72,-.63,-.10,.31,.40):
        crown=.029 if -.7<x<.39 else .009
        roof_sections.append([(x,top(x,z)+crown*(1-(abs(z)/.63)**3),z) for z in np.linspace(-.63,.63,9)])
    for a,d in zip(roof_sections,roof_sections[1:]):
        for j in range(len(a)-1):
            m.face(b,paint,[a[j],a[j+1],d[j+1],d[j]],(0,1,0))
    for side in (-1,1):
        m.rail(b,trim,(-.72,top(-.72,.63*side),.63*side),(.40,top(.40,.63*side),.63*side),.017)
    for base,ridge,facing in ((.98,.40,1),(-1.19,-.70,-1)):
        lo_y=.928 if facing==1 else .955
        panes=[(base,lo_y,-.756),(ridge,top(ridge,-.618),-.618),
               (ridge,top(ridge,.618),.618),(base,lo_y,.756)]
        if burnt:
            m.face(b,SOOT,[panes[0],panes[1],(ridge,top(ridge,-.20),-.20)],(facing,1,0))
            m.rail(b,FRAME,panes[0],panes[3],.019)
        else:
            # Slightly bowed laminated glass; map each window in full across its aperture.
            rows=[]
            for v in np.linspace(0,1,4):
                row=[]
                for u in np.linspace(0,1,9):
                    w=(.618*(1-v)+.756*v)
                    z=(2*u-1)*w
                    bow=(1-(2*u-1)**2)*.036*math.sin(math.pi*v)
                    row.append((ridge*(1-v)+base*v+bow*facing,top(ridge,z)*(1-v)+lo_y*v+bow*.35,z))
                rows.append(row)
            for j in range(3):
                for i in range(8):
                    indices=[(j,i),(j+1,i),(j+1,i+1),(j,i+1)]
                    m.face(b,WINDSCREEN if facing==1 else BACKLIGHT,[rows[v][u] for v,u in indices],
                           (facing,1,0),[(u/8,v/3) for v,u in indices])
            for start,end in zip(panes,panes[1:]+panes[:1]):
                m.rail(b,RUBBER,start,end,.019)
            if facing==1:
                for z in (-.35,.31):
                    m.rail(b,BLACK,(base+.015,lo_y+.015,z-.12),(base-.135,lo_y+.125,z+.11),.014)
                    m.rail(b,FRAME,(base-.11,lo_y+.13,z-.13),(base-.15,lo_y+.14,z+.28),.012)
    if burnt:
        for z in (-.37,.37):
            m.loft(b,SOOT,[(-.33,.95,.19,.052),(-.24,1.01,.22,.11),(-.13,.97,.20,.09)],z,12)
        m.loft(b,SOOT,[(.57,.96,.58,.055),(.68,.977,.61,.077),(.79,.95,.57,.047)],segments=14)
        shell([(.98,.84,.94,.63),(1.55,.79,.86,.61),(1.96,.74,.78,.61)],SOOT)
        m.panel(b,ASH,[(.96,.93,-.69),(1.92,1.30,-.60),(1.67,1.14,.55),(.96,.91,.69)],(0,.057,0))
        m.loft(b,METAL,[(1.36,.88,.22,.07),(1.48,.91,.27,.12),(1.62,.88,.23,.09)],-.19,8)
    else:
        shell([(.97,.924,.958,.748),(1.39,.904,.929,.746),(1.88,.838,.862,.716),
               (2.03,.791,.820,.688)],paint)
        for side in (-1,1):
            m.rail(b,FRAME,(1.02,.956,.74*side),(1.43,.929,.738*side),.009)
            m.rail(b,FRAME,(1.43,.929,.738*side),(2.02,.822,.69*side),.009)
            for z in np.linspace(.075,.51,12):
                m.face(b,FRAME,[(1.031,.957,(z-.006)*side),(1.097,.952,(z-.008)*side),
                                (1.097,.952,(z+.008)*side),(1.031,.957,(z+.006)*side)],(0,1,0))
    for x,front in ((2.098,True),(-2.107,False)):
        lighting=LAMP if front else TAILLIGHT
        for sign in (-1,1):
            nx=1 if front else -1
            backing=[(x,.548,sgn*sign) for sgn in (.425,.743)]+[(x,.727,sgn*sign) for sgn in (.743,.425)]
            m.panel(b,FRAME,backing,(.036,0,0))
            lens=[(x+.021*nx,.563,sgn*sign) for sgn in (.438,.732)]+[(x+.021*nx,.712,sgn*sign) for sgn in (.732,.438)]
            m.face(b,SOOT if burnt else lighting,lens,(nx,0,0),[(0,1),(1,1),(1,0),(0,0)])
        dx=.015 if front else -.015
        m.panel(b,BLACK,[(x,.50,-.40),(x,.713,-.40),(x,.713,.40),(x,.50,.40)],(.024,0,0))
        if front:
            for y in (.545,.599,.652,.698):
                m.rail(b,trim,(x+dx,y,-.395),(x+dx,y,.395),.011)
        if not burnt:
            plate_y=.425 if front else .59
            plate_x=x+dx*(5.2 if front else 1.8)
            m.panel(b,WHITE,[(plate_x,plate_y+y,z) for y,z in ((-.045,-.205),(.045,-.205),(.045,.205),(-.045,.205))],(.014,0,0))
            for i in range(6):
                z=(i-2.5)*.045
                m.rail(b,FRAME,(plate_x+dx,plate_y-.022,z),(plate_x+dx,plate_y+.024,z+.009),.007)
        m.panel(b,trim,[(x,.37,-.75),(x,.48,-.75),(x,.48,.75),(x,.37,.75)],(.13,0,0))
        m.rail(b,RUBBER,(x+dx*4,.42,-.75),(x+dx*4,.42,.75),.032)


def textures():
    size=1024
    yy,xx=np.mgrid[:size,:size]
    tw,th=size//ATLAS_COLS,size//ATLAS_ROWS
    cell=xx//tw + ATLAS_COLS*(yy//th)
    cell=np.minimum(cell,len(PALETTE)-1)
    u=(xx%tw+.5)/tw
    v=(yy%th+.5)/th
    palette=np.asarray(PALETTE)[cell].astype(float)
    grain=np.random.default_rng(24).normal(0,1.,cell.shape)
    metal_skin=np.isin(cell,[AIR,GREY,FUSELAGE,BELLY])
    glazing=np.isin(cell,[GLASS,SKY])
    char=np.isin(cell,[SOOT,ASH])
    # Unequal panel lengths, access hatches and grime immediately aft of the seams.
    seam_u=np.min([abs(u-k) for k in (.108,.273,.322,.538,.671,.846,.937)],axis=0)
    seam_v=np.min([abs(v-k) for k in (.145,.355,.592,.789)],axis=0)
    seam=np.maximum(np.exp(-(seam_u/.0036)**2),np.exp(-(seam_v/.006)**2))
    fastener=(np.cos(2*np.pi*39*u)>.76)*np.exp(-((seam_v-.013)/.006)**2)
    hatch=np.maximum(abs((u-.419)/.070),abs((v-.453)/.071))
    access=np.exp(-((hatch-1)/.047)**2)
    mottling=4.2*np.sin(10*u+4*v)*np.sin(13*v-1.6*u)+1.9*np.cos(31*u+11*v)
    streak=np.exp(-(seam_u/.022)**2)*(.55+.45*np.cos(67*v))
    shade=grain*(1.3+2*char)+mottling*(.65+2*char)
    shade-=metal_skin*(13*seam+9*fastener+17*access+6*streak)
    shade+=glazing*(21*u+15*np.cos(12*u+4*v)+30*np.exp(-((u+.31*v-.69)/.075)**2)-13)
    shade+=(cell==FUSELAGE)*(-16*(1-u)**3+4*np.sin(7*u))
    shade+=(cell==CHROME)*(12*np.cos(14*v)+8)
    shade+=(cell==PAINT)*(12*np.sin(v*3.1)-5*v+3*np.cos(u*8))
    shade+=(cell==EXHAUST)*(6*np.cos(2*np.pi*u*13)+12*(v-.5)+3*grain)
    shade+=(cell==RADOME)*(7*(1-u)-4*v+2*np.sin(4*np.pi*v))
    shade+=(cell==RUBBER)*(2*grain+3*np.sin(25*u+71*v))
    palette+=shade[:,:,None]
    def ellipse(x,y,rx,ry):
        return np.clip((1-((u-x)/rx)**2-((v-y)/ry)**2)*10,0,1)
    def upholstery(x,y,w,h):
        rounded=(abs((u-x)/w)**4+abs((v-y)/h)**4)**.25
        return np.clip((1-rounded)*5,0,1)
    # An opaque map unit can still show seats behind glass. Treat reflected sky and
    # the dark dashboard as separate layers so the glass does not read as blue paint.
    horizon=.32+.10*np.sin(5.3*u)-.12*u
    sky=np.clip((horizon+.24-v)/.38,0,1)
    glint=np.exp(-((v+.31*u-.31)/.085)**2)+.32*np.exp(-((v+.31*u-.45)/.035)**2)
    for mat in (WINDSCREEN,BACKLIGHT,SIDEGLASS):
        pan=cell==mat
        inside=np.zeros_like(u)+7*np.cos(7*u-2.8*v)
        if mat==SIDEGLASS:
            inside-=13*upholstery(.25,.55,.09,.065)+9*upholstery(.21,.76,.14,.15)
            inside+=6*np.sin(5*v)
        else:
            for x in (.27,.73):
                inside-=14*upholstery(x,.59,.077,.056)+10*upholstery(x,.74,.12,.12)
            if mat==WINDSCREEN:
                inside-=17*ellipse(.50,.21,.057,.020)
                inside-=13*np.clip((v-.69)/.085,0,1)
            else:
                inside-=8*(abs(np.sin(9*math.pi*v))<.115)*(v>.22)*(v<.87)
        edge=np.minimum.reduce([u,1-u,v,1-v])
        reflected=(36*sky+18*glint+inside-19*np.exp(-edge/.055)+grain*.7)
        rgb=np.array([40,53,58])+reflected[:,:,None]+sky[:,:,None]*[2,7,13]
        palette[pan]=rgb[pan]
    # Moulded lenses with a reflector bowl, flutes and an amber indicator section.
    for mat in (LAMP,TAILLIGHT):
        pan=cell==mat
        bowl=np.exp(-((u-.46)/.34)**2-((v-.50)/.32)**2)
        flutes=6*np.cos(2*np.pi*17*u)+3*np.cos(2*np.pi*8*v)
        field=(46*bowl+flutes-18*v)[:,:,None]
        lamp=np.array([161,161,146] if mat==LAMP else [140,41,33])+field
        lamp=np.where((u>.78)[:,:,None],[178,111,42]+field,lamp)
        palette[pan]=lamp[pan]
    color=np.clip(palette,0,255).astype('u1')
    gloss=np.choose(cell,[99,100,92,203,62,150,33,78,166,200,163,148,19,15,37,202,
                          100,95,88,72,218,191,202,163])
    shine=np.choose(cell,[66,64,58,139,38,96,23,46,87,137,123,98,14,13,36,142,
                          65,57,81,39,148,134,144,99])
    shine=np.clip(shine + grain*.8 - 13*seam*metal_skin - char*np.abs(mottling),0,255)
    metal=np.choose(cell,[3,7,6,0,12,131,0,3,4,177,0,0,0,0,0,0,7,5,120,0,0,0,0,0])
    bump=metal_skin*(-1.3*seam-.6*fastener-.95*access)+.12*char*grain
    dy,dx=np.gradient(bump)
    # PdxMeshAdvanced unpacks normal X from green, -Y from alpha, emissive from blue.
    normal=np.stack([np.zeros_like(dx),128-13*dx,np.zeros_like(dx),128+13*dy],axis=-1).clip(0,255)
    for suffix,data in (("diffuse",np.dstack((color,np.full_like(cell,255)))),
                        ("normal",normal),("specular",np.stack((np.zeros_like(shine),shine,metal,gloss),axis=-1))):
        levels=[]
        level=data.astype('u1')
        while True:
            levels.append(level[:,:,[2,1,0,3]].tobytes())
            if level.shape[0]==1:
                break
            half=level.shape[0]//2
            level=level.reshape(half,2,half,2,4).mean(axis=(1,3)).round().astype('u1')
        header=[124,0x2100f,size,size,size*4,0,len(levels),*([0]*11),
                32,65,0,32,0xff0000,0xff00,0xff,0xff000000,0x401008,0,0,0,0]
        (OUT/(STEM+"_"+suffix+".dds")).write_bytes(b"DDS "+struct.pack("<31I",*header)+b"".join(levels))


def smooth(a,b,t):
    u=max(0,min(1,(t-a)/(b-a)))
    return u*u*(3-2*u)


def pose(b,t):
    identity=(0,0,0,1)
    hidden=((0,-4,0),identity,.0001)
    if b=="root":
        return (0,0,0),identity,1
    if t<0 or t>=SECONDS-.18:
        return hidden
    if b=="plane":
        bank=.095*math.sin((t-FLASH)*.89+.10)
        elapsed=max(-PASS_HALF_TIME,min(t-FLASH,PASS_HALF_TIME))
        position=(elapsed*PASS_SPEED,8.4+.22*math.cos(t*.8),-.75)
        visibility=max(.0001,smooth(0,.06,PASS_HALF_TIME-abs(elapsed)))
        return position,(math.sin(bank/2),0,0,math.cos(bank/2)),visibility
    if b=="sedan":
        return ((0,0,0),identity,1) if t<FLASH else hidden
    if b=="wreck":
        return ((0,0,0),identity,max(.0001,1-smooth(8.15,8.75,t))) if t>=FLASH else hidden
    raise ValueError(f"Unknown joint {b}")



def animation(label, times):
    data=bytearray(BIN_HEADER+node(1,"info"))
    data+=prop("fps","f",[FPS])+prop("sa","i",[len(times)])+prop("j","i",[len(BONES)])
    samples={key:[] for key in "tqs"}
    for bone in BONES:
        frames=[pose(bone,t) for t in times]
        tracks=[np.asarray(track).reshape(len(times),-1) for track in zip(*frames)]
        changing=[not np.allclose(a,a[0],rtol=0,atol=1e-10) for a in tracks]
        if label == "hidden" and bone == "root":
            changing[0] = True
        data+=node(2,bone)+prop("sa","s","".join(k for k,yes in zip("tqs",changing) if yes))
        for k,track,yes in zip("tqs",tracks,changing):
            data+=prop(k,"f",track[0])
            if yes:
                samples[k].append(track)
    data+=node(1,"samples")
    for k,tracks in samples.items():
        if tracks:
            data+=prop(k,"f",np.concatenate(tracks,axis=1))
    (OUT/(STEM+"_"+label+".anim")).write_bytes(data)


if __name__=="__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    mesh=Mesh()
    airplane(mesh)
    sedan(mesh,False)
    sedan(mesh,True)
    mesh.save()
    textures()
    animation("pass",np.arange(FPS*SECONDS+1)/FPS)
    animation("hidden",[-1,-1])
