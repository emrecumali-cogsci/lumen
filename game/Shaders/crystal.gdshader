// Lumen — crystals: dormant (glow, answer pulses), SSVEP targets (frame-locked flicker) and awakened.
// INSTANCE_CUSTOM: x = hue blend (0 = cyan, 1 = violet), y = seed, z = cluster index 0..8.
// Per-cluster state comes from StimulusEngine (Scripts/Stimulus) as three vec4 per quantity (clusters 0-3, 4-7, 8):
//   stim_*  luminance L 0..1 while the cluster flickers in a stimulus window, < 0 otherwise.
//   awake_* 0 = dormant, 1 = awakened (permanent), > 1 during the awakening burst.
shader_type spatial;
render_mode diffuse_burley, specular_schlick_ggx;

#include "res://Shaders/lumen_common.gdshaderinc"

uniform vec3 color_a : source_color = vec3(0.28, 0.84, 1.0);
uniform vec3 color_b : source_color = vec3(0.62, 0.44, 1.0);
uniform float base_energy = 0.55;
uniform float reveal_energy = 2.6;
uniform float pulse_energy = 6.0;
uniform float stim_energy = 5.0;
uniform float awake_energy = 2.1;
uniform vec4 stim_a = vec4(-1.0);
uniform vec4 stim_b = vec4(-1.0);
uniform vec4 stim_c = vec4(-1.0);
uniform vec4 awake_a = vec4(0.0);
uniform vec4 awake_b = vec4(0.0);
uniform vec4 awake_c = vec4(0.0);

varying vec3 wpos;
varying flat float hue;
varying flat float seed;
varying float h01;
varying flat float stim;
varying flat float awake;

void vertex() {
	hue = INSTANCE_CUSTOM.x;
	seed = INSTANCE_CUSTOM.y * 50.0;
	h01 = VERTEX.y + 0.5;
	wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	int ci = clamp(int(INSTANCE_CUSTOM.z + 0.5), 0, 11);
	vec4 s4 = ci < 4 ? stim_a : (ci < 8 ? stim_b : stim_c);
	vec4 a4 = ci < 4 ? awake_a : (ci < 8 ? awake_b : awake_c);
	stim = s4[ci & 3];
	awake = a4[ci & 3];
}

void fragment() {
	vec3 n = lm_flat_normal(VERTEX);
	NORMAL = n;
	float ndv = clamp(dot(n, normalize(-VERTEX)), 0.0, 1.0);
	float fres = pow(1.0 - ndv, 3.0);
	vec3 c = mix(color_a, color_b, hue);

	float reveal = lm_reveal(wpos);
	float pulse = lm_pulse(wpos, 1.2);
	float throb = 0.72 + 0.28 * sin(TIME * 0.9 + seed);

	ALBEDO = c * 0.04;
	METALLIC = 0.2;
	ROUGHNESS = 0.1;
	SPECULAR = 0.8;
	float energy = base_energy * throb + reveal * reveal_energy * (0.4 + 0.6 * lumen_calm) + pulse * pulse_energy;
	if (stim >= 0.0) {
		// SSVEP stimulus: full-contrast, frame-locked; nothing time- or position-dependent may modulate it.
		energy = stim_energy * stim;
	} else if (awake > 0.0) {
		// Awakened: lit from within for good; the burst (awake > 1) runs hot and white.
		float burst = clamp(awake - 1.0, 0.0, 3.0);
		c = mix(c, c * c, 0.6); // deeper, more saturated hue so the tonemapper keeps it coloured when bright
		c = mix(c, vec3(1.0, 0.97, 0.92), clamp(burst * 0.18, 0.0, 0.5));
		energy = mix(energy, awake_energy * (0.86 + 0.14 * throb) + burst * awake_energy, clamp(awake, 0.0, 1.0));
	}
	EMISSION = c * energy * (0.3 + 0.7 * fres + 0.45 * h01);
}
