// Lumen — ground: wet dark rock with moss, puddles that mirror the wisp,
// and ember veins that wake up inside the revealed area and flare with each pulse.
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;

#include "res://Shaders/lumen_common.gdshaderinc"

uniform vec3 rock_dark : source_color = vec3(0.016, 0.018, 0.022);
uniform vec3 rock_light : source_color = vec3(0.13, 0.122, 0.114);
uniform vec3 moss_color : source_color = vec3(0.020, 0.046, 0.036);
uniform vec3 vein_color : source_color = vec3(1.0, 0.56, 0.24);
uniform vec3 pulse_color : source_color = vec3(1.0, 0.80, 0.55);
uniform float vein_energy = 1.8;
uniform float vein_width = 0.07;
uniform float pulse_energy = 0.7;
uniform float bump_strength = 1.3;
uniform float darkness_floor : hint_range(0.0, 1.0) = 0.16;

varying vec3 wpos;

float ground_height(vec2 p) {
	return lm_fbm(p * 0.8) * 0.7 + lm_noise(p * 6.0) * 0.12;
}

void vertex() {
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	vec2 p = wpos.xz;
	float large = lm_fbm(p * 0.12);
	float wet = smoothstep(0.60, 0.67, lm_fbm(p * 0.085 + vec2(41.0, 7.0)));
	float mossm = smoothstep(0.52, 0.80, lm_fbm(p * 0.55 + vec2(3.1, 9.7)));

	// Bumpy rock normal from a height field (flat inside puddles).
	float e = 0.06;
	float h0 = ground_height(p);
	float hx = ground_height(p + vec2(e, 0.0));
	float hz = ground_height(p + vec2(0.0, e));
	float bump = bump_strength * (1.0 - wet);
	vec3 nw = normalize(vec3((h0 - hx) / e * bump, 1.0, (h0 - hz) / e * bump));
	NORMAL = normalize((VIEW_MATRIX * vec4(nw, 0.0)).xyz);

	vec3 col = mix(rock_dark, rock_light, smoothstep(0.25, 0.85, large) * (0.55 + 0.45 * h0));
	col = mix(col, moss_color, mossm * 0.85);
	col *= 0.75 + 0.5 * lm_noise(p * 3.0);
	col = mix(col, rock_dark * 0.4, wet);

	float reveal = lm_reveal(wpos);
	ALBEDO = col * mix(darkness_floor, 1.0, reveal);
	ROUGHNESS = mix(mix(0.93, 0.72, mossm), 0.05, wet);
	SPECULAR = mix(0.35, 0.65, wet);

	// Ember veins: thin contour lines of a noise field, only in some patches of ground.
	float v1 = lm_contour(lm_fbm(p * 0.30 + vec2(5.3, 1.7)) - 0.5, p, vein_width);
	float v2 = lm_contour(lm_fbm(p * 0.85 + vec2(11.0, 2.0)) - 0.5, p, vein_width * 0.45);
	float patches = smoothstep(0.36, 0.56, lm_fbm(p * 0.06 + vec2(2.0, 31.0)));
	float vein = max(v1, v2 * 0.35) * patches * (1.0 - wet) * (1.0 - mossm * 0.6);

	float d = distance(p, wisp_position.xz);
	float breathe = 0.6 + 0.4 * sin(TIME * 1.1 - d * 0.55);
	float pulse = lm_pulse(wpos, 0.9);

	vec3 emit = vein_color * vein * reveal * reveal * breathe * vein_energy * (0.2 + 0.8 * lumen_calm);
	emit += vein_color * vein * pulse * vein_energy * 3.0;
	emit += pulse_color * pulse * pulse_energy * (1.0 - wet * 0.5);
	EMISSION = emit;
}
