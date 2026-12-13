"""Native UMG map and two-pin selection for the main Belagavi PIE level."""
import math
import unreal
from khade_pilot_editor import place, rgba, DARK, MAP_BG, TEXT, MUTED, TEAL, AMBER

SLATE=(.065,.135,.20,1)
BLUE=(.03,.34,.68,1)
SEA=(.01,.32,.27,1)
SHOW=unreal.SlateVisibility.VISIBLE
HIDE=unreal.SlateVisibility.COLLAPSED
PASS=unreal.SlateVisibility.HIT_TEST_INVISIBLE

class Picker:
    def __init__(self,p,root):
        self.p=p
        import importlib, city_router
        self.router=importlib.reload(city_router).Router()
        self.pins=[]
        self.edit=0
        self.custom=False
        self.zoom=1
        self.center=(0,0)
        self.open_button=p.button(root,"Choose on city map",23,501,358,48,BLUE,self.open)
        self.box=p.make(unreal.Border)
        self.box.set_editor_property("padding",unreal.Margin())
        self.box.set_brush_color(rgba(DARK))
        place(root,self.box,18,18,1030,662)
        canvas=p.make(unreal.CanvasPanel)
        self.box.set_content(canvas)
        p.label(canvas,"Belagavi",24,21,320,47,26,TEXT)
        p.label(canvas,"SHORTEST ROAD DISTANCE",25,74,340,29,13,MUTED)
        self.a=p.label(canvas,"A   Start",24,129,338,34,17,TEAL)
        self.da=p.label(canvas,"Click anywhere on the map",24,167,330,30,13,MUTED)
        self.b=p.label(canvas,"B   Destination",24,221,338,34,17,AMBER)
        self.db=p.label(canvas,"Snaps to the nearest road",24,259,338,30,13,MUTED)
        self.summary=p.label(canvas,"",24,317,340,38,19,TEXT)
        self.hint=p.label(canvas,"",24,359,345,48,13,MUTED)
        self.go=p.button(canvas,"Drive route",24,420,326,51,SEA,self.drive)
        self.swap=p.button(canvas,"Swap pins",24,485,157,43,SLATE,self.reverse)
        p.button(canvas,"Clear",193,485,157,43,SLATE,self.clear)
        p.button(canvas,"Zoom in",24,541,157,43,SLATE,self.zoom_in)
        p.button(canvas,"Full city",193,541,157,43,SLATE,self.zoom_out)
        p.button(canvas,"Use listed locations",24,600,326,40,SLATE,self.named)
        self.surface=p.make(unreal.Border)
        self.surface.set_brush_color(rgba(MAP_BG))
        place(canvas,self.surface,382,17,628,628)
        self.surface.set_editor_property("padding",unreal.Margin())
        self.layer=p.make(unreal.CanvasPanel)
        self.surface.set_content(self.layer)
        self.layer.set_visibility(PASS)
        self.hit=p.make(unreal.Button)
        self.hit.set_background_color(rgba((0,0,0,0)))
        self.hit.on_clicked.add_callable(self.click)
        place(canvas,self.hit,382,17,628,628)
        self.open()

    def open(self):
        if self.p.phase in ('Settling','Driving'):return
        self.box.set_visibility(SHOW)
        self.p.card.set_visibility(HIDE)
        self.open_button.set_visibility(HIDE)
        self.redraw()

    def close(self):
        self.box.set_visibility(HIDE)
        self.p.card.set_visibility(SHOW)
        self.open_button.set_visibility(SHOW)

    def named(self):
        p=self.p
        self.custom=False
        self.pins=[]
        self.edit=0
        self.close()
        p.selected=None
        p.start.set_visibility(SHOW)
        p.destination.set_visibility(SHOW)
        p.pin_start.set_visibility(HIDE)
        p.pin_end.set_visibility(HIDE)
        p.refresh()

    def clear(self):
        self.pins=[]
        self.edit=0
        self.plan()

    def reverse(self):
        if len(self.pins)==2:
            self.pins.reverse()
            self.plan()

    def zoom_in(self):
        self.zoom=min(8,self.zoom*2)
        loc=self.pins[-1]['xy'] if self.pins else self.center
        bound=600-600/self.zoom
        self.center=tuple(max(-bound,min(bound,k)) for k in loc)
        self.redraw()

    def zoom_out(self):
        self.zoom=1
        self.center=(0,0)
        self.redraw()

    def click(self):
        mouse=unreal.WidgetLayoutLibrary.get_mouse_position_on_viewport(self.p.world)
        self.pick((mouse.x-400)/628,(mouse.y-35)/628)

    def pick(self,x,y):
        if not (0<=x<=1 and 0<=y<=1):return
        loc=(self.center[0]+(x-.5)*1200/self.zoom,self.center[1]+(.5-y)*1200/self.zoom)
        pin=self.router.snap(loc)
        if self.edit==0:self.pins=[pin]
        else:self.pins=self.pins[:1]+[pin]
        self.edit=1
        self.plan()

    def plan(self):
        p=self.p
        self.custom=True
        p.follower=None
        p.path=None
        p.phase='Preview'
        p.lane_ids=[]
        self.error=''
        p.selected=tuple((self.pins[i]['name'] if i<len(self.pins) else '') for i in range(2))
        if len(self.pins)==2:
            try:
                p.path=self.router.route(*self.pins)
                p.lane_ids=p.path.road_ids
            except ValueError as exc:self.error=str(exc)
        p.traffic.reset('Map',p.populated and p.path is not None)
        p.start.set_visibility(HIDE)
        p.destination.set_visibility(HIDE)
        for i,label in enumerate([p.pin_start,p.pin_end]):
            label.set_visibility(PASS)
            label.set_text(p.selected[i][:16])
        p.drive_button.set_is_enabled(p.path is not None)
        p.summary.set_text(f"{p.path.length/100:.0f} m   /   Shortest route" if p.path else "Select two map pins")
        p.set_status(self.error or "Preview ready")
        self.redraw()

    def drive(self):
        if not self.custom or not self.p.path:return
        self.close()
        self.p.draw_map()
        self.p.drive()

    def redraw(self):
        ready=self.custom and self.p.path is not None
        for i,(name,detail) in enumerate(((self.a,self.da),(self.b,self.db))):
            name.set_text(('A   ' if i==0 else 'B   ') + (self.pins[i]['name'][:24] if i<len(self.pins) else ('Start','Destination')[i]))
            detail.set_text(f"Snapped {self.pins[i]['distance']:.1f} m to road" if i<len(self.pins) else ('Click the map to place A','Click again to place B')[i])
        self.go.set_is_enabled(ready)
        self.swap.set_is_enabled(len(self.pins)==2)
        self.summary.set_text(f"{self.p.path.length/100:.0f} m   /   {len(self.p.lane_ids)} roads" if ready else "Choose a route")
        self.hint.set_text(getattr(self,'error','') or ('Click to change B, or clear both pins.' if ready else ('Choose destination B.' if self.pins else 'North is up. Choose start A.')))
        self.paint(self.layer,628,628,False)

    def paint(self,layer,w,h,mini):
        p=self.p
        layer.clear_children()
        route=p.path if self.custom else None
        scale=w*self.zoom/1200
        cx,cy=self.center
        if mini and route:
            xs,ys=zip(*route.points)
            cx,cy=(min(xs)+max(xs))/200,(min(ys)+max(ys))/200
            scale=min((w-30)/max(1,(max(xs)-min(xs))/100),(h-30)/max(1,(max(ys)-min(ys))/100))
        def screen(pt):
            return w/2+(pt[0]-cx)*scale,h/2-(pt[1]-cy)*scale
        def line(a,b,width,color):
            x,y=screen(a);u,v=screen(b)
            dx,dy=u-x,v-y
            lo,hi=0.,1.
            for t,delta,bound in [(x,dx,w),(y,dy,h)]:
                if abs(delta)<1e-8:
                    if not 0<=t<=bound:return
                else:
                    s,e=sorted((-t/delta,(bound-t)/delta))
                    lo,hi=max(lo,s),min(hi,e)
            if hi<=lo:return
            p.line((x+dx*lo,y+dy*lo),(x+dx*hi,y+dy*hi),width,color)
        old=p.map
        p.map=layer
        try:
            for r in self.router.roads:
                pts=r['points_m']
                color=(.24,.38,.50,1) if r['width_m']>=7 else (.105,.19,.28,1)
                for a,b in zip(pts,pts[1:]):
                    line(a,b,min(9,max(1.8,r['width_m']*scale*.74)),color)
            if route:
                pts=[(x/100,y/100) for x,y in route.points[::5]]
                pts.append(tuple(x/100 for x in route.points[-1]))
                for a,b in zip(pts,pts[1:]):line(a,b,3 if mini else 6,TEAL)
            if not mini:
                for text,x,y in [('KHADE BAZAR',-70,72),('DARBAR GALLI',100,245),('BHENDI BAZAR',93,-90)]:
                    u,v=screen((x,y))
                    if 72<u<w-72 and 15<v<h-15:p.label(layer,text,u-59,v-10,148,24,11,TEXT)
            for i,pin in enumerate(self.pins):
                x,y=screen(pin['xy'])
                if not 0<=x<=w or not 0<=y<=h:continue
                size=10 if mini else 30
                x=max(size/2,min(x,w-size/2));y=max(size/2,min(y,h-size/2))
                square=p.make(unreal.Border)
                square.set_brush_color(rgba((TEAL,AMBER)[i]))
                place(layer,square,x-size/2,y-size/2,size,size)
                if not mini:p.label(layer,'AB'[i],x-7,y-13,22,27,16,DARK)
        finally:p.map=old
