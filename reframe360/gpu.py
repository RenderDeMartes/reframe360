"""OpenGL reprojection: two fisheye images -> flat view or 360 panorama."""
import moderngl
import numpy as np

VS = "#version 330\nin vec2 p; out vec2 uv; void main(){uv=p; gl_Position=vec4(p,0,1);}"
FS = """#version 330
in vec2 uv; out vec3 col;
uniform sampler2D A0, A1, C0, C1;      // luma (or rgb) and chroma per lens
uniform bool yuv, pano, flip;
uniform mat3 cam[9];                   // camera <- view (or world for pano) at 9 heights of the sensor
uniform vec2 scale; uniform float dist, px;
uniform float L0[12], L1[12];
vec2 place(vec3 d, float L[12]){
  d.xy = vec2(L[8]*d.x-L[9]*d.y, L[9]*d.x+L[8]*d.y);
  vec2 q = d.xy/(d.z+L[0]); float r=dot(q,q);
  float g = 1.0+r*(L[5]+r*(L[6]+r*L[7]));
  return (vec2(L[1],L[2])*q*g+vec2(L[3],L[4]))/px+0.5;
}
vec3 samp(vec3 v, float side, float L[12], sampler2D Y, sampler2D C){
  vec3 s = vec3(side,1.0,side); vec2 t = place(s*(cam[4]*v), L);
  for(int n=0;n<2;n++){                // the row a point lands on decides when it was exposed
    float r = clamp(t.y,0.0,1.0)*8.0; int i = min(int(r),7);
    t = place(s*normalize(mix(cam[i]*v, cam[i+1]*v, r-float(i))), L);
  }
  if(!yuv) return texture(Y,t).rgb;
  float y=texture(Y,t).r; vec2 c=texture(C,t).rg-128.0/255.0;
  return vec3(y+1.5748*c.y, y-0.1873*c.x-0.4681*c.y, y+1.8556*c.x);
}
void main(){
  vec2 u = vec2(uv.x, flip ? uv.y : -uv.y); vec3 v;
  if(pano){ float a=u.x*3.14159265, b=u.y*1.57079633; v=vec3(sin(a)*cos(b), sin(b), cos(a)*cos(b)); }
  else {
    vec3 q = normalize(vec3(u*scale,1.0)); float b=dist*q.z, h=b*b-dist*dist+1.0;
    if(h<0.0){ col=vec3(0); return; }
    v = q*(b+sqrt(h)); v.z-=dist;
  }
  float w = smoothstep(-0.035,0.035,(cam[4]*v).z);
  vec3 f=vec3(0), k=vec3(0);
  if(w>0.0) f=samp(v,1.0,L0,A0,C0);
  if(w<1.0) k=samp(v,-1.0,L1,A1,C1);
  col = mix(k,f,w);
}"""

class Gpu:
    def __init__(self, lens, size, w, h, yuv):
        self.ctx = moderngl.create_standalone_context()
        self.p = self.ctx.program(vertex_shader=VS, fragment_shader=FS)
        self.w, self.h, self.size, self.yuv = w, h, size, yuv
        buf = self.ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], "f4").tobytes())
        self.vao = self.ctx.vertex_array(self.p, [(buf, "2f", "p")])
        self.fbo = self.ctx.simple_framebuffer((w, h), 3)
        self.tex = []
        for i in (0, 1):
            y = self.ctx.texture((size, size), 1 if yuv else 3, alignment=1)
            c = self.ctx.texture((size // 2, size // 2), 2, alignment=1) if yuv else None
            for t in (y, c):
                if t: t.filter = (moderngl.LINEAR_MIPMAP_LINEAR, moderngl.LINEAR); t.repeat_x = t.repeat_y = False
            self.tex.append((y, c))
            l = lens.l[i]
            self.p[f"L{i}"].value = [l["xi"], l["fx"], l["fy"], l["cx"], l["cy"], *l["k"], np.cos(l["roll"]), np.sin(l["roll"]), 0, 0][:len(self.p[f"L{i}"].value)]
            self._set(f"A{i}", i * 2); self._set(f"C{i}", i * 2 + 1)
        self._set("yuv", yuv); self._set("px", size / lens.s)
    def _set(self, k, v):
        if k in self.p: self.p[k].value = v
    def upload(self, i, data):
        y, c = self.tex[i]
        if self.yuv:
            n = self.size * self.size; m = memoryview(data)
            y.write(m[:n]); c.write(m[n:]); y.build_mipmaps(); c.build_mipmaps()
        else: y.write(np.ascontiguousarray(data).tobytes()); y.build_mipmaps()
    def draw(self, cam, fov=90, dist=0.0, pano=False):
        """cam: (9,3,3) from Clip.cams. fov: vertical degrees, same meaning as in Insta360 Studio. Returns rgb bytes, top row first."""
        s = np.tan(np.radians(fov) / 2)
        self._set("pano", pano); self._set("flip", True); self._set("scale", (s * self.w / self.h, s)); self._set("dist", dist)
        self.p["cam"].write(np.asarray(cam, "f4").transpose(0, 2, 1).tobytes())
        for i, (y, c) in enumerate(self.tex):
            y.use(i * 2)
            if c: c.use(i * 2 + 1)
        self.fbo.use(); self.vao.render(moderngl.TRIANGLE_STRIP)
        return self.fbo.read(components=3, alignment=1)
    def close(self): self.ctx.release()
