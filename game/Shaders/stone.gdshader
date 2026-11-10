// Lumen — faceted stones and basalt columns (MultiMesh).
// INSTANCE_CUSTOM: x = seed 0..1, y = vertex displacement factor, z = rune flag (0/1).
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;

#include "res://Shaders/lumen_common.gdshaderinc"

uniform vec3 stone_dark : source_color = vec3(0.018, 0.019, 0.023);
uniform vec3 stone_light : source_color = vec3(0.10, 0.096, 0.092);
uniform vec3 moss_color : source_color = vec3(0.026, 0.058, 0.044);
uniform vec3 rune_color : source_color = vec3(0.36, 0.86, 1.0);
uniform vec3 pulse_color : source_color = vec3(1.0, 0.74, 0.44);
uniform float displacement = 0.0;
uniform float rune_energy = 0.0;
uniform float darkness_floor : hint_range(0.0, 1.0) = 0.14;

varying vec3 wpos;
varying flat float seed;
varying flat float rune_flag;

void vertex() {
	seed = INSTANCE_CUSTOM.x * 97.0;
	rune_flag = INSTANCE_CUSTOM.z;
	float n = lm_noise3(VERTEX * 1.6 + vec3(seed)) - 0.5;
	float n2 = lm_noise3(VERTEX * 4.1 + vec3(seed * 1.7)) - 0.5;
	VERTEX += NORMAL * (n * 0.8 + n2 * 0.25) * displacement * INSTANCE_CUSTOM.y;
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec3 n_view = lm_flat_normal(VERTEX);
	NORMAL = n_view;
	vec3 n_world = (INV_VIEW_MATRIX * vec4(n_view, 0.0)).xyz;

	float grain = lm_noise3(wpos * 3.0 + vec3(seed));
	float strata = lm_noise3(vec3(wpos.x * 0.6, wpos.y * 5.0, wpos.z * 0.6) + vec3(seed));
	vec3 col = mix(stone_dark, stone_light, grain * 0.55 + strata * 0.45);
	float top = smoothstep(0.55, 0.9, n_world.y) * smoothstep(0.35, 0.65, lm_noise3(wpos * 1.3));
	col = mix(col, moss_color, top * 0.85);

	float reveal = lm_reveal(wpos);
	ALBEDO = col * mix(darkness_floor, 1.0, reveal);
	ROUGHNESS = 0.84 - grain * 0.22;

	// Dormant runes: broken horizontal glyph bands on some columns, waking up near the light.
	float band = abs(fract(wpos.y * 0.9 + seed * 0.13) - 0.5);
	float line = 1.0 - smoothstep(0.0, 0.03, band);
	float glyph = step(0.52, lm_noise(wpos.xz * 2.6 + vec2(seed, floor(wpos.y * 0.9 + seed * 0.13) * 7.3)));
	float pulse = lm_pulse(wpos, 1.1);
	float rune = line * glyph * rune_energy * rune_flag;
	float flicker = 0.7 + 0.3 * sin(TIME * 1.7 + seed);

	EMISSION = rune_color * rune * (reveal * (0.35 + 0.65 * lumen_calm) * flicker + pulse * 2.5)
		+ pulse_color * pulse * 0.45 * clamp(n_world.y + 0.6, 0.0, 1.0);
}
