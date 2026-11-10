// Lumen — airborne shockwave ring of the blink pulse (on a flat PlaneMesh).
shader_type spatial;
render_mode unshaded, blend_add, depth_draw_never, cull_disabled, shadows_disabled, fog_disabled;

uniform vec3 color : source_color = vec3(1.0, 0.80, 0.55);
uniform float progress : hint_range(0.0, 1.0) = 0.0;
uniform float energy = 3.0;

void fragment() {
	float r = length(UV - 0.5) * 2.0;
	float w = mix(0.07, 0.012, progress);
	float x = (r - 0.93) / w;
	float ring = exp(-x * x);
	float wake = smoothstep(0.93, 0.2, r) * smoothstep(0.0, 0.93, r) * 0.05;
	float fade = pow(1.0 - progress, 1.7);
	ALBEDO = color * (ring + wake) * fade * energy;
}
