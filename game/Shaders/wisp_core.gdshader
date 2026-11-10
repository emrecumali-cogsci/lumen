// Lumen — the wisp's core: white-hot centre fading to an ember rim, with a living wobble.
shader_type spatial;
render_mode shadows_disabled, specular_disabled;

uniform vec3 core_color : source_color = vec3(1.0, 0.97, 0.90);
uniform vec3 edge_color : source_color = vec3(1.0, 0.60, 0.26);
uniform float intensity = 6.0;

void vertex() {
	float w = sin(TIME * 3.1 + VERTEX.y * 9.0) * 0.5 + sin(TIME * 4.7 + VERTEX.x * 11.0) * 0.5;
	VERTEX += NORMAL * w * 0.018;
}

void fragment() {
	float ndv = clamp(dot(NORMAL, VIEW), 0.0, 1.0);
	vec3 c = mix(edge_color, core_color, pow(ndv, 1.6));
	ALBEDO = vec3(0.0);
	ROUGHNESS = 1.0;
	EMISSION = c * intensity * (0.5 + 0.5 * ndv);
}
