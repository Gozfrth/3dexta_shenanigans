$fn = 100;

// Dimensions
mug_outer_radius = 40;
mug_height = 90;
wall_thickness = 4;
mug_inner_radius = mug_outer_radius - wall_thickness;
mug_base_thickness = 5;

handle_width = 8;
handle_depth = 30;
handle_height = 50;
handle_thickness = 8;

logo_radius = 10;
logo_thickness = 2;

// Main Module
union() {
    // Cylindrical Body (Difference for hollow interior)
    difference() {
        cylinder(r = mug_outer_radius, h = mug_height);
        translate([0, 0, mug_base_thickness])
            cylinder(r = mug_inner_radius, h = mug_height);
    }

    // D-Shaped Handle
    translate([mug_outer_radius - 1, 0, mug_height / 2]) {
        rotate([0, 90, 0]) {
            difference() {
                // Main arc of the handle
                rotate_extrude(angle = 180)
                    translate([handle_height / 2, 0, 0])
                        circle(r = handle_thickness / 2);
                
                // Trim to D-shape
                translate([-handle_height, -handle_height, -handle_thickness])
                    cube([handle_height, handle_height * 2, handle_thickness * 2]);
            }
        }
    }

    // Embossed Logo
    translate([0, -mug_outer_radius, mug_height / 2]) {
        rotate([90, 0, 0]) {
            cylinder(r = logo_radius, h = logo_thickness);
        }
    }
}