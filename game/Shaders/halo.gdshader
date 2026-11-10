// Lumen — soft additive camera-facing halo.
shader_type spatial;
render_mode unshaded, blend_add, depth_draw_never, cull_disabled, shadows_disabled, fog_disabled;

uniform vec3 color : source_color = vec3(1.0, 0.70, 0.40);
uniform float intensity = 0.8;

void vertex() {
	MODELVIEW_MATRIX = VIEW_MATRIX * mat4(INV_VIEW_MATRIX[0], INV_VIEW_MATRIX[1], INV_VIEW_MATRIX[2], MODEL_MATRIX[3]);
}

void fragment() {
	float r = length(UV - 0.5) * 2.0;
	float a = exp(-r * r * 6.0) * (1.0 - smoothstep(0.8, 1.0, r));
	ALBEDO = color * a * intensity;
}
