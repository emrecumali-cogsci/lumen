// Lumen — ambient dust motes: cold and faint in the dark, warmly lit when near the wisp.
shader_type spatial;
render_mode unshaded, blend_add, depth_draw_never, cull_disabled, shadows_disabled, fog_disabled;

#include "res://Shaders/lumen_common.gdshaderinc"

uniform vec3 mote_color : source_color = vec3(0.50, 0.64, 0.86);
uniform vec3 lit_color : source_color = vec3(1.0, 0.76, 0.48);
uniform float base_energy = 0.35;
uniform float lit_energy = 2.4;

varying float lit;

void vertex() {
	MODELVIEW_MATRIX = VIEW_MATRIX * mat4(INV_VIEW_MATRIX[0], INV_VIEW_MATRIX[1], INV_VIEW_MATRIX[2], MODEL_MATRIX[3]);
	MODELVIEW_MATRIX = MODELVIEW_MATRIX * mat4(
		vec4(length(MODEL_MATRIX[0].xyz), 0.0, 0.0, 0.0),
		vec4(0.0, length(MODEL_MATRIX[1].xyz), 0.0, 0.0),
		vec4(0.0, 0.0, length(MODEL_MATRIX[2].xyz), 0.0),
		vec4(0.0, 0.0, 0.0, 1.0));
	vec3 wp = MODEL_MATRIX[3].xyz;
	float d = distance(wp, wisp_position);
	float rr = max(reveal_radius * reveal_radius * 0.18, 0.2);
	lit = exp(-d * d / rr) + lm_pulse(wp, 1.5) * 0.6;
}

void fragment() {
	float r = length(UV - 0.5) * 2.0;
	float a = 1.0 - smoothstep(0.0, 1.0, r);
	a *= a;
	vec3 c = mix(mote_color * base_energy, lit_color * lit_energy, clamp(lit, 0.0, 1.0));
	ALBEDO = c * a * COLOR.a;
}
