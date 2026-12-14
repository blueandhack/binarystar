// Binary Star modular desktop shelf. Dimensions in mm.
// Print two identical halves per column, outside faces down. Do not mirror.
// Print X = depth, Y = installed height, Z = distance inward from the outside.
part = "assembly"; // [assembly,half,test]
columns = 1;
length = 12; // [10,12]
cases = true;
fasteners = true;
linked = true;
nut_width = 5.9;    // measured nut flats + clearance
bore = 3.6;
play = 0.30;        // per side of the sliding tongue
$fn=48;
e=0.02;
outer=127;
wall=12;
bottom=16.5;
seat=150;
ceiling=88;
lip=7;
end=106;
edge=end+5;
deck=58;
shoulder=23;
seam=9.5;
axis=80;
seat_head=12.8;
seat_nut=6.2;
join_x=96;
join_y=199;
web=3.3;
assert(length==10 || length==12);
assert(bore>=3.4 && bore<=4 && nut_width>=5.7 && nut_width<=6.1);
assert(play>=0.15 && play<=0.45 && columns>=1);
module bar(x,y,w,h,r) {
    translate([x,y]) offset(r=r) offset(delta=-r) square([w,h]);
}
module slab(x,y,w,h,r,z) {
    linear_extrude(z) bar(x,y,w,h,r);
}

// The same half carries a round driver recess at one end and a nut pocket
// at the other. Opposite ends meet when two complete columns touch.
module side() {
    difference() {
        linear_extrude(wall) offset(r=3) offset(delta=-3)
            offset(delta=-4) offset(r=4) union() {
                for(s=[-1,1]) scale([s,1])
                    polygon([[53,0],[111,0],[111,246],[82,246],
                             [82,179],[53,150],[53,113],[76,90],
                             [76,39],[53,16]]);
                translate([-edge+8,0]) square([2*(edge-8),15]);
                translate([-edge+8,seat-17]) square([2*(edge-8),17]);
            }
        for(s=[-1,1]) translate([s*join_x,join_y,-e]) {
            cylinder(d=bore,h=wall+2*e);
            translate([0,0,web+e])
                if(s<0) cylinder(d=10,h=wall);
                else cylinder(d=nut_width/cos(30),h=wall,$fn=6);
        }
    }
}

// Keep the full-width contact area beneath the feet and brace the root.
module ends() {
    x=edge-deck;
    hull() {
        translate([0,0,wall-1]) slab(x,seat-37,deck,37,2,1);
        translate([0,0,wall+22]) slab(x,seat-17,deck,17,2,1);
    }
    translate([0,0,wall-2]) slab(x,seat-17,deck,17,2,outer-64-wall+2);
    for(level=[bottom,seat]) {
        slab(end,level-3,edge-end,lip+3,1.5,outer-83);
        slab(end-14,level+ceiling,19,8,2,outer-98);
    }
}

// Pointed roofs keep the transverse passages self-supporting.
module opening(w,round=false) {
    if(round) hull() {
        circle(d=w);
        polygon([[-1,0],[1,0],[0,w*0.73]]);
    }
    else polygon([[-w/2,-3.5],[-w/2,w/2],[0,w],
                  [w/2,w/2],[w/2,-3.5]]);
}
module tunnel(w,a,b,round=true) {
    translate([0,b,0]) rotate([90,0,0])
        linear_extrude(b-a) opening(w,round);
}

// One screw per overlap. The tongue sits between two raised walls.
// Both shoulders stop 0.5 mm short to leave room for sliding assembly.
module beam(top) {
    w0=outer-shoulder-0.5;
    w1=outer+shoulder;
    difference() {
        union() {
            translate([edge-deck,0,0]) cube([deck,bottom,outer-63]);
            hull() {
                translate([edge-deck,0,outer-64]) cube([deck,bottom,1]);
                translate([axis-15,0,outer-48]) cube([30,bottom,1]);
            }
            translate([axis-15,0,outer-48]) cube([30,bottom,w0-outer+48]);
            if(top) {
                translate([axis-10,seam,w0-1]) cube([20,bottom-seam,w1-w0+1]);
            } else {
                translate([axis-15,0,w0-1]) cube([30,seam,w1-w0+1]);
                for(x=[axis-15,axis+10+play])
                    translate([x,0,w0-1]) cube([5-play,bottom,w1-w0+1]);
            }
        }
        translate([axis,0,outer]) {
            tunnel(bore,-e,bottom+e);
            if(top) tunnel(7.3,seat_head,bottom+e);
            else tunnel(nut_width,-e,seat_nut,false);
        }
    }
}
module half() {
    side();
    for(s=[-1,1]) scale([s,1,1]) {
        ends();
        beam(s<0);
    }
}
// Both ends of the joint in their print orientations.
module sample(){
    for(i=[0,1]) translate([-axis,23*i,38-outer]) intersection() {
        beam(i==0);
        translate([axis-16,-1,outer-38]) cube([32,bottom+2,64]);
    }
}
module hardware(){
    color("#b78230") {
        translate([0,0,-length]) cylinder(d=3,h=length);
        cylinder(d=5.5,h=3);
        translate([0,0,-9]) cylinder(d=5.5/cos(30),h=2.4,$fn=6);
    }
}
module assembly(){
    for(n=[0:columns-1]) translate([2*outer*n,0,0]) {
        for(i=[0,1]) rotate([0,0,180*i])
            color(i==0?"#466580":"#415b71")
                translate([-outer,0,0])
                multmatrix([[0,0,1,0],[1,0,0,0],[0,1,0,0],[0,0,0,1]]) half();
        if(fasteners) {
            for(y=[-axis,axis]) translate([0,y,seat_head]) hardware();
            if(linked && n<columns-1) for(s=[-1,1])
                translate([outer-s*web,s*join_x,join_y])
                    rotate([0,-s*90,0]) rotate([0,0,90]) hardware();
        }
        if(cases) color("#303544",0.65) for(z=[bottom,seat])
            translate([-111.05,-103.15,z]) cube([222.1,206.3,77.1]);
    }
}
if(part=="assembly") assembly();
else if(part=="half") half();
else if(part=="test") sample();
else assert(false,"Unknown part");
